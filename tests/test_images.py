import json
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace as Row
from unittest.mock import Mock, patch

from general_rollout.abra import (
    checks,
    registry,
)
from general_rollout.abra import (
    native_queue as queue,
)
from general_rollout.abra import registry_copy as mount
from general_rollout.data.recipe import Recipe
from general_rollout.engine.files import sha
from general_rollout.paths import SetupError

HOST = registry.REGISTRY
SOURCE = "docker.io/example/image:latest"
PIN = "sha256:" + sha(b"one")
OTHER = "sha256:" + sha(b"two")
BUILD = {"image": "other"}
DST = "ns/target"


def ref(repo, pin):
    return f"{HOST}/{repo}@{pin}"


class Instance(registry.ACR):
    """Exercise the real pagination, repository checks, queue and slot journal."""

    def __init__(self):
        super().__init__(None, None, "cri-test")
        self.repos = {}
        self.rules = {}
        self.tasks = {}
        self.calls = []
        self.origins = {"image": PIN}
        self.fail = None
        self.barrier = None

    def add(self, repo, tags, immutable=True):
        ns, name = repo.split("/")
        self.repos[repo] = Row(
            repo_type="PRIVATE",
            repo_name=name,
            repo_namespace_name=ns,
            repo_id=repo,
            tag_immutability=immutable,
            tags=tags.copy(),
        )

    def call(self, action, **kw):
        self.calls.append(action)

        def page(field, items):
            return Row(**{field: list(items)}, total_count=len(items), page_no=1)

        if action in ("get_repository", "create_repository"):
            repo = kw["repo_namespace_name"] + "/" + kw["repo_name"]
            if action == "create_repository":
                assert repo not in self.repos and kw["repo_type"] == "PRIVATE"
                self.add(repo, {}, kw["tag_immutability"])
            return self.repos.get(repo)
        if action == "list_repository":
            return page("repositories", self.repos.values())
        if action == "list_repo_tag":
            return page(
                "images",
                [
                    Row(tag=t, digest=h, status="NORMAL")
                    for t, h in self.repos[kw["repo_id"]].tags.items()
                ],
            )
        if action == "get_repo_tag":
            tag = kw["tag"]
            return Row(
                tag=tag, status="NORMAL", digest=self.repos[kw["repo_id"]].tags[tag]
            )
        if action == "get_instance":
            return Row(instance_specification="Enterprise_Basic")
        if action == "list_artifact_subscription_rule":
            return page("rules", self.rules.values())
        if action == "list_artifact_subscription_task":
            return page("tasks", self.tasks.values())
        if action == "create_artifact_subscription_rule":
            rid = "rule-" + str(len(self.rules))
            self.rules[rid] = Row(rule_id=rid, **kw)
            return self.rules[rid]
        if action == "get_artifact_subscription_rule":
            return self.rules[kw["rule_id"]]
        if action == "update_artifact_subscription_rule":
            assert kw["accelerate"] == "true" and kw["override"] in ("true", "false")
            kw.update(accelerate=True, override=kw["override"] == "true")
            self.rules[kw["rule_id"]] = Row(**kw)
            return
        if action == "create_artifact_subscription_task":
            rule = self.rules[kw["rule_id"]]
            assert (
                rule.accelerate
                and rule.platform == ["linux/amd64"]
                and rule.tag_regexp == "^latest$"
            )
            tid = "task-" + str(len(self.tasks))
            self.tasks[tid] = Row(
                task_id=tid,
                task_status="COMPLETED",
                namespace_name=rule.namespace_name,
                repo_name=rule.repo_name,
                task_result="SUCCESS",
                start_time=1,
                end_time=2,
            )
            target = self.repos[rule.namespace_name + "/" + rule.repo_name]
            assert (
                target.tag_immutability is False and bool(target.tags) == rule.override
            )
            target.tags["latest"] = self.origins[rule.source_repo_name]
            if self.fail == "uncertain":
                raise SetupError("unconfirmed response")
            return self.tasks[tid]
        if action == "get_artifact_subscription_task":
            if self.fail == "interrupted":
                raise SetupError("interrupted")
            if self.barrier:
                self.barrier.wait(timeout=4)
            return self.tasks[kw["task_id"]]
        if action == "get_artifact_subscription_task_result":
            return page(
                "task_results",
                [
                    Row(
                        status="COMPLETED",
                        result="FAILED" if self.fail == "detail" else "SUCCESS",
                        tag="latest",
                    )
                ],
            )
        raise AssertionError(action)

    def transfer(self, src, dst, pin, tag, commit):
        assert pin in self.repos[src].tags.values()
        if src != dst:
            assert tag not in self.repos[dst].tags and self.repos[dst].tag_immutability
            self.repos[dst].tags[tag] = pin
        return dict(digest=pin, layer_transfer_bytes=0)


