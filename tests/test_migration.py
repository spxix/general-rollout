import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from general_rollout.benchmarks.swe_bench_pro_v2_hard_51 import adapter as hard
from general_rollout.data.recipe import Recipe
from general_rollout.data.snapshot import checked_path, select
from general_rollout.engine import ledger
from general_rollout.engine.errors import RolloutError
from general_rollout.engine.files import freeze
from general_rollout.paths import SetupError


class MigrationTests(unittest.TestCase):
    def test_repeat_counts_are_bound_to_selected_order(self):
        recipe = Recipe("early_10", selected=["ultraterminal"])
        self.assertEqual(recipe.count, 9)
        schedule = recipe.schedule(
            dict(rows=[dict(dataset="ultraterminal", id="first")])
        )
        self.assertEqual(schedule["sample_counts"], {"ultraterminal": [9]})
        with TemporaryDirectory() as t:
            root = Path(t)
            freeze(root / "config.json", {})
            freeze(root / "schedule.json", schedule)
            ledger.check(root, root, [], {"ultraterminal": {"first": {}}})
            rows = ledger.manifest(root, root)
            self.assertEqual([x.index for x in rows], list(range(1, 10)))
        for bad in ([0], [False], [1, 2], [], {}):
            schedule["sample_counts"]["ultraterminal"] = bad
            with self.assertRaises(RolloutError):
                ledger.sample_counts(schedule, "ultraterminal", 1)

    def test_hard51_needs_real_test_results(self):
        raw = {
            "exit-code": b"0",
            "apply-code": b"0",
            "reward.txt": b"1",
            "output.json": b'{"tests":[{"name":"case","status":"PASSED"}]}',
        }
        files = {"model.patch": b"diff"}
        self.assertEqual(hard.verified(raw, files, {})["score"], 1)
        self.assertEqual(hard.verified(raw, {"model.patch": b""}, {})["score"], 0)
        self.assertEqual(
            hard.verified(dict(raw, **{"apply-code": b"1"}), files, {})["label"],
            "apply_failed",
        )
        with self.assertRaises(ValueError):
            hard.verified(dict(raw, **{"output.json": b'{"tests":[]}'}), files, {})

    def test_population_and_sample_integrity(self):
        with self.assertRaises(ValueError):
            select(["a", "a"], dict(count=2))
        with self.assertRaises(ValueError):
            select(
                ["a", "b"], dict(count=2, sample=dict(count=2, seed=1, sha256="0" * 64))
            )
        with TemporaryDirectory() as t:
            root = Path(t)
            (root / "alias").symlink_to(root)
            for bad in ("../out", "alias/in", "/out"):
                with self.assertRaises(SetupError):
                    checked_path(root, bad)


class ReplayTests(unittest.TestCase):
    def test_secondary_review_requires_all_three_full_responses(self):
        from general_rollout.benchmarks.nemotron_sft_math_v4.adapter import (
            review_verdict,
            verdict,
        )

        yes = dict(finish="stop", content="The values agree.\nJudgement: Yes")
        no = dict(finish="stop", content="Different results.\nJudgement: No")
        with self.assertRaises(ValueError):
            verdict(yes["content"])
        self.assertEqual(review_verdict([yes] * 3)["score"], 1)
        self.assertEqual(review_verdict([no] * 3)["score"], 0)
        for bad in (
            [yes] * 2,
            [yes, no, yes],
            [yes, yes, dict(yes, finish="length")],
            [dict(yes, content="Judgement: Yes")] * 3,
        ):
            with self.assertRaises(ValueError):
                review_verdict(bad)

    def test_blank_followup_cannot_mask_a_missing_nonempty_turn(self):
        from unittest.mock import patch

        from general_rollout.abra.audit import audit_wire, fingerprint

        entry = dict(
            compat=dict(requiresReasoningContentOnAssistantMessages=True),
            thinkingLevelMap={"high": "high"},
        )

        def request(sent):
            return (
                "abra.request",
                dict(
                    harness="abralite",
                    tools=[],
                    params={},
                    output_limit=100,
                    replay=sent,
                ),
            )

        first, second = [dict(reasoning_content=fingerprint(v)) for v in ("a", "b")]
        wire = [
            request([]),
            ("abra.response", dict(reasoning=first)),
            request([first]),
            ("abra.response", dict(reasoning=second)),
            request([first]),
            ("abra.http", dict(status=200)),
        ]
        with patch("general_rollout.abra.audit.check_params", return_value={}):
            audit_wire(wire, entry, [], blanks=[1])
            for wrong in ([], [0]):
                with self.assertRaises(ValueError):
                    audit_wire(wire, entry, [], blanks=wrong)

    def test_hard51_verify_contract_keeps_patch_source(self):
        from unittest.mock import patch

        with patch.object(
            hard,
            "image",
            return_value={"repo": "test/fixture", "digest": "sha256:" + "b" * 64},
        ):
            spec = hard.verification_env(None, "fixture", {})
        self.assertEqual(
            (spec["artifact_mode"], spec["patch_source"]), ("git_patch", "worktree")
        )
        self.assertIn("setsid --wait", spec["setup_command"])
        self.assertTrue(spec["allow_internet"])


class HiddenDependenciesTests(unittest.TestCase):
    def test_detect_verifier_imports_only(self):
        import base64

        from general_rollout.benchmarks._terminal.dependencies import needs_torch

        def check(code):
            return needs_torch({"test_outputs.py": base64.b64encode(code).decode()})

        self.assertTrue(check(b"import sys, torch.nn as nn"))
        self.assertTrue(check(b"def test():\n    from torch import tensor"))
        self.assertFalse(check(b"# torch\nimport torchvision"))
        self.assertFalse(check(b"def test("))

    def test_only_hidden_mounts_and_pinned_wheels(self):
        import io
        import zipfile
        from unittest.mock import patch

        from general_rollout.benchmarks._terminal import dependencies
        from general_rollout.engine.files import sha

        with TemporaryDirectory() as t, patch.object(dependencies, "RAW", Path(t)):
            path = Path(t) / "sample/cpu/runtime.whl"
            path.parent.mkdir(parents=True)
            path.write_bytes(b"wheel")
            lock = dict(
                dataset_id="sample",
                assets={"cpu/runtime.whl": {"sha256": sha(b"wheel")}},
            )
            hidden = {"adapter.py": b"hidden"}
            spec = dict(
                command="run", files={"adapter.py": dict(path="/tests/bridge.py")}
            )
            files, post = dependencies.pack(hidden, spec, lock)
            self.assertEqual(set(files), set(post["files"]))
            entry = post["files"]["verification.zip"]
            self.assertEqual(entry["path"], "/tests/verification.zip")
            self.assertEqual(entry["sha256"], sha(files["verification.zip"]))
            with zipfile.ZipFile(io.BytesIO(files["verification.zip"])) as archive:
                self.assertEqual(archive.read("bridge.py"), b"hidden")
                self.assertEqual(archive.read("runtime.whl"), b"wheel")
            self.assertTrue(post["command"].endswith(" && run"))
            self.assertEqual(spec["command"], "run")
            path.write_bytes(b"drift")
            with self.assertRaises(ValueError):
                dependencies.pack(hidden, spec, lock)
