import os
import subprocess
import sys
import tempfile
import unittest
from importlib import import_module
from pathlib import Path
from unittest.mock import patch

import yaml

from general_rollout.abra import abra, checks
from general_rollout.benchmarks import adapter, describe
from general_rollout.data import fetch
from general_rollout.data.recipe import Recipe
from general_rollout.engine import prepare, run
from general_rollout.engine.dispatch import dispatch
from general_rollout.engine.files import sha, write
from general_rollout.paths import ROOT, SetupError


class RecipeTests(unittest.TestCase):
    def test_all_benchmarks_have_local_entry_points(self):
        recipe = Recipe()
        self.assertEqual((len(recipe.order), recipe.count), (11, 2679))
        counts = {"local": 0, "dind": 0}
        for n in recipe.order:
            with self.subTest(benchmark=n):
                mod, lock, backend = adapter(n)
                info = describe(n)
                self.assertTrue(info.title and info.ability)
                self.assertTrue(
                    set(getattr(info, "secondary", {}))
                    <= set(getattr(mod, "metrics", {}))
                )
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

    def test_new_package_needs_no_framework_registration(self):
        from general_rollout import benchmarks
        from general_rollout.reporting import render

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "demo_eval"
            folder.mkdir()
            (folder / "__init__.py").write_text('title="Demo"\nability="Other"\n')
            (folder / "source.lock.json").write_text('{"version":1}')
            (folder / "adapter.py").write_text(
                "from ..material import local\n"
                "def prepare(src,lock,wanted):\n"
                '    yield "item",local("item",b"fixture",{"answer":1})\n'
                "def score_answer(src,lock,ref,answer):\n"
                '    return {"label":"ok","score":int(answer==str(ref["answer"]))}\n'
            )
            with (
                patch.object(benchmarks, "ROOT", Path(tmp)),
                patch.object(benchmarks, "__path__", [tmp, *benchmarks.__path__]),
                patch.dict(sys.modules),
            ):
                mod, lock, backend = adapter("demo_eval")
                self.assertEqual(backend, "local")
                plan = {"order": ["demo_eval"], "ids": {"demo_eval": ["item"]}}
                data = prepare.assemble({}, plan)
                self.assertEqual(list(data["demo_eval"]), ["item"])
                self.assertEqual(
                    mod.score_answer(None, lock, {"answer": 1}, "1")["score"], 1
                )
                self.assertEqual(render.title("demo_eval"), "Demo")
                self.assertEqual(render.by_ability(plan["order"]), plan["order"])
                self.assertEqual(
                    render.score("demo_eval", {"percent": {"score": 100}}), "100.00%"
                )

    def test_order_and_invalid_selection(self):
        self.assertEqual(Recipe(selected=["aa", "office"]).order, ["office", "aa"])
        for name in ["../aa", "other", ""]:
            with self.assertRaises(SetupError):
                Recipe(selected=[name])
        for name in ["../aa", "two words", ""]:
            with self.assertRaises(SetupError):
                run.directory(name)

    def test_profile_cannot_expand_tool_budget(self):
        r = Recipe(repo="abranext")
        cfg = yaml.safe_load((ROOT / "config.example.yaml").read_bytes())["providers"][
            "simplex_gateway"
        ]
        with patch.object(abra, "provider", return_value=cfg):
            for tools, expected in [(True, (320000, 65536)), (False, (400000, 262144))]:
                m = abra.entry(r.config, tools=tools)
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

    def test_material_is_cached_by_digest_but_archives_belong_to_runs(self):
        from tempfile import TemporaryDirectory
        from unittest.mock import patch

        from general_rollout.engine import archive, ledger, prepare
        from general_rollout.engine.files import sha, write
        from general_rollout.paths import artifacts

        with TemporaryDirectory() as d:
            work = Path(d).resolve()
            processed = work / ".data/processed"
            runs = work / "runs"
            s = ledger.Sample("aa", "fixture", 1)
            with (
                patch.object(prepare, "PROCESSED", processed),
                patch.object(prepare, "RUNS", runs),
            ):
                for name in ("first", "second"):
                    root = runs / name
                    p = archive.material(root, s)
                    p.mkdir(mode=0o700, parents=True)
                    self.assertEqual(p, artifacts(root) / s.dataset / s.case)
                    for fn in ["inputs/instruction.md", "reference.json"]:
                        target = p / fn
                        target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                        write(target, b"test")
                    prepare.share_material(
                        p,
                        s.dataset,
                        s.case,
                        dict(
                            files={"instruction.md": sha(b"test")},
                            reference=sha(b"test"),
                        ),
                    )
                    self.assertTrue(
                        archive.packet(root, s, "answer").is_relative_to(root)
                    )
            self.assertTrue(
                (archive.material(runs / "first", s) / "reference.json").samefile(
                    archive.material(runs / "second", s) / "reference.json"
                )
            )
            self.assertEqual([p.name for p in processed.iterdir()], ["materials"])
