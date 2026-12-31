import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from general_rollout.abra import abra, audit
from general_rollout.data.recipe import Recipe
from general_rollout.engine import archive, controller, grade, ledger
from general_rollout.engine.files import freeze, read, sha


class Resources(unittest.TestCase):
    def setUp(self):
        self.recipe = Recipe("general_eval_v2", repo="abralite")
        self.common = self.recipe.protocol["dind"]
        self.name = "deepswe_v1_1"
        self.tools = {self.name, "officeqa_pro_v1"}

    def test_actual_recipe_and_partial_override(self):
        self.assertEqual(
            self.common,
            dict(
                outer_sandbox=dict(
                    cpuMillis=4000, memoryMiB=12288, ephemeralStorageGiB=50
                ),
                inner_container=dict(cpu=2, memory_mib=8192),
            ),
        )
        override = dict(
            outer_sandbox=dict(ephemeralStorageGiB=100), inner_container=dict(cpu=3)
        )
        plan = dict(self.common, overrides={self.name: override})
        abra.validate_dind(plan, self.tools)
        result = abra.dind({"dind": plan}, self.name)
        self.assertEqual(
            result["outer_sandbox"],
            dict(self.common["outer_sandbox"], ephemeralStorageGiB=100),
        )
        self.assertEqual(result["inner_container"], dict(cpu=3, memory_mib=8192))
        self.assertEqual(abra.dind({"dind": plan}, "officeqa_pro_v1"), self.common)
        self.assertTrue(
            audit.resources_ok(result["outer_sandbox"], result["outer_sandbox"])
        )
        self.assertFalse(
            audit.resources_ok(self.common["outer_sandbox"], result["outer_sandbox"])
        )

    def test_incomplete_out_of_range_or_unrecognized(self):
        outer = self.common["outer_sandbox"]
        for value in (
            None,
            {},
            dict(self.common, extra=1),
            dict(self.common, outer_sandbox={"cpuMillis": 4000}),
            dict(self.common, outer_sandbox=dict(outer, ephemeralStorageGiB=0)),
            dict(self.common, inner_container={"cpu": 2}),
            dict(self.common, overrides={"apex_2025": {"inner_container": {"cpu": 2}}}),
            *[
                dict(self.common, overrides={self.name: v})
                for v in (
                    None,
                    {},
                    {"cpu": 1},
                    {"outer_sandbox": {"cpu": 2}},
                    {"inner_container": {"cpu": True}},
                    {"inner_container": {"memory_mib": 0}},
                    {"inner_container": {"cpu": 5}},
                )
            ],
        ):
            with self.subTest(value=value), self.assertRaises(ValueError):
                abra.validate_dind(value, self.tools)

    def test_submit_both_lanes_and_reject_material_drift(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        s = ledger.Sample(self.name, "example", 1)
        plan = dict(
            self.common,
            overrides={
                self.name: {
                    "outer_sandbox": {"ephemeralStorageGiB": 100},
                    "inner_container": {"memory_mib": 4096},
                }
            },
        )
        c = dict(self.recipe.config, dind=plan, model="m", service="p")
        native = abra.dind(c, self.name)
        clear = dict(env={}, secretEnv={})
        folder = archive.inputs(root, s, "answer")
        spec = dict(
            execution_env="dind",
            limits=native["inner_container"],
            mode="solve",
            timeout_sec=100,
            tools=["bash"],
            instance_id=s.case,
        )
        freeze(folder / "task_spec.json", spec)
        meta = dict(
            backend="dind",
            files={"task_spec.json": sha((folder / "task_spec.json").read_bytes())},
        )

        class Adapter:
            @staticmethod
            def verify_input(*args):
                return {}, dict(files={}), 90

        with patch(
            "general_rollout.engine.transport.pack_verification_files",
            side_effect=lambda a, b: (a, b),
        ):
            grade.verification(root, s, meta, Adapter, None, {}, {})
        for kind in ("answer", "verify"):
            self.assertEqual(
                read(archive.inputs(root, s, kind) / "task_spec.json")["limits"],
                native["inner_container"],
            )
            _, raw = controller.request(root, {s: meta}, [s], kind, c, clear)
            self.assertEqual(
                json.loads(raw)["config"]["resources"], native["outer_sandbox"]
            )
            with self.assertRaises(ValueError):
                controller.request(
                    root, {s: meta}, [s], kind, dict(c, dind=self.common), clear
                )