class Images(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)
        self.api = Instance()
        self.fetch = self.enterContext(
            patch.object(registry, "skopeo", side_effect=AssertionError)
        )
        self.transfer = self.enterContext(
            patch.object(
                queue, "transfer", side_effect=lambda api, *a: api.transfer(*a)
            )
        )
        self.enterContext(patch.object(queue, "LOCAL", self.base))
        self.enterContext(patch("general_rollout.paths.WORK", self.base))
        self.enterContext(patch.object(registry, "connect", return_value=self.api))

    def sync(self, *pairs):
        return queue.synchronize(pairs, [dst for _, dst in pairs], BUILD)

    def test_recipe_bindings_and_cli(self):
        from general_rollout import cli

        r = Recipe("general_eval_v2", repo="abralite")
        pairs = list(checks.tool_images(r))
        refs = checks.images(r)
        self.assertEqual(
            (len(pairs), len(queue.group(pairs, refs)), len(refs)), (116, 109, 110)
        )
        self.assertEqual(sum(bool(s) for s, _ in pairs), 113)
        args = ["images", "--recipe", r.name, "--repo", "abralite"]
        with (
            patch.object(cli, "initialize"),
            patch.object(queue, "synchronize", return_value={}) as sync,
        ):
            cli.perform(cli.parser().parse_args([*args, "--sync-locked"]))
            self.assertEqual(list(sync.call_args.args[0]), pairs)
            cli.perform(
                cli.parser().parse_args(
                    [*args, "--sync", SOURCE, refs[0], "--sync", SOURCE, refs[1]]
                )
            )
            self.assertEqual(len(sync.call_args.args[0]), 2)
        with self.assertRaises(SetupError):
            queue.group([(SOURCE, ref(DST, PIN))], refs)

    def test_dedup_per_digest_multi_repo_and_idempotence(self):
        a = (SOURCE, ref(DST, PIN))
        b = (SOURCE, ref("ns/library", PIN))
        self.assertEqual(
            self.sync(a, a, b), dict(digests=1, targets=2, mount=2, subscribed=1)
        )
        count = len([x for x in self.api.calls if x.startswith("create")])
        self.assertEqual(self.sync(b, a), dict(digests=1, targets=2, reuse=2))
        self.assertEqual(
            len([x for x in self.api.calls if x.startswith("create")]), count
        )
        self.assertEqual(len(self.api.rules), 1)
        self.assertTrue(all(not p.stat().st_mode & 0o077 for p in self.base.rglob("*")))

    def test_foreign_rules_are_preserved_and_owned_slot_is_reused(self):
        for k in range(4):
            self.api.rules[str(k)] = Row(
                rule_id=str(k), namespace_name="ns", repo_name="other"
            )
        self.api.origins["second"] = OTHER
        self.sync(
            (SOURCE, ref(DST, PIN)),
            ("docker.io/example/second:latest", ref(DST, OTHER)),
        )
        self.assertEqual(len(self.api.rules), 5)
        self.assertEqual(self.api.calls.count("update_artifact_subscription_rule"), 1)
        self.assertTrue(
            all(self.api.rules[str(i)].repo_name == "other" for i in range(4))
        )
        self.api.rules["rule-4"].accelerate = False
        with self.assertRaisesRegex(SetupError, "规则已变更"):
            self.sync((SOURCE, ref(DST, "sha256:" + "5" * 64)))
        self.assertEqual(len(self.api.tasks), 2)

    def test_parallel_subscriptions(self):
        self.api.barrier = threading.Barrier(2)
        self.api.origins["second"] = OTHER
        self.sync(
            (SOURCE, ref(DST, PIN)),
            ("docker.io/example/second:latest", ref(DST, OTHER)),
        )
        self.assertEqual((len(self.api.rules), len(self.api.tasks)), (2, 2))

    def test_resume_confirmed_task_and_never_repeat_unknown_write(self):
        pair = (SOURCE, ref(DST, PIN))
        self.api.fail = "interrupted"
        with self.assertRaises(SetupError):
            self.sync(pair)
        self.api.fail = None
        self.assertEqual(self.sync(pair)["subscribed"], 1)
        self.assertEqual(len(self.api.tasks), 1)
        self.api.fail = "uncertain"
        other = (SOURCE, ref(DST, OTHER))
        with self.assertRaises(SetupError):
            self.sync(other)
        self.api.fail = None
        with self.assertRaisesRegex(SetupError, "状态未知"):
            self.sync(other)
        self.assertEqual(len(self.api.tasks), 2)

    def test_summary_success_cannot_hide_failed_detail(self):
        self.api.fail = "detail"
        with self.assertRaisesRegex(SetupError, "明细"):
            self.sync((SOURCE, ref(DST, PIN)))
        self.transfer.assert_not_called()
        self.assertFalse(list(self.base.rglob("complete.json")))

    def test_landing_digest_mismatch(self):
        with self.assertRaisesRegex(SetupError, "订阅结果"):
            self.sync((SOURCE, ref(DST, OTHER)))
        self.transfer.assert_not_called()

    def test_reuse_and_cross_repo_without_subscription_or_source_auth(self):
        self.api.add("ns/original", {"old": PIN})
        result = self.sync((SOURCE, ref(DST, PIN)))
        self.assertEqual(result["mount"], 1)
        self.assertEqual(self.transfer.call_args.args[1], "ns/original")
        self.assertFalse(self.api.rules)
        self.fetch.assert_not_called()
        self.api.repos[DST].tags["sha-" + PIN[7:31]] = OTHER
        with self.assertRaisesRegex(SetupError, "冲突"):
            self.sync((SOURCE, ref(DST, PIN)))

    def test_source_pin_must_match_before_writes(self):
        self.fetch.side_effect = None
        self.fetch.return_value = OTHER
        with self.assertRaisesRegex(SetupError, "摘要"):
            self.sync(("public.ecr.aws/example/one:tag", ref(DST, PIN)))
        self.assertFalse(self.api.repos)
        self.assertEqual(self.fetch.call_args.kwargs, {"source": True})

    def test_full_recipe_reuses_digests_with_no_writes(self):
        r = Recipe("general_eval_v2", repo="abralite")
        pairs = list(checks.tool_images(r))
        for _, ref_value in pairs:
            repo, pin = registry.split(ref_value)
            if repo not in self.api.repos:
                self.api.add(repo, {})
            self.api.repos[repo].tags["existing-" + pin[7:]] = pin
        summary = queue.synchronize(pairs, checks.images(r), checks.build(r))
        self.assertEqual((summary["reuse"], summary["digests"]), (109, 109))
        self.assertFalse(
            any(action.startswith(("update", "create")) for action in self.api.calls)
        )
        self.assertEqual(self.transfer.call_count, 109)
        self.fetch.assert_not_called()

    def test_external_source_auth_is_destination_only(self):
        calls = []

        def external(src, *dst, **kwargs):
            calls.append((src, kwargs))
            if not dst:
                self.assertNotIn("auth", kwargs)
                return PIN
            self.assertEqual(kwargs, {"auth": ("user", "temporary"), "copy": True})
            repo, tag = dst[0].split("/", 1)[1].rsplit(":", 1)
            self.api.repos[repo].tags[tag] = PIN

        self.fetch.side_effect = external
        with patch.object(registry, "token", return_value=("user", "temporary")):
            status = self.sync(("public.ecr.aws/example/one:tag", ref(DST, PIN)))
        self.assertEqual(status["external"], 1)
        self.assertEqual(calls[1][1], {"build": {"platform": "linux/amd64"}})
        self.assertEqual(calls[2][0], "public.ecr.aws/example/one@" + PIN)

    def test_subscribe_pin_and_ambiguous_destination(self):
        with self.assertRaisesRegex(SetupError, "前缀"):
            self.sync((SOURCE, ref(DST, PIN)), (SOURCE, ref(DST, PIN[:31] + "a" * 40)))
        self.assertEqual(
            self.sync((SOURCE + "@" + PIN, ref(DST, PIN)))["subscribed"], 1
        )
        self.fetch.assert_not_called()

    def test_pagination_drift_never_mixes_snapshots(self):
        api = registry.ACR(None, None, "test")

        def page(number, *tags):
            return Row(
                page_no=number,
                total_count=2,
                images=[Row(tag=t, status="NORMAL", digest=PIN) for t in tags],
            )

        api.call = Mock(
            side_effect=[page(1, "a"), page(2, "a"), page(1, "b"), page(2, "c")]
        )
        with patch.object(registry.time, "sleep"):
            self.assertEqual(api.tags("repo"), {"b": PIN, "c": PIN})


