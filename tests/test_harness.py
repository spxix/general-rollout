import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

from general_rollout.abra import abra, audit, checks
from general_rollout.data.recipe import Recipe
from general_rollout.engine import run
from general_rollout.engine.files import encoded, sha
from general_rollout.paths import EXAMPLE, SetupError


class Harness(unittest.TestCase):
    def setUp(self):
        self.native = next(
            iter(yaml.safe_load(EXAMPLE.read_bytes())["providers"].values())
        )
        self.native.update(apiKey="transient", extension=[1, 2, 3])
        self.native["models"][0]["nested"] = {"setting": True}
        provider = patch.object(abra, "provider", return_value=self.native)
        provider.start()
        self.addCleanup(provider.stop)

    def test_build_selection_and_protocol(self):
        a = Recipe(repo="abranext")
        b = Recipe(repo="abralite")
        self.assertEqual(Recipe().config, b.config)
        self.assertEqual(checks.images(Recipe()), checks.images(b))
        self.assertEqual(run.signature(a), run.signature(b))
        self.assertEqual(a.order, b.order)
        self.assertEqual(len(set(checks.images(a)) & set(checks.images(b))), 109)
        for recipe in (a, b):
            build = checks.build(recipe)
            self.assertIn(build["image"], checks.images(recipe))
            self.assertEqual(
                Recipe(repo=build["repo"], commit=build["commit"]).config, recipe.config
            )
            checks.validate_model(recipe, recipe.config)
            with self.assertRaises(ValueError):
                checks.validate_model(recipe, dict(recipe.config, image="wrong"))
            with self.assertRaises(SetupError):
                Recipe(commit=build["commit"])
        for commit in ("", "a" * 40, b.config["commit"][:10], a.config["commit"]):
            with self.assertRaises(SetupError):
                Recipe(repo="abralite", commit=commit)
        with self.assertRaises(SetupError):
            Recipe(repo="other")

    def test_requests(self):
        clear = dict(env={}, secretEnv={})
        for repo in ("abranext", "abralite"):
            cfg = dict(
                Recipe(repo=repo).config,
                model=self.native["models"][0]["id"],
                service="sample",
                route=abra.stamp(self.native),
            )
            for tools, guest, images, verify in [
                ([], False, True, False),
                (["bash"], False, False, False),
                ([], True, False, False),
                ([], False, False, True),
            ]:
                backend = "dind" if tools or guest or verify else "local"
                spec = dict(
                    tools=tools,
                    execution_env=backend,
                    mode="verify" if verify else "solve",
                )
                if guest:
                    spec["guest"] = {"custom_tools": True}
                if images:
                    spec["images"] = [{}]
                with tempfile.TemporaryDirectory() as folder:
                    path = Path(folder) / "task_spec.json"
                    path.write_bytes(encoded(spec))
                    planned = abra.payload(
                        cfg,
                        clear,
                        "example",
                        backend,
                        {"one": (path.parent, {path.name: sha(path.read_bytes())})},
                        verify,
                    )
                self.assertNotIn(b"transient", planned)
                body = json.loads(planned if verify else abra.authorize(planned, cfg))
                self.assertEqual((body["repo"], body["commit"]), (repo, cfg["commit"]))
                self.assertEqual("buildFlags" in body, repo == "abranext")
                env = body["env"]
                self.assertNotIn("ABRA_MEMORY_ENABLED", env)
                self.assertNotIn("ABRA_GENERAL_RESERVE_TOKENS", env)
                self.assertEqual("ABRA_GENERAL_IMAGE_MODEL" in env, repo == "abranext")
                providers = json.loads(env["ABRA_MODELS_JSON"])["providers"]
                if verify:
                    self.assertEqual(set(providers), {"offline"})
                    self.assertEqual(providers["offline"]["baseUrl"], abra.OFFLINE)
                    continue
                self.assertEqual(providers["sample"]["extension"], [1, 2, 3])
                (model,) = providers["sample"]["models"]
                self.assertEqual(model["nested"], {"setting": True})
                if repo == "abralite" and (tools or guest):
                    self.assertTrue({"contextWindow", "maxTokens"}.isdisjoint(model))
                elif tools or guest:
                    self.assertEqual(
                        (model["contextWindow"], model["maxTokens"]), (320000, 65536)
                    )
                else:
                    self.assertEqual(
                        (model["contextWindow"], model["maxTokens"]), (400000, 262144)
                    )
                if images and repo == "abralite":
                    self.assertIn("image", model["input"])
                with self.assertRaises(ValueError):
                    abra.authorize(planned, dict(cfg, commit="f" * 40))

    def test_lite_memory_and_receipt_validation(self):
        cfg = Recipe(repo="abralite").config
        tools = ["bash"]
        spec = dict(execution_env="dind", tools=tools)
        receipt = dict(
            runtime=dict(
                contextWindow=360000, maxTokens=65536, memory=True, spill=True
            ),
            context_verified=True,
            compaction=dict(enabled=True, reserveTokens=32768),
        )
        a = dict(receipt=receipt, wire=[("abra.request", dict(harness="abralite"))])
        model = abra.entry(cfg, tools=True)
        effective, _ = audit.runtime(cfg, spec, a, model, tools)
        self.assertNotIn("maxTokens", model)
        self.assertEqual(effective["maxTokens"], 65536)
        for changes in (
            dict(memory=False),
            dict(spill=False),
            dict(contextWindow=320000),
            dict(maxTokens=262144),
        ):
            wrong = dict(receipt, runtime=receipt["runtime"] | changes)
            with self.assertRaises(ValueError):
                audit.runtime(cfg, spec, dict(a, receipt=wrong), model, tools)
        with self.assertRaises(ValueError):
            audit.runtime(
                cfg,
                spec,
                dict(a, receipt=dict(receipt, context_verified=False)),
                model,
                tools,
            )
        with self.assertRaises(ValueError):
            audit.runtime(cfg, spec, dict(a, wire=[("abra.request", {})]), model, tools)
        with self.assertRaises(ValueError):
            abra.lite_settings(dict(cfg, lite_settings={"spill": "0"}), True)
        with self.assertRaises(ValueError):
            abra.lite_settings(dict(cfg, compact_threshold=200000), True)

    def test_vision_input_must_not_be_silently_enabled(self):
        self.native["models"][0]["input"] = ["text"]
        for name in ("mmmu_pro_vision_only", "hle_diamond"):
            recipe = Recipe(selected=[name], repo="abralite")
            with self.assertRaises(ValueError):
                checks.validate_model(recipe, recipe.config)
