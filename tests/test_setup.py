import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from general_rollout.abra import checks, platform, registry
from general_rollout.data.recipe import Recipe
from general_rollout.engine.files import sha
from general_rollout.paths import EXAMPLE, SetupError


class Setup(unittest.TestCase):
    def test_private_config_is_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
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
                b'hf_token: ""', b'hf_token: "custom"'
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

    def test_native_login_and_wrong_environment(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.dict(os.environ, XDG_CONFIG_HOME=tmp),
            patch.object(platform, "_pinned", None),
            patch.object(platform.shutil, "which") as which,
        ):
            path = Path(tmp) / "spx-lab-orchestrator/session.json"
            path.parent.mkdir()
            which.return_value = None
            with self.assertRaisesRegex(SetupError, "安装"):
                platform.session()
            which.return_value = "abra"
            with self.assertRaisesRegex(SetupError, "登录"):
                platform.session()

            def save(url, value):
                path.write_text(json.dumps(dict(baseUrl=url, bearerToken=value)))
                path.chmod(0o600)

            save("https://wrong.invalid", "key")
            with self.assertRaisesRegex(SetupError, "环境"):
                platform.session()
            save(platform.ENDPOINT, "key")
            with patch.object(platform, "_request") as request:
                request.side_effect = platform.RolloutError(
                    "transport", "poll", status=401
                )
                with self.assertRaisesRegex(SetupError, "失效"):
                    platform.identity()
                request.side_effect = None
                request.return_value = b'{"id":"one", "email":"me"}'
                self.assertEqual(platform.identity(), {"id": "one", "email": "me"})
                with self.assertRaisesRegex(SetupError, "归属"):
                    platform.match(platform.identity(), dict(owner="other", email="me"))
                save(platform.ENDPOINT, "other")
                with self.assertRaisesRegex(SetupError, "切换"):
                    platform.session()

    def test_registry_does_not_send_auth_to_source(self):
        with (
            patch.object(registry, "connect") as connect,
            patch.object(registry, "skopeo") as tool,
            patch.object(registry, "token", return_value=("user", "key")),
            patch.object(registry, "tags", return_value={}) as tags,
        ):
            with self.assertRaises(SetupError):
                registry.verify(["example.invalid/repo@sha256:" + "a" * 64], {})
            connect.assert_not_called()
            (target,) = checks.images(Recipe(selected=["apex_2025"]))
            _, digest = registry.split(target)
            source = "source.example/repo/image:release"
            tool.return_value = "wrong"
            with self.assertRaises(SetupError):
                registry.sync(source, target)
            connect.assert_not_called()
            tool.reset_mock()
            tool.return_value = digest
            self.assertTrue(registry.sync(source, target))
            probe, copy, verify = tool.call_args_list
            self.assertEqual(probe.kwargs, {"source": True})
            self.assertTrue(copy.kwargs["copy"])
            self.assertTrue(copy.args[0].endswith("@" + digest))
            self.assertEqual(verify.args, (target,))
            tags.return_value = {"present": digest}
            tool.reset_mock()
            self.assertFalse(registry.sync(source, target))
            self.assertFalse(any(c.kwargs.get("copy") for c in tool.call_args_list))

    def test_raw_digest_and_protected_auth(self):
        ref = registry.REGISTRY + "/a/b@sha256:" + sha(b"{}")
        with (
            patch.object(registry.shutil, "which", return_value="skopeo"),
            patch.object(registry.subprocess, "run") as proc,
            patch.object(registry, "connect"),
            patch.object(registry, "token", return_value=("me", "secret")),
        ):
            proc.return_value.returncode = 0
            build = dict(image=ref, commit="a" * 40, platform="linux/amd64")
            config = dict(
                os="linux",
                architecture="amd64",
                config={
                    "Labels": {"org.opencontainers.image.revision": build["commit"]}
                },
            )
            proc.return_value.stdout = b"{}"
            proc.side_effect = [
                subprocess.CompletedProcess([], 0, stdout=raw)
                for raw in (b"{}", json.dumps(config).encode())
            ]
            registry.inspect([ref], build)
            self.assertIn("--config", proc.call_args.args[0])
            proc.side_effect = None
            self.assertNotIn("secret", str(proc.call_args))
            proc.return_value.stdout = b"{}\n"
            with self.assertRaises(SetupError):
                registry.inspect([ref], build)

    def test_public_source_selects_only_locked_linux_amd64(self):
        with (
            patch.object(registry.shutil, "which", return_value="skopeo"),
            patch.object(registry.subprocess, "run") as proc,
        ):
            item = dict(
                digest="sha256:" + "d" * 64,
                platform=dict(os="linux", architecture="amd64"),
            )
            other = dict(item, platform=dict(os="linux", architecture="arm64"))
            proc.return_value.returncode = 0
            proc.return_value.stdout = json.dumps(
                dict(manifests=[other, item])
            ).encode()
            self.assertEqual(
                registry.skopeo("public.example/image:1", source=True), item["digest"]
            )
            for variants in [[item, item], [other]]:
                proc.return_value.stdout = json.dumps(dict(manifests=variants)).encode()
                with self.assertRaises(SetupError):
                    registry.skopeo("public.example/image:1", source=True)
