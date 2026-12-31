"""Exercise the registration instructions without a network or user credentials."""

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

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
        config["defaults"].update(model="candidate", slots=17)
        config["abra"].update(
            owner="fixture", tenant="demo", email="fixture@example.org"
        )
        config["analysis"].update(
            host="example.org",
            user="fake",
            host_key="key",
            password="synthetic-private-value",
        )
        config["registry"].update(
            access_key_id="synthetic-private-value",
            access_key_secret="synthetic-private-value",
        )
        config["data"]["hf_token"] = "synthetic-private-value"
        config["services"].update(example)
        for service in config["services"].values():
            service["token"] = "synthetic-private-value"
        self.path.write_text("# custom configuration\n" + yaml.safe_dump(config))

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
        aliases = self.cli("models")["models"]
        self.assertEqual({m["alias"] for m in aliases}, {"candidate", "flash"})
        checks = self.cli("doctor", "--model", "candidate", expected=1)["checks"]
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
with patch.object(abra, "cli", return_value={"revision": "fixture"}):
    recipe = Recipe()
    cfg = run.config(recipe, "candidate", 30)
    assert cfg["judge_route"] == run.config(recipe, "flash", 30)["judge_route"]
    assert cfg["route"] != cfg["judge_route"]
    assert cfg["route"]["host"] != cfg["route"]["sandbox"]
    assert "synthetic-private-value" not in json.dumps(cfg)
    print(json.dumps(abra.entry(cfg, {}, "office", tools=True)))
""",
        )
        self.assertEqual(result["id"], "reasoner-v1")
        self.assertEqual(result["thinkingLevelMap"], {"max": "high"})
        self.assertEqual(result["maxTokens"], 65536)
        self.assertEqual(result["samplingParams"], {"temperature": 1, "top_p": 1})

    def test_reject_nonexistent_model_without_affecting_judge(self):
        checks = self.cli("doctor", "--model", "bad", expected=1)["checks"]
        self.assertFalse(checks["model"])
        self.assertTrue(checks["judge"])

    def test_defaults_and_overrides_are_frozen_without_secrets(self):
        got = self.command(
            "-c",
            """
import json
from unittest.mock import patch
from general_rollout import cli
from general_rollout.engine import run
with patch.object(run,"execute",side_effect=lambda path,request,offline: request),patch.object(cli.checks,"local",return_value={"ok":True}):
    def request(*args):
        return cli.perform(cli.parser().parse_args(["run","--name","demo",*args]))
    print(json.dumps([request(),request("--model","flash","--slots","9")]))
""",
        )
        self.assertEqual(
            [(x["model"], x["slots"]) for x in got], [("candidate", 17), ("flash", 9)]
        )
        self.assertFalse(any((self.root / "runs").iterdir()))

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
with patch.object(cli.environments,"abra_cli",return_value="available"),patch.object(cli.platform,"ensure_login",return_value="reused"),patch.object(cli.checks,"local",return_value={"ok":True}),patch.object(abra,"cli",return_value={"revision":"test"}),patch.object(cli,"prepare_data",return_value={}) as prepare,patch.object(cli.checks,"online",return_value={}) as online,patch.object(cli.run,"execute",side_effect=AssertionError):
    for _ in range(2):
        result=cli.perform(cli.parser().parse_args(["setup"]))
    assert prepare.call_count==online.call_count==2
    assert online.call_args.kwargs["provision"] is True
    print(json.dumps(result))
""",
        )
        self.assertTrue(result["ready"])
        self.assertEqual(
            (self.path.read_bytes(), self.path.stat().st_mtime_ns), (saved, stamp)
        )
        self.assertFalse(any((self.root / "runs").iterdir()))
