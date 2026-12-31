import json
import subprocess
import unittest
from unittest.mock import patch

from general_rollout.abra import analysis_host as host
from general_rollout.abra import registry, registry_worker
from general_rollout.engine.files import sha
from general_rollout.paths import SetupError


class Analysis(unittest.TestCase):
    def test_mount_must_match_exactly_one_owner(self):
        public = dict(host="example.test", user="worker", host_key="ssh-ed25519 Zm9v")
        session = "/mount/tenant/user/sessions"
        with (
            patch.object(host, "python") as remote,
            patch.object(
                host.config,
                "analysis",
                side_effect=lambda: dict(public, password="private"),
            ),
        ):
            remote.return_value = json.dumps([session, "/mount/tenant/other/sessions"])
            result = host.resolve("user")
            self.assertEqual(
                result, dict(tenant="tenant", analysis=dict(public, mount="/mount"))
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
