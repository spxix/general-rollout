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
    def test_complete_recipe_matches_all_migrated_batches(self):
        from collections import Counter

        legacy = Recipe("general_eval_v2")
        full = Recipe("dataset_migration_10", repo="abralite")
        self.assertEqual(len(legacy.order), 11)
        self.assertTrue(set(full.order).isdisjoint(legacy.order))
        self.assertEqual(len(full.order), 61)
        self.assertEqual(full.count, 610)
        self.assertEqual(
            sum(v["count"] for v in full.inventory["datasets"].values()), 595
        )
        batches = Counter()
        for batch in (
            "collections",
            "early",
            "projects",
            "tmax",
            "rebench",
            "contests",
        ):
            recipe = Recipe(batch + "_10", repo="abralite")
            for item in recipe.order:
                dataset = recipe.inventory["datasets"][item]
                self.assertEqual(dataset, full.inventory["datasets"][item])
                self.assertEqual(
                    recipe.inventory["public"][item], full.inventory["public"][item]
                )
                batches[item] += sum(
                    ledger.sample_counts(
                        dict(recipe.config, samples_per_case=1), item, dataset["count"]
                    )
                )
        self.assertEqual(batches, {name: 10 for name in full.order})
        for name in full.order:
            counts = ledger.sample_counts(
                dict(full.config, samples_per_case=1),
                name,
                full.inventory["datasets"][name]["count"],
            )
            self.assertEqual(sum(counts), batches[name])
            self.assertLessEqual(max(counts) - min(counts), 1)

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


class SettlementTests(unittest.TestCase):
    def test_failed_guest_must_have_no_generation_and_a_bound_kill_receipt(self):
        from general_rollout.engine import archive, reconcile
        from general_rollout.engine.files import encoded, sha

        s = ledger.Sample("demo", "example", 1)
        item = dict(
            id="id",
            sample=1,
            state="failed",
            finished=True,
            sessionId="session",
            taskId="task",
        )
        identity = dict(run="run", session="session", task="task", execution=None)
        incident = dict(stage="archive", key=["archive", "run/id", "demo"])
        guest = dict(
            instance_id="example",
            execution_env="dind",
            status="finished",
            kill_ok=True,
            export_ok=False,
            model_requests=0,
        )
        raw = dict(
            receipt=guest,
            wire=[],
            calls=[],
            assistants=[],
            http_attempts=[],
            tools=[],
            source=identity,
            ready_matches=False,
            ready_conflict=False,
        )

        def check(kind="answer", session="session", **change):
            with TemporaryDirectory() as tmp:
                root = Path(tmp)
                folder = root / "runs/run"
                receipt = dict(
                    kind=kind, run_id="run", inputs={"id": dict(sample=vars(s))}
                )
                freeze(
                    folder / "observed.json",
                    dict(cases=[dict(item, sessionId=session)]),
                )
                freeze(
                    root / "quarantine" / s.path / "incident.json",
                    dict(sample=vars(s), incident=incident),
                )
                body = dict(raw, **change)
                freeze(archive.packet(root, s, kind) / "run/archive.json", body)
                if kind == "answer":
                    freeze(folder / "id.origin.json", identity)
                else:
                    freeze(
                        folder / "id.archive.json",
                        dict(identity=identity, archive_sha256=sha(encoded(body))),
                    )
                return reconcile.failed_container(root, s, receipt, "id")

        self.assertEqual(check(), sha(encoded(raw)))
        self.assertEqual(check("verify"), sha(encoded(raw)))
        for overrides in [
            dict(receipt=dict(guest, kill_ok=False)),
            dict(wire=["generated"]),
            dict(session="other"),
            dict(kind="verify", receipt=dict(guest, model_requests=1)),
            dict(receipt=dict(guest, instance_id="other")),
        ]:
            with self.assertRaises(ValueError):
                check(**overrides)

    def test_pending_verifier_keeps_answer_lineage_without_accepting_it(self):
        from general_rollout.engine.decisions import _pending_row

        sample = ledger.Sample("demo", "example", 1)
        config = dict(repo="abralite", commit="a" * 40, service="gateway", model="demo")
        with TemporaryDirectory() as t:
            root = Path(t)
            freeze(root / "manifest.sha256", "a" * 64)

            def pending():
                return _pending_row(
                    root, sample, "demo", config, dict(issue="quarantined_audit")
                )

            self.assertIsNone(pending()["archive_sha256"])
            freeze(
                root / sample.path / "answer.json",
                dict(
                    identity=dict(run="old"),
                    termination="stop",
                    artifacts=dict(archive_sha256="f" * 64),
                ),
            )
            row = pending()
            self.assertEqual(row["identity"], dict(run="old"))
            self.assertEqual(row["archive_sha256"], "f" * 64)
            self.assertEqual(row["state"], "audited_pending")
            self.assertFalse(row["archive_verified"])
            self.assertIsNone(row["score"])
