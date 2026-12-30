import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from general_rollout.abra import checks, registry, registry_worker
from general_rollout.data.recipe import Recipe
from general_rollout.engine.files import sha
from general_rollout.paths import SetupError


class Setup(unittest.TestCase):
    def test_private_config_is_idempotent_and_ignores_global_login(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            global_file = home / ".config/spx-lab-orchestrator/session.json"
            global_file.parent.mkdir(mode=0o700, parents=True)
            global_file.write_text(
                json.dumps(
                    dict(
                        baseUrl="https://eval-pre.simplexfoundry.com", cookie="fixture"
                    )
                )
            )
            global_file.chmod(0o600)
            work = root / "workspace"

            def cli(*args, expected=0):
                proc = subprocess.run(
                    [sys.executable, "-B", "-m", "general_rollout.cli", *args],
                    env=dict(
                        os.environ,
                        HOME=str(home),
                        XDG_CONFIG_HOME=str(home / ".config"),
                        ROLLOUT_HOME=str(work),
                    ),
                    cwd=root,
                    capture_output=True,
                )
                self.assertEqual(proc.returncode, expected)
                self.assertNotIn(b"fixture", proc.stdout + proc.stderr)
                return json.loads(proc.stdout)

            self.assertEqual(len(cli("setup", "config")["created"]), 3)
            target = work / ".private/llm/ds_flash_1214_gateway.env"
            self.assertEqual(target.stat().st_mode & 0o777, 0o600)
            target.write_text(
                "token=fixture\nurl=https://llm-gw-pre.simplexfoundry.com/v1\n"
            )
            self.assertEqual(cli("setup", "config")["created"], [])
            self.assertIn("fixture", target.read_text())
            self.assertFalse(cli("doctor", expected=1)["checks"]["eval_pre_session"])
            self.assertEqual(cli("models")["models"][0]["alias"], "flash")

    def test_only_pinned_registry_receives_temporary_authorization(self):
        with (
            patch.object(registry, "token") as token,
            patch.object(registry, "private_text"),
            patch.object(registry.analysis_host, "ssh") as ssh,
        ):
            with self.assertRaises(SetupError):
                registry.verify(["example.invalid/repo@sha256:" + "a" * 64], "instance")
            token.assert_not_called()
            token.return_value = ("account", "temporary-fixture")
            refs = checks.images(Recipe(selected=["apex"]))
            ssh.return_value = b'["ok"]'
            registry.verify(refs, "instance")
            self.assertNotIn("temporary-fixture", ssh.call_args.args[0])
            self.assertEqual(json.loads(ssh.call_args.args[1])["refs"], refs)
            ssh.return_value = b'["digest"]'
            with self.assertRaises(SetupError):
                registry.verify(refs, "instance")

    def test_registry_worker_hashes_raw_manifest(self):
        with (
            patch.object(Path, "is_file", return_value=True),
            patch.object(registry_worker.subprocess, "run") as proc,
        ):
            proc.return_value.returncode = 0
            proc.return_value.stdout = b"{}\n"
            self.assertEqual(
                registry_worker.inspect("repo@sha256:" + sha(b"{}"), {}), "ok"
            )
            self.assertEqual(
                registry_worker.inspect("repo@sha256:" + sha(b"other"), {}), "digest"
            )
