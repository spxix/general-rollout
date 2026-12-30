"""Exercise the registration instructions without a network or user credentials."""

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

DOC = Path(__file__).resolve().parents[1] / "docs/models.md"


class Registration(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.private = self.root / ".private"
        self.env = dict(os.environ, HOME=folder.name, ROLLOUT_HOME=folder.name)
        self.cli("setup", "config")
        instructions = DOC.read_text()
        provider, alias = map(
            json.loads, re.findall(r"```json\n(.*?)```", instructions, re.S)
        )
        self.merge("models.json", "providers", provider)
        environment = self.private / "environment.json"
        identity = json.loads(environment.read_text())
        identity.update(owner="fixture", tenant="demo", email="fixture@example.org")
        environment.write_text(json.dumps(identity))
        self.merge("environment.json", "models", alias)
        lab = re.search(r"```ini\n(.*?)```", instructions, re.S).group(1)
        for service, template in [
            ("lab", lab),
            (
                "ds_flash_1214_gateway",
                (self.private / "llm/ds_flash_1214_gateway.env").read_text(),
            ),
        ]:
            path = self.private / "llm" / (service + ".env")
            path.touch(mode=0o600)
            path.write_text(
                template.replace("token=\n", "token=synthetic-private-value\n")
            )

    def merge(self, name, field, value):
        path = self.private / name
        config = json.loads(path.read_text())
        config[field].update(value)
        path.write_text(json.dumps(config))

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
    print(json.dumps(abra.entry(cfg, {}, "office", tools=True)))
""",
        )
        self.assertEqual(result["id"], "reasoner-v1")
        self.assertEqual(result["thinkingLevelMap"], {"max": "high"})
        self.assertEqual(result["maxTokens"], 65536)
        self.assertEqual(result["samplingParams"], {"temperature": 1, "top_p": 1})

    def test_reject_nonexistent_model_without_affecting_judge(self):
        self.merge(
            "environment.json",
            "models",
            {"bad": {"service": "lab", "model": "not-listed", "quota": "lab-team"}},
        )
        checks = self.cli("doctor", "--model", "bad", expected=1)["checks"]
        self.assertFalse(checks["model"])
        self.assertTrue(checks["judge"])
