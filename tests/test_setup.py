import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

from general_rollout import config
from general_rollout.abra import checks, registry, registry_worker
from general_rollout.data.recipe import Recipe
from general_rollout.engine.files import sha
from general_rollout.paths import EXAMPLE, SetupError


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
                return json.loads(proc.stdout) if proc.stdout else {}

            self.assertEqual(cli("setup")["created"], ".private/config.yaml")
            target = work / ".private/config.yaml"
            self.assertEqual(target.stat().st_mode & 0o777, 0o600)
            self.assertEqual(target.parent.stat().st_mode & 0o777, 0o700)
            self.assertEqual(target.read_bytes(), EXAMPLE.read_bytes())
            self.assertFalse((work / "config.yaml").exists())
            content = b"# fixture\n" + target.read_bytes().replace(
                b'tenant: ""', b'tenant: "custom"'
            )
            for data in (b"token: [fixture", b"key: fixture\nkey: 1", b"{}", content):
                target.write_bytes(data)
                before = target.stat().st_mtime_ns
                cli("setup", expected=1)
                self.assertEqual(
                    (target.read_bytes(), target.stat().st_mtime_ns), (data, before)
                )
            target.chmod(0o644)
            cli("setup", expected=1)
            self.assertEqual(target.stat().st_mode & 0o777, 0o644)
            target.chmod(0o600)
            self.assertFalse(cli("doctor", expected=1)["checks"]["eval_pre_session"])
            self.assertEqual(
                cli("models")["models"][0]["id"], "deepseek-v4.1-flash-1214"
            )
            alternate = work / "other"
            target.rename(alternate)
            target.symlink_to(alternate)
            cli("setup", expected=1)
            self.assertEqual(alternate.read_bytes(), content)

    def test_only_pinned_registry_receives_temporary_authorization(self):
        with (
            patch.object(registry, "token") as token,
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

    def test_login_resolves_identity_without_editing_yaml(self):
        from general_rollout.abra import platform

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(config, "CONFIG", Path(tmp) / "config.yaml"),
            patch.object(platform, "LOGIN", Path(tmp)),
            patch.object(
                platform,
                "identity",
                return_value={"id": "user", "email": "me@example.org"},
            ) as identity,
        ):
            config.create()
            path = config.CONFIG
            saved = b"# my comment\n" + path.read_bytes().replace(
                b'tenant: ""', b'tenant: "test"'
            )
            path.write_bytes(saved)
            with (
                patch("subprocess.call", return_value=0) as login,
                patch.object(platform, "secure"),
            ):
                self.assertEqual(platform.ensure_login(), "authorized")
                login.assert_called_once()
            (Path(tmp) / "session.json").touch()
            self.assertEqual(platform.ensure_login(), "reused")
            self.assertEqual(
                config.check_identity(identity.return_value)["owner"], "user"
            )
            self.assertEqual(path.read_bytes(), saved)
            account = yaml.safe_load(saved)
            account["abra"]["owner"] = "other"
            path.write_text(yaml.safe_dump(account))
            changed = path.read_bytes()
            with self.assertRaises(SetupError):
                platform.ensure_login()
            self.assertEqual(path.read_bytes(), changed)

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
            patch.dict(os.environ),
        ):
            self.assertEqual(environments.abra_cli(), "available")
            npm.assert_not_called()
            npm.return_value.returncode = 0
            self.assertEqual(environments.abra_cli(), "installed")
            args = npm.call_args.args[0]
            self.assertEqual(
                os.get_exec_path()[0], "/workspace/.local/abra/node_modules/.bin"
            )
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