class DataPlane(unittest.TestCase):
    def setUp(self):
        self.client = object.__new__(mount.Registry)
        self.cfg = b'{"os":"linux","architecture":"amd64","config":{"Labels":{"org.opencontainers.image.revision":"rev"}}}'
        self.layer = b"never-transfer-layer"

        def item(raw):
            return dict(digest=mount.digest(raw), size=len(raw))

        self.manifest = json.dumps(
            dict(schemaVersion=2, config=item(self.cfg), layers=[item(self.layer)] * 2)
        ).encode()
        self.pin = mount.digest(self.manifest)
        self.calls = []
        self.present = False
        self.mode = "ok"
        self.client.send = self.send
        self.expected_type = mount.MEDIA[0]

    def test_oci_config_with_implicit_manifest_type(self):
        manifest = json.loads(self.manifest)
        manifest["config"]["mediaType"] = "application/vnd.oci.image.config.v1+json"
        self.manifest = json.dumps(manifest).encode()
        self.pin = mount.digest(self.manifest)
        self.expected_type = mount.MEDIA[1]
        self.assertEqual(self.copy()["digest"], self.pin)

    def send(self, path, method="GET", body=None, **kwargs):
        import io
        from urllib.error import HTTPError

        self.calls.append((method, path, body))

        def response(status, data=b"", digest=None):
            r = io.BytesIO(data)
            r.code = status
            r.headers = {
                "Content-Length": str(len(data)),
                "Docker-Content-Digest": digest or mount.digest(data),
            }
            return r

        if "/manifests/" in path:
            if method == "PUT":
                self.assertEqual(body, self.manifest)
                self.assertEqual(kwargs["Content-Type"], self.expected_type)
                return response(201, digest=self.pin)
            if self.mode == "corrupt" and path.startswith(DST):
                return response(200, b"bad", self.pin)
            return response(200, self.manifest)
        if method == "POST":
            self.assertEqual(body, b"")
            self.assertIn("from=ns%2Fsource", path)
            self.present = True
            return response(
                202 if self.mode == "upload" else 201, digest=mount.digest(self.layer)
            )
        if path.endswith(mount.digest(self.cfg)):
            return response(200, self.cfg)
        self.assertEqual(method, "HEAD")
        if not self.present:
            raise HTTPError(path, 404, "absent", {}, None)
        return response(200, self.layer)

    def copy(self):
        return self.client.copy(
            "ns/source", DST, self.pin, "sha-" + self.pin[7:31], "rev"
        )

    def test_mounts_each_missing_layer_once_and_reads_back_raw_bytes(self):
        r = self.copy()
        self.assertEqual(
            (r["existing"], r["mounted"], r["layer_transfer_bytes"]), (1, 1, 0)
        )
        self.assertEqual(sum(m == "POST" for m, _, _ in self.calls), 1)
        self.assertEqual(sum(m == "PUT" for m, _, _ in self.calls), 1)
        self.assertEqual(
            sum(m == "GET" and "/manifests/" in path for m, path, _ in self.calls), 3
        )
        self.assertFalse(any(data == self.layer for _, _, data in self.calls))

    def test_refuses_upload_session_or_bad_manifest(self):
        self.mode = "upload"
        with self.assertRaises(ValueError):
            self.copy()
        self.assertNotIn("PUT", [m for m, _, _ in self.calls])
        self.mode = "corrupt"
        with self.assertRaises(ValueError):
            self.copy()

    def test_never_send_credentials_to_untrusted_realm(self):
        from urllib.error import HTTPError

        error = HTTPError(
            "",
            401,
            "auth",
            {
                "WWW-Authenticate": 'Bearer realm="https://untrusted.invalid",service="test"'
            },
            None,
        )
        with patch.object(mount.Registry, "open", side_effect=error) as request:
            with self.assertRaises(ValueError):
                mount.Registry(HOST, ("test", "temporary"), "ns/source", DST)
        request.assert_called_once()
        self.assertNotIn("temporary", str(request.call_args))

    def test_failed_write_is_not_retried_or_exposed(self):
        client = Mock()
        client.create_artifact_subscription_task.side_effect = TimeoutError(
            "private-credential"
        )
        api = registry.ACR(client, Mock(), "test")
        with self.assertRaises(SetupError) as caught:
            api.call("create_artifact_subscription_task", rule_id="a")
        client.create_artifact_subscription_task.assert_called_once()
        self.assertNotIn("private-credential", str(caught.exception))
