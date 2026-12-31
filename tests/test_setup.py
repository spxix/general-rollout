import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from general_rollout.abra import checks, registry
from general_rollout.data.recipe import Recipe
from general_rollout.engine.files import sha
from general_rollout.paths import EXAMPLE, SetupError

TARGET = ("--recipe", "general_eval_v2", "--repo", "abralite")


class Setup(unittest.TestCase):
    def test_cli_requires_the_exact_selection_before_setup(self):
        from contextlib import redirect_stderr
        from io import StringIO

        from general_rollout import cli

        parser = cli.parser()

        def reject(argv, flag):
            with (
                self.subTest(argv=argv),
                redirect_stderr(StringIO()) as error,
                self.assertRaises(SystemExit) as caught,
            ):
                parser.parse_args(argv)
            self.assertEqual(caught.exception.code, 2)
            self.assertIn(flag, error.getvalue())

        with (
            patch.object(cli, "initialize", side_effect=AssertionError),
            patch.object(cli.checks, "tools", side_effect=AssertionError),
        ):
            reject(["setup"], "--recipe")
            reject(["setup", *TARGET], "--repo")
            reject(["setup", *TARGET[:2], "--commit", "a" * 40], "--commit")
            with self.assertRaises(SetupError):
                cli.perform(parser.parse_args(["setup", "--recipe", "missing"]))
            for action in ("images", "run"):
                start = [action]
                if action == "run":
                    start += [
                        "--name",
                        "check",
                        "--provider",
                        "lab",
                        "--model",
                        "model",
                        "--slots",
                        "1",
                        "--judge-slots",
                        "2",
                        "--verification-slots",
                        "3",
                    ]
                reject([*start, *TARGET[2:]], "--recipe")
                reject([*start, *TARGET[:2]], "--repo")
                reject([*start, *TARGET[:3], "unknown"], "--repo")
                for flags in (
                    ["--recipe", "missing", *TARGET[2:]],
                    [*TARGET, "--commit", "a" * 40],
                    [*TARGET, "--commit", ""],
                ):
                    with self.assertRaises(SetupError):
                        cli.perform(parser.parse_args([*start, *flags]))
        for op in ("prepare", "verify"):
            reject(["data", op], "--recipe")
            reject(["data", op, *TARGET], "--repo")
            with (
                patch.object(cli, "initialize"),
                patch.object(checks, "build", side_effect=AssertionError),
                patch.object(cli, "prepare_data") as prepare,
            ):
                cli.perform(parser.parse_args(["data", op, *TARGET[:2]]))
                self.assertNotIn("repo", prepare.call_args.args[0].config)
        for flag in (
            "--recipe",
            "--repo",
            "--commit",
            "--provider",
            "--model",
            "--slots",
            "--judge-slots",
            "--verification-slots",
        ):
            reject(["resume", "saved", flag, "x"], flag)

    def test_private_config_is_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            work = root / "workspace"
            (root / "abra").symlink_to(sys.executable)

            def cli(*args, expected=0):
                proc = subprocess.run(
                    [sys.executable, "-B", "-m", "general_rollout.cli", *args],
                    env=dict(
                        os.environ,
                        HOME=str(home),
                        PATH=str(root) + os.pathsep + os.environ["PATH"],
                        ROLLOUT_HOME=str(work),
                    ),
                    cwd=root,
                    stdin=subprocess.DEVNULL,
                    timeout=15,
                    capture_output=True,
                )
                self.assertEqual(proc.returncode, expected)
                if expected:
                    return proc.stderr.decode()
                self.assertNotIn(b"fixture", proc.stdout + proc.stderr)
                return json.loads(proc.stdout) if proc.stdout else {}

            self.assertEqual(cli("init")["created"], ".private/config.yaml")
            self.assertEqual([p.name for p in work.iterdir()], [".private"])
            target = work / ".private/config.yaml"
            self.assertEqual(target.stat().st_mode & 0o777, 0o600)
            self.assertEqual(target.parent.stat().st_mode & 0o777, 0o700)
            self.assertEqual(target.read_bytes(), EXAMPLE.read_bytes())
            self.assertFalse((work / "config.yaml").exists())
            target.unlink()
            self.assertIn("rollout init", cli("setup", *TARGET[:2], expected=1))
            self.assertFalse(target.exists())
            cli("init")
            self.assertIn("host", cli("setup", *TARGET[:2], expected=1))
            content = b"# fixture\n" + target.read_bytes().replace(
                b'hf_token: ""', b'hf_token: "custom"'
            )
            for data in (b"token: [fixture", b"key: fixture\nkey: 1", b"{}", content):
                target.write_bytes(data)
                before = target.stat().st_mtime_ns
                self.assertEqual(cli("init"), {"skipped": ".private/config.yaml"})
                cli("setup", *TARGET[:2], expected=1)
                self.assertEqual(
                    (target.read_bytes(), target.stat().st_mtime_ns), (data, before)
                )
            target.chmod(0o644)
            cli("setup", *TARGET[:2], expected=1)
            self.assertEqual(target.stat().st_mode & 0o777, 0o644)
            target.chmod(0o600)
            self.assertEqual(
                cli("models")["models"][0]["id"], "deepseek-v4.1-flash-1214"
            )
            alternate = work / "other"
            target.rename(alternate)
            target.symlink_to(alternate)
            cli("setup", *TARGET[:2], expected=1)
            self.assertEqual(alternate.read_bytes(), content)

    def test_setup_lists_all_missing_tools(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("git", "uv"):
                (root / name).symlink_to(sys.executable)
            p = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    "-m",
                    "general_rollout.cli",
                    "setup",
                    *TARGET[:2],
                ],
                cwd=root,
                env=dict(os.environ, PATH=tmp, ROLLOUT_HOME=tmp),
                stdin=subprocess.DEVNULL,
                timeout=10,
                capture_output=True,
                text=True,
            )
            self.assertEqual(p.returncode, 1)
            self.assertIn("ssh、abra", p.stderr)
            self.assertFalse((root / ".private").exists())
            p = subprocess.run(
                [sys.executable, "-B", "-m", "general_rollout.cli", "init"],
                cwd=root,
                env=dict(os.environ, PATH="", ROLLOUT_HOME=tmp),
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=10,
                check=True,
            )
            self.assertEqual(json.loads(p.stdout), {"created": ".private/config.yaml"})

    def test_setup_never_loads_harness_and_run_requires_a_build(self):
        from general_rollout import cli
        from general_rollout.data import recipe
        from general_rollout.paths import RECIPES

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(recipe, "RECIPES", Path(tmp)),
        ):
            name = "general_eval_v2"
            folder = Path(tmp) / name
            folder.mkdir()
            for file in ("recipe.json", "inventory.json"):
                (folder / file).write_bytes((RECIPES / name / file).read_bytes())
            with (
                patch.object(cli, "initialize"),
                patch.object(checks, "tools", return_value={}),
                patch.object(cli.agenticfs, "settings"),
                patch.object(cli, "prepare_data", return_value={}),
                patch.object(checks, "environment", return_value={}),
            ):
                parser = cli.parser()
                self.assertTrue(
                    cli.perform(parser.parse_args(["setup", *TARGET[:2]]))["ready"]
                )
                for repo in ("abralite", "abranext"):
                    args = parser.parse_args(
                        [
                            "run",
                            *TARGET[:2],
                            "--repo",
                            repo,
                            "--name",
                            "test",
                            "--provider",
                            "lab",
                            "--model",
                            "test",
                            "--slots",
                            "5",
                            "--dataset",
                            "apex_2025",
                        ]
                    )
                    with self.assertRaisesRegex(SetupError, "构建凭证"):
                        cli.perform(args)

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
            (target,) = checks.images(
                Recipe("general_eval_v2", selected=["apex_2025"], repo="abralite")
            )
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
