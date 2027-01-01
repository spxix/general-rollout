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
