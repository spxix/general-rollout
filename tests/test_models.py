"""Exercise the registration instructions without a network or user credentials."""

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

from general_rollout import config as settings
from general_rollout.abra import abra, checks
from general_rollout.data.recipe import Recipe
from general_rollout.engine import run
from general_rollout.engine.files import encoded, sha

GATEWAY_ID = "deepseek-v4.1-flash-1214"

DOC = Path(__file__).resolve().parents[1] / "docs/models.md"


TARGET = ("--recipe", "general_eval_v2", "--repo", "abralite")


class Registration(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.private = self.root / ".private"
        self.env = dict(os.environ, HOME=folder.name, ROLLOUT_HOME=folder.name)
        (self.root / "abra").symlink_to(sys.executable)
        self.env["PATH"] = folder.name + os.pathsep + os.environ["PATH"]
        self.cli("init")
        self.path = self.private / "config.yaml"
        instructions = DOC.read_text()
        example = yaml.safe_load(
            re.search(r"```yaml\n(.*?)```", instructions, re.S).group(1)
        )
        config = yaml.safe_load(self.path.read_bytes())
        config.pop("registry")
        config["data"]["hf_token"] = "synthetic-private-value"
        config["providers"].update(example)
        for service in config["providers"].values():
            service["apiKey"] = "synthetic-private-value"
        self.path.write_text(
            "# custom configuration\n" + yaml.safe_dump(config, sort_keys=False)
        )

    def command(self, *args, expected=0):
        proc = subprocess.run(
            [sys.executable, "-B", *args],
            cwd=self.root,
            env=self.env,
            capture_output=True,
        )
        self.assertNotIn(b"synthetic-private-value", proc.stdout + proc.stderr)
        self.assertEqual(proc.returncode, expected, proc.stderr)
        return json.loads(proc.stdout)

    def cli(self, *args, **kwargs):
        return self.command("-m", "general_rollout.cli", *args, **kwargs)

    def test_documented_service_and_fixed_judge(self):
        registered = self.cli("models")
        self.assertEqual(
            registered,
            {
                "models": [
                    {"id": GATEWAY_ID, "provider": "simplex_gateway"},
                    {"id": "reasoner-v1", "provider": "lab"},
                ]
            },
        )
        result = self.command(
            "-c",
            """
import json
from unittest.mock import patch
from general_rollout.abra import abra
from general_rollout.engine import run
from general_rollout.data.recipe import Recipe
from general_rollout.paths import initialize
initialize()
with patch.object(abra, "cli", return_value={"revision": "fixture"}):
    recipe = Recipe("general_eval_v2",repo="abralite")
    cfg = run.config(recipe, dict(provider="lab",model="reasoner-v1",slots=30,judge_slots=4,verification_slots=6))
    assert cfg["judge_route"] == run.config(recipe,dict(provider="simplex_gateway",model="deepseek-v4.1-flash-1214",slots=30,judge_slots=4,verification_slots=6))["judge_route"]
    assert cfg["route"] != cfg["judge_route"]
    assert cfg["quota"]=="lab"
    assert "synthetic-private-value" not in json.dumps(cfg)
    print(json.dumps(abra.entry(cfg, tools=True)))
""",
        )
        self.assertEqual(result["id"], "reasoner-v1")
        self.assertEqual(result["thinkingLevelMap"], {"max": "high"})
        self.assertNotIn("maxTokens", result)
        self.assertNotIn("contextWindow", result)
        self.assertEqual(result["samplingParams"], {"temperature": 1, "top_p": 1})

    def reject(self, args, message, code=1):
        result = subprocess.run(
            [sys.executable, "-B", "-m", "general_rollout.cli", "run", *TARGET, *args],
            env=self.env,
            cwd=self.root,
            capture_output=True,
        )
        self.assertEqual(result.returncode, code)
        self.assertIn(message, result.stderr.decode())
        self.assertNotIn(b"synthetic-private-value", result.stdout + result.stderr)
        self.assertFalse(
            (self.root / "runs").exists() and any((self.root / "runs").iterdir())
        )

    def test_run_checks_explicit_slots_before_setup(self):
        flags = [
            "--name",
            "test",
            "--model",
            GATEWAY_ID,
            "--slots",
            "400",
            "--judge-slots",
            "7",
            "--verification-slots",
            "3",
            "--provider",
            "simplex_gateway",
        ]
        for i in range(0, len(flags), 2):
            self.reject(flags[:i] + flags[i + 2 :], flags[i], 1 if i in (6, 8) else 2)
        self.reject([], "--model", 2)
        self.reject(flags[:-1] + ["missing"], "--provider 未登记")
        self.reject(flags[:-1] + ["lab"], "--model 未登记")
        self.reject(flags[:3] + ["reasoner-v1"] + flags[4:], "--model 未登记")
        for i in (4, 6, 8):
            for value in ("0", "-1", "1.5", "abc", "1_0"):
                self.reject(flags[: i + 1] + [value] + flags[i + 2 :], flags[i], 2)
        for value in ("flash", "DEEPSEEK-V4.1-FLASH-1214", "not-listed"):
            self.reject(flags[:3] + [value] + flags[4:], "未登记")
        for name, flag in (
            ("deepswe_v1_1", "--verification-slots"),
            ("browsecomp_plus", "--judge-slots"),
        ):
            self.reject(flags[:6] + flags[-2:] + ["--dataset", name], flag)

    def test_duplicate_ids_and_non_native_layout_rejected(self):
        original = yaml.safe_load(self.path.read_bytes())
        args = [
            "--name",
            "test",
            "--model",
            GATEWAY_ID,
            "--slots",
            "400",
            "--judge-slots",
            "7",
            "--verification-slots",
            "3",
            "--provider",
            "simplex_gateway",
        ]
        for name in ("lab", "simplex_gateway"):
            data = json.loads(json.dumps(original))
            models = data["providers"][name]["models"]
            models.append(dict(models[0]))
            self.path.write_text(yaml.safe_dump(data))
            self.reject(args, "不唯一")
        self.path.write_text(
            yaml.safe_dump(dict(original, defaults={"model": GATEWAY_ID, "slots": 12}))
        )
        self.reject(args, "未知项")
        original["providers"]["lab"]["models"] = {"old": {"id": "reasoner-v1"}}
        self.path.write_text(yaml.safe_dump(original))
        self.reject(args, "数组")

    def test_run_checks_model_and_judge_before_contacting_platform(self):
        from general_rollout import cli
        from general_rollout.paths import SetupError

        cfg = yaml.safe_load(self.path.read_bytes())
        lab = cfg["providers"]["lab"]
        flags = [
            "run",
            *TARGET,
            "--provider",
            "lab",
            "--model",
            "reasoner-v1",
            "--name",
            "validation",
            "--slots",
            "10",
            "--judge-slots",
            "2",
            "--verification-slots",
            "3",
        ]
        with (
            patch.object(cli, "initialize"),
            patch.object(run, "RUNS", self.root / "runs"),
            patch.object(settings, "CONFIG", self.path),
            patch.object(abra, "cli", side_effect=AssertionError),
            patch.object(abra, "send", side_effect=AssertionError),
            patch.object(run.controller, "run", side_effect=AssertionError),
        ):
            args = cli.parser().parse_args(flags)
            with patch.dict(lab["models"][0], thinkingLevelMap={}):
                self.path.write_text(yaml.safe_dump(cfg))
                with self.assertRaisesRegex(SetupError, "模型"):
                    cli.perform(args)
            del cfg["providers"]["simplex_gateway"]
            self.path.write_text(yaml.safe_dump(cfg))
            with self.assertRaisesRegex(SetupError, "裁判"):
                cli.perform(args)
            self.assertFalse((self.root / "runs" / "validation").exists())

    def test_explicit_concurrency_reaches_dispatch(self):
        from general_rollout import cli
        from general_rollout.abra.service import judge_config
        from general_rollout.engine.dispatch import (
            capacities,
            dispatch,
            service_capacity,
        )
        from general_rollout.engine.workers import pools

        def plan(provider, model, n, *extra):
            args = cli.parser().parse_args(
                [
                    "run",
                    *TARGET,
                    "--name",
                    "example",
                    "--provider",
                    provider,
                    "--model",
                    model,
                    "--slots",
                    str(n),
                    *extra,
                ]
            )
            request = cli.perform(args)
            recipe = Recipe(
                request["recipe"],
                request["datasets"],
                repo=request["repo"],
                commit=request["commit"],
            )
            self.assertEqual((request["model"], request["slots"]), (model, n))
            self.assertEqual(request["repo"], "abralite")
            self.assertEqual(request["provider"], provider)
            self.assertEqual(
                request["commit"], "c3532280db9ecc7c5e259faed59a33feb907f58c"
            )
            c = run.config(recipe, request)
            judge = judge_config(recipe.config["judge"]) if recipe.needs_judge else None
            return c, service_capacity(c, judge)[1]

        with (
            patch.object(settings, "CONFIG", self.path),
            patch.object(abra, "cli", return_value={"revision": "fixture"}),
            patch.object(
                run, "execute", side_effect=lambda root, request, recipe: request
            ),
            patch.object(cli, "initialize"),
        ):
            for n, j, v in ((1, 1, 1), (400, 16, 16), (701, 23, 5), (1000, 1000, 701)):
                c, service = plan(
                    "simplex_gateway",
                    GATEWAY_ID,
                    n,
                    "--judge-slots",
                    str(j),
                    "--verification-slots",
                    str(v),
                )
                self.assertEqual(capacities(c), (n, v, n + v))
                self.assertEqual(service, n + j)
                with pools(c) as (workers, _):
                    self.assertEqual(workers["judge"]._max_workers, j)
                waves, ready = dispatch(
                    [("demo", list(range(n + 1)))],
                    list(range(v + 1)),
                    capacities(c),
                    0,
                    0,
                )
                self.assertEqual((len(waves[0][1]), len(ready)), (n, v))
            c, service = plan(
                "simplex_gateway", GATEWAY_ID, 701, "--dataset", "apex_2025"
            )
            self.assertEqual((service, capacities(c)), (701, (701, 0, 701)))
            with pools(c) as (workers, _):
                self.assertNotIn("judge", workers)
            c, service = plan(
                "simplex_gateway",
                GATEWAY_ID,
                701,
                "--dataset",
                "deepswe_v1_1",
                "--verification-slots",
                "9",
            )
            self.assertEqual((service, capacities(c)), (701, (701, 9, 710)))
            for provider, model, expected in (
                ("simplex_gateway", GATEWAY_ID, 1005),
                ("lab", "reasoner-v1", 1000),
            ):
                c, service = plan(
                    provider,
                    model,
                    1000,
                    "--dataset",
                    "hle_diamond",
                    "--judge-slots",
                    "5",
                )
                self.assertEqual((service, capacities(c)), (expected, (1000, 0, 1000)))
        self.assertFalse(
            (self.root / "runs").exists() and any((self.root / "runs").iterdir())
        )

    def test_resume_uses_frozen_concurrency(self):
        from general_rollout.engine.files import freeze, read

        root = self.root / "runs" / "resume-test"
        recipe = Recipe("general_eval_v2", repo="abranext")
        request = dict(
            recipe=recipe.name,
            datasets=recipe.order,
            repo=recipe.config["repo"],
            commit=recipe.config["commit"],
            provider="simplex_gateway",
            model=GATEWAY_ID,
            offline_data=False,
            slots=1000,
            judge_slots=9,
            verification_slots=3,
        )

        def prepare(root, recipe, c, offline):
            freeze(root / "config.json", c)
            freeze(root / "schedule.json", dict(order=recipe.order))
            (root / "manifest.sha256").touch()
            (root / "pause-controller").touch()

        with (
            patch.object(settings, "CONFIG", self.path),
            patch.object(abra, "cli", return_value={"revision": "fixture"}),
            patch.object(run, "secure", return_value=root),
            patch.object(run, "initialize", side_effect=prepare) as init,
            patch.object(run.ledger, "manifest", return_value=range(recipe.count)),
            patch.object(
                run, "status", side_effect=lambda root: read(root / "config.json")
            ),
            patch.object(run.controller, "run", side_effect=AssertionError),
        ):
            run.execute(root, request, recipe)
            cfg = run.execute(root)
            init.assert_called_once()
            self.assertEqual(cfg["service"], request["provider"])
            for k in ("recipe", "repo", "commit", "model"):
                self.assertEqual(cfg[k], request[k])
            self.assertEqual(
                [cfg[k] for k in ("slots", "judge_slots", "verification_slots")],
                [1000, 9, 3],
            )
            for k in (
                "slots",
                "judge_slots",
                "verification_slots",
                "repo",
                "commit",
                "recipe",
                "service",
                "model",
            ):
                (root / "config.json").write_bytes(encoded(dict(cfg, **{k: 1})))
                with self.assertRaises(ValueError):
                    run.execute(root)

    def test_shared_gateway_uses_model_id_and_endpoint_not_provider_name(self):
        from general_rollout.abra import service
        from general_rollout.engine.grade import quota
        from general_rollout.paths import SetupError

        cfg = yaml.safe_load(self.path.read_bytes())
        services = cfg["providers"]
        gateway = services.pop("simplex_gateway")
        services["renamed"] = gateway
        services["lab"]["apiKey"] = "unrelated-secret"
        other = dict(gateway["models"][0], id="vendor/second-id", newField={"x": 1})
        gateway["models"].append(other)
        recipe = Recipe("general_eval_v2", repo="abralite")
        lock = recipe.config["judge"]
        self.assertTrue({"quota", "service"}.isdisjoint(lock))
        self.path.write_text(yaml.safe_dump(cfg))
        spec = self.root / "task_spec.json"
        spec.write_bytes(
            encoded(
                dict(tools=[], mode="solve", execution_env="local", timeout_sec=10800)
            )
        )
        inputs = {"item": (self.root, {spec.name: sha(spec.read_bytes())})}
        with (
            patch.object(settings, "CONFIG", self.path),
            patch.object(abra, "cli", return_value={"revision": "test"}),
            patch("general_rollout.engine.grade.RUNS", self.root),
        ):
            judge = service.judge_config(lock)
            self.assertEqual(judge["service"], "renamed")
            self.assertEqual(judge["model"], GATEWAY_ID)
            for mid in (GATEWAY_ID, other["id"]):
                c = run.config(
                    recipe,
                    dict(
                        provider="renamed",
                        model=mid,
                        slots=32,
                        judge_slots=4,
                        verification_slots=6,
                    ),
                )
                self.assertEqual(c["service"], "renamed")
                self.assertEqual(quota(c).path, quota(judge).path)
                self.assertEqual(c["judge_route"], checks.route(judge))
                planned = abra.payload(
                    c, dict(env={}, secretEnv={}), "example", "local", inputs
                )
                self.assertNotIn(
                    b"synthetic-private-value", planned + encoded(c) + encoded(judge)
                )
                data = abra.authorize(planned, c)
                self.assertNotIn(b"unrelated-secret", data)
                env = json.loads(data)["env"]
                self.assertEqual(
                    env["ABRA_SESSION_AFFINITY_HEADER"], service.DIGEST_HEADER
                )
                sent = json.loads(env["ABRA_MODELS_JSON"])["providers"]
                self.assertEqual(list(sent), ["renamed"])
                self.assertEqual([m["id"] for m in sent["renamed"]["models"]], [mid])
                self.assertEqual(sent["renamed"]["apiKey"], gateway["apiKey"])
                self.assertTrue(service.gateway_headers(abra.provider(judge)))
            gateway["baseUrl"] = "https://other.invalid/v1"
            self.path.write_text(yaml.safe_dump(cfg))
            self.assertFalse(service.gateway_headers(gateway))
            with self.assertRaises(SetupError):
                service.judge_config(lock)
            with self.assertRaises(SetupError):
                abra.provider(judge)
            gateway["models"] = [other]
            self.path.write_text(yaml.safe_dump(cfg))
            with self.assertRaises(SetupError):
                service.judge_config(lock)

    def test_same_model_on_two_providers_isolated_from_fixed_judge(self):
        from general_rollout import cli
        from general_rollout.abra import service
        from general_rollout.engine.dispatch import service_capacity
        from general_rollout.paths import SetupError

        cfg = yaml.safe_load(self.path.read_bytes())
        providers = cfg["providers"]
        gateway = providers["simplex_gateway"]
        lab = providers["lab"]
        lab["apiKey"] = "lab-only-credential"
        lab["models"].append(dict(gateway["models"][0]))
        self.path.write_text(yaml.safe_dump(cfg))
        registered = self.cli("models")["models"]
        self.assertEqual(
            {m["provider"] for m in registered if m["id"] == GATEWAY_ID}, set(providers)
        )
        spec = self.root / "task_spec.json"
        spec.write_bytes(
            encoded(
                dict(mode="solve", tools=[], execution_env="local", timeout_sec=10800)
            )
        )
        inputs = {"x": (self.root, {spec.name: sha(spec.read_bytes())})}
        recipe = Recipe("general_eval_v2", repo="abralite")
        with (
            patch.object(settings, "CONFIG", self.path),
            patch.object(abra, "cli", return_value={"revision": "test"}),
            patch.object(cli, "initialize"),
            patch.object(
                run, "execute", side_effect=lambda root, request, recipe: request
            ),
        ):
            parser = cli.parser()
            judge = service.judge_config(recipe.config["judge"])
            self.assertEqual(judge["service"], "simplex_gateway")
            self.assertEqual(abra.provider(judge)["apiKey"], gateway["apiKey"])
            for name, other in (("simplex_gateway", "lab"), ("lab", "simplex_gateway")):
                flags = [*TARGET, "--provider", name, "--model", GATEWAY_ID]
                request = cli.perform(
                    parser.parse_args(
                        [
                            "run",
                            *flags,
                            "--name",
                            "offline",
                            "--slots",
                            "701",
                            "--judge-slots",
                            "7",
                            "--verification-slots",
                            "3",
                        ]
                    )
                )
                c = run.config(recipe, request)
                self.assertEqual(c["service"], name)
                self.assertEqual(c["judge_route"], checks.route(judge))
                self.assertEqual(
                    service_capacity(c, judge),
                    (True, 708) if name == "simplex_gateway" else (False, 701),
                )
                plan = abra.payload(
                    c, dict(env={}, secretEnv={}), "example", "local", inputs
                )
                actual = abra.authorize(plan, c)
                sent = json.loads(json.loads(actual)["env"]["ABRA_MODELS_JSON"])[
                    "providers"
                ]
                self.assertEqual(list(sent), [name])
                self.assertEqual(sent[name]["apiKey"], providers[name]["apiKey"])
                self.assertEqual([m["id"] for m in sent[name]["models"]], [GATEWAY_ID])
                self.assertNotIn(providers[other]["apiKey"].encode(), actual)
                for provider in providers.values():
                    self.assertNotIn(
                        provider["apiKey"].encode(),
                        encoded([request, c]) + plan,
                    )
                with self.assertRaises(ValueError):
                    abra.authorize(plan, dict(c, service=other))
            lab["baseUrl"] = gateway["baseUrl"] + "/"
            self.path.write_text(yaml.safe_dump(cfg))
            with self.assertRaisesRegex(SetupError, "多个 provider"):
                service.judge_config(recipe.config["judge"])

    def test_native_json_round_trip_and_transport_isolation(self):
        cfg = yaml.safe_load(self.path.read_bytes())
        mid = "Vendor/Reasoner.v2:2026"
        spec = cfg["providers"]["lab"]
        spec.update(
            baseUrl="https://api.example.org/custom/",
            apiKey="selected-secret",
            headers={"X-Example": "private-header"},
            futureProvider={"stream": [False, 7, None]},
        )
        model = spec["models"][0]
        model.update(
            id=mid,
            thinkingLevelMap={"off": "none", "max": "high"},
            futureModel=["new", {"items": [1, True]}],
            extra_body={"nested": 1},
            samplingParams={"temperature": 0.2, "futureFlag": "value"},
        )
        model["compat"]["futureCompat"] = {"off": False}
        spec["models"].append(dict(id="other-id", headers={"X": "other-model-secret"}))
        native_json = json.dumps({"providers": cfg.pop("providers")})
        cfg.update(json.loads(native_json))
        self.path.write_text(yaml.safe_dump(cfg, sort_keys=False))
        expected = dict(spec, models=[model])
        recipe = Recipe("general_eval_v2", repo="abranext")
        with (
            patch.object(settings, "CONFIG", self.path),
            patch.object(abra, "cli", return_value={"revision": "fixture"}),
        ):
            c = run.config(
                recipe,
                dict(
                    provider="lab",
                    model=mid,
                    slots=400,
                    judge_slots=4,
                    verification_slots=6,
                ),
            )
            self.assertEqual(abra.provider(c), expected)
            self.assertEqual(c["judge_route"], checks.judge(recipe.config["judge"]))
            clear = dict(env={}, secretEnv={})
            for tools, kind in ((False, "local"), (True, "dind")):
                folder = self.root / "inputs"
                folder.mkdir(exist_ok=True)
                spec_file = folder / "task_spec.json"
                spec_file.write_bytes(
                    encoded(
                        dict(
                            execution_env=kind,
                            timeout_sec=10800,
                            mode="solve",
                            tools=["bash"] if tools else [],
                            **(
                                {"limits": c["dind"]["inner_container"]}
                                if tools
                                else {}
                            ),
                        )
                    )
                )
                inputs = {
                    "one": (folder, {"task_spec.json": sha(spec_file.read_bytes())})
                }
                planned = abra.payload(
                    c,
                    clear,
                    "officeqa_pro_v1" if tools else "aa_omniscience_public_v1_1",
                    kind,
                    inputs,
                )
                for secret in (
                    "synthetic-private-value",
                    "selected-secret",
                    "private-header",
                    "other-model-secret",
                ):
                    self.assertNotIn(secret.encode(), planned + encoded(c))
                actual = abra.authorize(planned, c)
                self.assertNotIn(b"other-model-secret", actual)
                self.assertNotIn(b"synthetic-private-value", actual)
                body = json.loads(actual)
                self.assertNotIn("_selection", body)
                sent = json.loads(body["env"]["ABRA_MODELS_JSON"])
                current = dict(
                    model,
                    contextWindow=360000 if tools else 400000,
                    maxTokens=65536 if tools else 262144,
                    samplingParams={
                        "temperature": 1.0,
                        "top_p": 1.0,
                        "futureFlag": "value",
                    },
                )
                self.assertEqual(
                    sent, {"providers": {"lab": dict(spec, models=[current])}}
                )
                self.assertEqual(
                    abra.audit_entry(c, current)["thinkingLevelMap"], {"max": "high"}
                )

    def test_repeated_full_setup_is_read_only_and_never_dispatches(self):
        from general_rollout import cli

        self.path.write_text(
            yaml.safe_dump(
                {
                    "data": {},
                    "agenticfs": dict(host="host", user="account", password="secret"),
                }
            )
        )
        saved = self.path.read_bytes()
        stamp = self.path.stat().st_mtime_ns
        with (
            patch.object(cli, "initialize"),
            patch.object(settings, "CONFIG", self.path),
            patch.object(cli.checks, "tools", return_value={"ssh": True, "abra": True}),
            patch.object(cli, "prepare_data", return_value={}) as prepare,
            patch.object(checks.agenticfs, "sessions"),
            patch.object(checks.inventory, "scan", return_value=[]) as online,
            patch.object(checks, "adapter", return_value=(object(), None, "local")),
            patch.object(checks, "build", side_effect=AssertionError),
            patch.object(abra, "cli", side_effect=AssertionError),
            patch.object(settings, "registered", side_effect=AssertionError),
            patch.object(run, "execute", side_effect=AssertionError),
        ):
            for _ in range(2):
                result = cli.perform(
                    cli.parser().parse_args(["setup", "--recipe", "general_eval_v2"])
                )
                self.assertTrue(result["ready"])
                self.assertTrue(
                    {"slots", "models", "repo", "commit"}.isdisjoint(result)
                )
            self.assertEqual(prepare.call_count, 2)
            self.assertEqual(online.call_count, 2)
        self.assertEqual(
            (self.path.read_bytes(), self.path.stat().st_mtime_ns), (saved, stamp)
        )
