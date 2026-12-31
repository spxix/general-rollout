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

    def test_login_only_fills_placeholders(self):
        from general_rollout.abra import platform
        from general_rollout.paths import CONFIGS

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(platform, "PRIVATE", Path(tmp)),
        ):
            path = Path(tmp) / "environment.json"
            path.touch(mode=0o600)
            path.write_bytes((CONFIGS / "environment.json").read_bytes())
            account = dict(id="tester", email="tester@example.org")
            platform.configure_identity(account)
            saved = path.read_bytes()
            self.assertEqual(json.loads(saved)["owner"], "tester")
            self.assertEqual(json.loads(saved)["email"], account["email"])
            platform.configure_identity(account)
            with self.assertRaises(SetupError):
                platform.configure_identity(dict(account, id="other"))
            self.assertEqual(path.read_bytes(), saved)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_workspace_cli_is_installed_only_when_missing(self):
        from general_rollout.data import environments

        with (
            patch.object(
                environments.shutil, "which", side_effect=["abra", None, "npm", "abra"]
            ),
            patch.object(
                environments, "secure", return_value=Path("/workspace/.local/abra")
            ),
            patch.object(environments.subprocess, "run") as npm,
        ):
            self.assertEqual(environments.abra_cli(), "available")
            npm.assert_not_called()
            npm.return_value.returncode = 0
            self.assertEqual(environments.abra_cli(offline=True), "installed")
            args = npm.call_args.args[0]
            self.assertIn("--offline", args)
            self.assertIn("@spxix/abra-cli@0.1.21", args)
            self.assertEqual(args[args.index("--prefix") + 1], "/workspace/.local/abra")

    def test_read_only_check_and_automatic_math_preparation(self):
        from general_rollout.grading import install_math

        with (
            patch.object(install_math.analysis_host, "ssh") as ssh,
            patch.object(install_math, "upload") as upload,
            patch.object(install_math, "grade_batch") as grade,
        ):
            ssh.return_value = b"missing\n"
            self.assertEqual(install_math.ensure(provision=False), "install_on_run")
            upload.assert_not_called()
            grade.assert_not_called()
            self.assertEqual(install_math.ensure(provision=True), "ready")
            grade.assert_called_once_with([])
            ssh.return_value = b"ready\n"
            self.assertEqual(install_math.ensure(provision=True), "ready")
            upload.assert_called_once()
            ssh.side_effect = RuntimeError
            with self.assertRaises(RuntimeError):
                install_math.ensure(provision=True)
            upload.assert_called_once()
