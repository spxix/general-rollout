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


class Registration(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.private = self.root / ".private"
        self.env = dict(os.environ, HOME=folder.name, ROLLOUT_HOME=folder.name)
        self.cli("setup")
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
        checks = self.cli("doctor", "--model", "reasoner-v1", expected=1)["checks"]
        self.assertTrue(checks["model"] and checks["judge"])
        self.assertFalse(checks["eval_pre_session"])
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
with patch.object(abra, "cli", return_value={"revision": "fixture"}),patch.object(run.checks,"identity",return_value={"owner":"demo","email":"me"}):
    recipe = Recipe()
    cfg = run.config(recipe, "reasoner-v1", 30)
    assert cfg["judge_route"] == run.config(recipe,"deepseek-v4.1-flash-1214",30)["judge_route"]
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
            [sys.executable, "-B", "-m", "general_rollout.cli", "run", *args],
            env=self.env,
            cwd=self.root,
            capture_output=True,
        )
        self.assertEqual(result.returncode, code)
        self.assertIn(message, result.stderr.decode())
        self.assertNotIn(b"synthetic-private-value", result.stdout + result.stderr)
        self.assertFalse(any((self.root / "runs").iterdir()))

    def test_run_requires_all_three_arguments_before_setup(self):
        flags = ["--name", "test", "--model", GATEWAY_ID, "--slots", "400"]
        for i in (0, 2, 4):
            self.reject(flags[:i] + flags[i + 2 :], flags[i], 2)
        self.reject([], "--model", 2)
        for value in ("0", "-1", "701", "1.5", "abc", "1_0"):
            self.reject(
                flags[:-1] + [value], "--slots", 1 if value in ("0", "701") else 2
            )
        for value in ("flash", "DEEPSEEK-V4.1-FLASH-1214", "not-listed"):
            self.reject(flags[:3] + [value] + flags[4:], "未登记")

    def test_duplicate_ids_and_non_native_layout_rejected(self):
        original = yaml.safe_load(self.path.read_bytes())
        args = ["--name", "test", "--model", GATEWAY_ID, "--slots", "400"]
        for name in ("lab", "simplex_gateway"):
            data = json.loads(json.dumps(original))
            data["providers"][name]["models"].append({"id": GATEWAY_ID})
            self.path.write_text(yaml.safe_dump(data))
            self.reject(args, "不唯一")
        self.path.write_text(
            yaml.safe_dump(dict(original, defaults={"model": GATEWAY_ID, "slots": 12}))
        )
        self.reject(args, "未知项")
        original["providers"]["lab"]["models"] = {"old": {"id": "reasoner-v1"}}
        self.path.write_text(yaml.safe_dump(original))
        self.reject(args, "数组")

    def test_raw_id_and_slots_are_carried_into_request(self):
        got = self.command(
            "-c",
            """
import json
from unittest.mock import patch
from general_rollout import cli
from general_rollout.engine import run
with patch.object(cli.platform,"identity"),patch.object(run,"execute",side_effect=lambda path,request,offline: request),patch.object(cli.checks,"local",return_value={"ok":True}):
    args=cli.parser().parse_args(["run","--name","my-eval","--model","deepseek-v4.1-flash-1214","--slots","400"])
    print(json.dumps(cli.perform(args)))
""",
        )
        self.assertEqual((got["model"], got["slots"]), (GATEWAY_ID, 400))
        self.assertEqual(got["repo"], "abralite")
        self.assertEqual(got["commit"], "c3532280db9ecc7c5e259faed59a33feb907f58c")
        self.assertFalse(any((self.root / "runs").iterdir()))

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
        recipe = Recipe()
        lock = recipe.config["judge"]
        self.assertTrue({"quota", "service"}.isdisjoint(lock))
        self.path.write_text(yaml.safe_dump(cfg))
        spec = self.root / "task_spec.json"
        spec.write_bytes(encoded(dict(tools=[], mode="solve", execution_env="local")))
        inputs = {"item": (self.root, {spec.name: sha(spec.read_bytes())})}
        with (
            patch.object(settings, "CONFIG", self.path),
            patch.object(
                checks, "identity", return_value={"owner": "demo", "email": "me"}
            ),
            patch.object(abra, "cli", return_value={"revision": "test"}),
            patch("general_rollout.engine.grade.RUNS", self.root),
        ):
            judge = service.judge_config(lock)
            self.assertEqual(judge["service"], "renamed")
            self.assertEqual(judge["model"], GATEWAY_ID)
            for mid in (GATEWAY_ID, other["id"]):
                c = run.config(recipe, mid, 32)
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
        recipe = Recipe(repo="abranext")
        with (
            patch.object(settings, "CONFIG", self.path),
            patch.object(
                checks, "identity", return_value={"owner": "demo", "email": "me"}
            ),
            patch.object(abra, "cli", return_value={"revision": "fixture"}),
        ):
            c = run.config(recipe, mid, 400)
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
                            mode="solve",
                            tools=["bash"] if tools else [],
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
                    contextWindow=320000 if tools else 400000,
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
        saved = self.path.read_bytes()
        stamp = self.path.stat().st_mtime_ns
        result = self.command(
            "-c",
            """
import json
from unittest.mock import patch
from general_rollout import cli
from general_rollout.abra import abra
with patch.object(cli.platform,"session"),patch.object(cli.checks,"identity",return_value={"owner":"demo","email":"me"}),patch.object(cli.checks,"local",return_value={"ok":True}),patch.object(abra,"cli",return_value={"revision":"test"}),patch.object(cli,"prepare_data",return_value={}) as prepare,patch.object(cli.checks,"environment",return_value={}) as online,patch.object(cli.run,"execute",side_effect=AssertionError):
    for _ in range(2):
        result=cli.perform(cli.parser().parse_args(["setup"]))
    assert prepare.call_count==online.call_count==2
    assert not {"slots","model"}.intersection(online.call_args.args[1])
    assert not {"slots","model"}.intersection(result)
    print(json.dumps(result))
""",
        )
        self.assertTrue(result["ready"])
        self.assertEqual(
            (self.path.read_bytes(), self.path.stat().st_mtime_ns), (saved, stamp)
        )
        self.assertFalse(any((self.root / "runs").iterdir()))
