import json
import subprocess
import unittest
from unittest.mock import patch

from general_rollout.abra import agenticfs as host
from general_rollout.abra import registry, registry_worker
from general_rollout.engine.files import sha
from general_rollout.paths import SetupError


class AgenticFS(unittest.TestCase):
    def test_mount_must_match_exactly_one_owner(self):
        public = dict(host="example.test", user="worker")
        session = "/mount/tenant/user/sessions"
        with (
            patch.object(host, "python") as remote,
            patch.object(
                host.config,
                "agenticfs",
                side_effect=lambda: dict(public, password="private"),
            ),
        ):
            remote.return_value = json.dumps([session, "/mount/tenant/other/sessions"])
            result = host.resolve("user")
            self.assertEqual(
                result, dict(tenant="tenant", agenticfs=dict(public, mount="/mount"))
            )
            self.assertEqual(host.sessions(dict(result, owner="user")), session)
            with self.assertRaises(SetupError):
                host.check(dict(result, tenant="another", owner="user"))
            for mounts in (
                [],
                ["/m/t/other/sessions"],
                [session, "/other/t/user/sessions"],
            ):
                remote.return_value = json.dumps(mounts)
                with self.assertRaises(SetupError):
                    host.resolve("user")

    def test_three_fields_only(self):
        fields = dict(host="login.test", user="user", password="private")
        with patch.object(host.config, "load") as load:
            load.return_value = {"agenticfs": fields}
            self.assertEqual(host.settings(), fields)
            for invalid in (
                {},
                dict(fields, extra="unused"),
                dict(fields, password=""),
            ):
                load.return_value = {"agenticfs": invalid}
                with self.assertRaises(SetupError):
                    host.settings()

    def test_native_confirmation_has_no_password_or_job_input(self):
        private = dict(host="login.test", user="user", password="fixture-private")
        unknown = subprocess.CompletedProcess(
            [],
            255,
            b"",
            b"No ED25519 host key is known for login.test\nHost key verification failed.",
        )
        changed = subprocess.CompletedProcess(
            [], 255, b"", b"REMOTE HOST IDENTIFICATION HAS CHANGED"
        )
        ok = subprocess.CompletedProcess([], 0, b"ok", b"")
        with (
            patch.object(host, "settings", return_value=private),
            patch.object(host, "_bound", private),
            patch.object(host, "_control") as control,
            patch.object(host.shutil, "which", return_value="/usr/bin/ssh"),
            patch.object(host.subprocess, "run") as run,
        ):
            control.name = "/tmp/example"
            run.side_effect = [unknown, subprocess.CompletedProcess([], 255), ok]
            self.assertEqual(host.ssh("true", b"job-input"), b"ok")
            first, prompt, retry = run.call_args_list
            self.assertEqual(first.args, retry.args)
            self.assertIn("StrictHostKeyChecking=yes", first.args[0])
            self.assertIn("StrictHostKeyChecking=ask", prompt.args[0])
            self.assertIn("PreferredAuthentications=none", prompt.args[0])
            self.assertEqual(prompt.kwargs["env"]["SSH_ASKPASS_REQUIRE"], "never")
            self.assertNotIn("ABRA_SSH_KEY_FILE", prompt.kwargs["env"])
            self.assertNotIn("input", prompt.kwargs)
            self.assertNotIn("fixture-private", str(first.args))
            for call in run.call_args_list:
                self.assertFalse(any("KnownHostsFile=" in arg for arg in call.args[0]))
            run.reset_mock()
            run.side_effect = [changed]
            with self.assertRaisesRegex(SetupError, "known_hosts"):
                host.ssh("true")
            self.assertEqual(run.call_count, 1)
            run.reset_mock()
            run.side_effect = [unknown, unknown, unknown]
            with self.assertRaisesRegex(SetupError, "known_hosts"):
                host.ssh("true")
            self.assertEqual(run.call_count, 3)

    def test_ephemeral_program_does_not_put_request_on_command_line(self):
        with patch.object(host, "ssh") as ssh:
            host.python("print('ok')", b"private")
            command, payload, _ = ssh.call_args.args
            self.assertIn("python3 -ISB", command)
            self.assertNotIn("private", command)
            self.assertEqual(payload, b"private")

    def test_check_uses_original_manifest_and_fails_closed(self):
        ref = registry.REGISTRY + "/test/target@sha256:" + sha(b"{}")
        build = dict(image=ref, commit="c" * 40, platform="linux/amd64")
        with (
            patch.object(registry, "connect"),
            patch.object(registry, "token", return_value=("user", "temporary")),
            patch.object(host, "python") as remote,
        ):
            remote.return_value = b'["ok"]'
            registry.verify([ref], build)
            code, payload = remote.call_args.args
            self.assertNotIn("temporary", code)
            self.assertEqual(json.loads(payload)["auth"], ["user", "temporary"])
            for status in ([], ["digest"], ["revision"], ["read"], ["missing"]):
                remote.return_value = json.dumps(status)
                with self.assertRaises(SetupError):
                    registry.verify([ref], build)
        with patch.object(subprocess, "run") as proc:
            proc.return_value.returncode = 0
            for output, status in [(b"{}", "ok"), (b"{}\n", "ok"), (b"bad", "digest")]:
                proc.return_value.stdout = output
                self.assertEqual(registry_worker.inspect(ref, "crane", {}), status)

    def test_harness_image_label_and_architecture(self):
        build = dict(commit="c" * 40, platform="linux/amd64")
        image = dict(
            os="linux",
            architecture="amd64",
            config={"Labels": {"org.opencontainers.image.revision": build["commit"]}},
        )
        self.assertTrue(registry_worker.matches(json.dumps(image), build))
        self.assertFalse(
            registry_worker.matches(json.dumps(image), dict(build, commit="d" * 40))
        )
        self.assertFalse(
            registry_worker.matches(
                json.dumps(image), dict(build, platform="linux/arm64")
            )
        )
