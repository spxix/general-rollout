import os
import subprocess
import sys
import tempfile
import unittest
from importlib import import_module
from pathlib import Path
from unittest.mock import patch

from general_rollout.abra import abra, checks
from general_rollout.benchmarks import adapter
from general_rollout.data import fetch
from general_rollout.data.recipe import Recipe
from general_rollout.engine import prepare, run
from general_rollout.engine.dispatch import dispatch
from general_rollout.engine.files import read, sha, write
from general_rollout.paths import RECIPES, SetupError


class RecipeTests(unittest.TestCase):
    def test_all_benchmarks_have_local_entry_points(self):
        recipe = Recipe()
        self.assertEqual((len(recipe.order), recipe.count), (11, 2679))
        counts = {"local": 0, "dind": 0}
        for n in recipe.order:
            with self.subTest(benchmark=n):
                mod, lock, backend = adapter(n)
                self.assertTrue(lock)
                self.assertTrue(callable(mod.prepare))
                self.assertTrue(
                    callable(
                        import_module(f"general_rollout.benchmarks.{n}.prepare").prepare
                    )
                )
                counts[backend] += Recipe(selected=[n]).count
        self.assertEqual(counts, dict(local=2163, dind=516))
        self.assertEqual(len(checks.images(recipe)), 110)
        self.assertEqual(len(checks.images(Recipe(selected=["apex"]))), 1)
        self.assertFalse(Recipe(selected=["apex"]).needs_judge)
        self.assertTrue(Recipe(selected=["aa"]).needs_judge)

    def test_order_and_invalid_selection(self):
        self.assertEqual(Recipe(selected=["aa", "office"]).order, ["office", "aa"])
        for name in ["../aa", "other", ""]:
            with self.assertRaises(SetupError):
                Recipe(selected=[name])
        for name in ["../aa", "two words", ""]:
            with self.assertRaises(SetupError):
                run.directory(name)

    def test_profile_cannot_expand_tool_budget(self):
        r = Recipe()
        cfg = read(RECIPES.parent / "examples/models.json")["providers"][
            r.config["judge"]["service"]
        ]
        with patch.object(abra, "provider", return_value=cfg):
            for tools, expected in [(True, (320000, 65536)), (False, (400000, 262144))]:
                m = abra.entry(r.config, {}, "example", tools=tools)
                self.assertEqual((m["contextWindow"], m["maxTokens"]), expected)

    def test_bad_prepared_material_is_rejected(self):
        with self.assertRaises(SetupError):
            Recipe(selected=["aa"]).verify({"aa": {"x": {}}}, {"ids": {"aa": ["x"]}})

    def test_reference_and_tools_are_isolated(self):
        files = {"instruction.md": b"synthetic"}
        spec = {"prompt_sha256": sha(files["instruction.md"])}
        prepare.validate_material(files, spec, "local")
        with self.assertRaises(ValueError):
            prepare.validate_material(
                dict(files, **{"reference.json": b"hidden"}), spec, "local"
            )
        with self.assertRaises(ValueError):
            prepare.validate_material(files, dict(spec, tools=["bash"]), "local")

    def test_offline_and_cache_integrity(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            dest = folder / "data/raw/synthetic"
            source = folder / "snapshot"
            write(source / "data/raw/synthetic", b"payload")
            with (
                patch.object(fetch, "DATA", folder / "data"),
                patch("general_rollout.paths.WORK", folder),
                patch.object(fetch.Fetch, "download", side_effect=AssertionError),
            ):
                with self.assertRaises(SetupError):
                    fetch.Fetch(offline=True).get(
                        dest, sha(b"payload"), "https://invalid.invalid"
                    )
                f = fetch.Fetch(source=source, offline=True)
                f.get(dest, sha(b"payload"))
                self.assertEqual(dest.stat().st_mode & 0o777, 0o600)
                dest.write_bytes(b"damage")
                with self.assertRaises(SetupError):
                    f.get(dest, sha(b"payload"))

    def test_no_private_state_required_to_inspect_install(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "general_rollout.cli",
                    "doctor",
                    "--dataset",
                    "apex",
                ],
                cwd=tmp,
                capture_output=True,
                env=dict(os.environ, ROLLOUT_HOME=tmp),
            )
            self.assertEqual(p.returncode, 1)
            self.assertIn(b'"ready": false', p.stdout)
            self.assertNotIn(b'"judge":', p.stdout)
            self.assertFalse(any((Path(tmp) / "runs").iterdir()))

    def test_capacity_rolls_into_next_benchmark(self):
        waves, checks = dispatch(
            [("alpha", [1]), ("beta", [2, 3, 4])], ["V"], (4, 1, 5), 1, 0
        )
        self.assertEqual(waves, [("alpha", [1]), ("beta", [2, 3])])
        self.assertEqual(checks, ["V"])
