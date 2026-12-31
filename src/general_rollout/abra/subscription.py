"""Accelerated ACR subscriptions. Each reusable rule owns one private landing repo."""

import re
import time
import uuid

from general_rollout.engine.files import encoded, freeze, read, sha, write
from general_rollout.paths import SetupError

# Verified quota for Enterprise Basic, including unrelated existing rules.
BASIC_RULES = 5


def spec(source, landing, override):
    m = re.fullmatch(
        r"docker\.io/([a-z0-9_.-]+)/([a-z0-9_.-]+):([\w.-]+)", source, re.ASCII
    )
    if not m:
        raise SetupError("加速订阅要求精确的 Docker Hub 命名空间、仓库和标签")
    namespace, name, tag = m.groups()
    dst, repo = landing.split("/")
    return dict(
        source_provider="DOCKER_HUB",
        source_namespace_name=namespace,
        source_repo_name=name,
        namespace_name=dst,
        repo_name=repo,
        tag_regexp="^" + re.escape(tag) + "$",
        tag_count=1,
        platform=["linux/amd64"],
        accelerate=True,
        override=override,
    )


def rules(api):
    return api.pages("list_artifact_subscription_rule", "rules", "rule_id")


def fingerprint(row, fields):
    return sha(encoded({k: getattr(row, k) for k in fields}))


class Slot:
    """The queue serializes allocation. Never adopt or edit a foreign rule."""

    def __init__(self, api, folder):
        self.api = api
        self.folder = folder
        self.file = folder / "slot.json"
        self.state = read(self.file) if self.file.exists() else {}
        self.pending = self.state.get("pending")

    def save(self, **changes):
        self.state.update(changes)
        write(self.file, encoded(self.state), replace=True)
        self.pending = self.state.get("pending")

    def start(self, source, pin, targets):
        namespace = sorted(targets)[0].split("/")[0]
        api = self.api
        existing = rules(api)
        rid = self.state.get("rule")
        repo = self.state.get("repo")
        if repo is None:
            uid = uuid.uuid4().hex
            repo = namespace + "/rollout-subscription-" + uid[:16]
            if api.repository(repo):
                raise SetupError("中转仓已存在，拒绝接管")
            freeze(
                self.folder / "before.json",
                dict(uuid=uid, repo=repo, absent=True, rules=sorted(existing)),
            )
            self.save(repo=repo)
        before = read(self.folder / "before.json")
        if before["repo"] != repo or not repo.startswith(namespace + "/"):
            raise SetupError("中转仓归属不一致")
        ns, name = repo.split("/")
        if any(
            k != rid and (v.namespace_name, v.repo_name) == (ns, name)
            for k, v in existing.items()
        ):
            raise SetupError("中转仓存在其他订阅规则")
        folder = self.folder / "repository"
        if self.pending:
            if (pin, source) != (self.pending["pin"], self.pending["source"]):
                raise SetupError("订阅尚未核销，请恢复原镜像同步")
            job = self.folder / "jobs" / self.pending["uuid"]
            if not (job / "task.json").is_file():
                raise SetupError("订阅提交状态未知，请先核对回执，禁止重复提交")
            self.verify_rule(existing)
            if api.ensure(repo, folder, immutable=False) != self.pending["repo_id"]:
                raise SetupError("中转仓身份变化")
            return
        if rid:
            self.verify_rule(existing)
        elif (
            len(existing) >= BASIC_RULES
            or api.call("get_instance").instance_specification != "Enterprise_Basic"
        ):
            raise SetupError("无法确认可用的 ACR 基础版订阅规则额度")
        tasks = api.pages("list_artifact_subscription_task", "tasks", "task_id")
        if any(
            t.task_status != "COMPLETED"
            and (t.namespace_name, t.repo_name) == (ns, name)
            for t in tasks.values()
        ):
            raise SetupError("中转仓仍有在途订阅")
        repo_id = api.ensure(repo, folder, immutable=False)
        tags = api.tags(repo_id)
        if tags != self.state.get("verified_tags", {}):
            raise SetupError("中转仓标签与已核验回执不一致")
        tag = source.rsplit(":", 1)[1]
        desired = spec(source, repo, tag in tags)
        job_id = uuid.uuid4().hex
        job = self.folder / "jobs" / job_id
        pending = dict(
            uuid=job_id,
            pin=pin,
            source=source,
            repo_id=repo_id,
            tag=tag,
            targets=sorted(targets),
        )
        freeze(
            job / "intent.json",
            dict(
                pending,
                repo=repo,
                previous_rule=rid,
                config=desired,
                previous_tags=tags,
            ),
        )
        self.save(pending=pending)
        if not rid:
            rid = api.call("create_artifact_subscription_rule", **desired).rule_id
            if not rid or rid in existing or rid in before["rules"]:
                raise SetupError("无法确认新增订阅规则的归属")
        elif desired != self.state["config"]:
            # Update uses strings for these two flags, unlike create and get.
            opts = dict(
                desired, accelerate="true", override=str(desired["override"]).lower()
            )
            api.call("update_artifact_subscription_rule", rule_id=rid, **opts)
        self.save(rule=rid, config=desired)
        self.verify_rule(rules(api))
        freeze(job / "receipt.json", dict(pending, rule=rid))
        task = api.call("create_artifact_subscription_task", rule_id=rid)
        if not task.task_id:
            raise SetupError("订阅任务 ID 未确认")
        freeze(job / "task.json", dict(id=task.task_id, uuid=job_id))

    def verify_rule(self, existing):
        rid = self.state["rule"]
        before = read(self.folder / "before.json")
        cfg = self.state["config"]
        if (
            rid not in existing
            or rid in before["rules"]
            or self.state["repo"] != cfg["namespace_name"] + "/" + cfg["repo_name"]
        ):
            raise SetupError("订阅规则归属不符")
        info = self.api.call("get_artifact_subscription_rule", rule_id=rid)
        if info.rule_id != rid or any(
            fingerprint(row, cfg) != sha(encoded(cfg)) or getattr(row, "tag_list", None)
            for row in (info, existing[rid])
        ):
            raise SetupError("订阅规则已变更，请核对归属、来源和目标")

    def collect(self):
        job = self.folder / "jobs" / self.pending["uuid"]
        receipt = read(job / "receipt.json")
        task = read(job / "task.json")
        if (
            receipt != dict(self.pending, rule=self.state["rule"])
            or task["uuid"] != receipt["uuid"]
            or read(job / "intent.json")["config"] != self.state["config"]
        ):
            raise SetupError("订阅回执不一致")
        tid = task["id"]
        repo = self.state["repo"]
        while True:
            info = self.api.call("get_artifact_subscription_task", task_id=tid)
            if (
                info.task_id != tid
                or repo != info.namespace_name + "/" + info.repo_name
                or any(
                    getattr(info, k, None) not in (None, self.state["config"][k])
                    for k in (
                        "source_namespace_name",
                        "source_provider",
                        "source_repo_name",
                    )
                )
            ):
                raise SetupError("订阅任务归属不符")
            if (
                info.task_status == "COMPLETED"
                and info.task_result
                and info.end_time is not None
                and info.start_time is not None
            ):
                break
            if info.task_status in ("FAILED", "CANCELED", "CANCELLED"):
                raise SetupError("订阅任务未正常完成")
            time.sleep(10)
        rows = self.api.pages(
            "get_artifact_subscription_task_result", "task_results", "tag", task_id=tid
        )
        tag = receipt["tag"]
        row = rows.get(tag)
        ok = (
            info.task_result == "SUCCESS"
            and len(rows) == 1
            and row is not None
            and row.status == "COMPLETED"
            and row.result == "SUCCESS"
            and getattr(row, "task_id", None) in (None, tid)
            and all(
                getattr(row, key, None) in (None, getattr(info, key))
                for key in ("namespace_name", "repo_name")
            )
        )
        freeze(
            job / "outcome.json",
            dict(
                task=tid,
                result=info.task_result,
                details_verified=ok,
                start=info.start_time,
                end=info.end_time,
            ),
        )
        if (
            self.api.ensure(repo, self.folder / "repository", immutable=False)
            != receipt["repo_id"]
        ):
            raise SetupError("中转仓身份变化")
        tags = self.api.tags(receipt["repo_id"])
        if not ok:
            if tags == self.state.get("verified_tags", {}):
                freeze(job / "failed.json", dict(task=tid))
                self.save(pending=None)
            raise SetupError("订阅任务或标签明细失败，未发布目标镜像")
        expected = self.state.get("verified_tags", {}) | {tag: receipt["pin"]}
        if tags != expected:
            raise SetupError("订阅结果与锁定清单或中转仓存量不一致")
        return repo

    def finish(self):
        job = self.folder / "jobs" / self.pending["uuid"]
        freeze(job / "verified.json", self.pending)
        tags = self.state.get("verified_tags", {}) | {
            self.pending["tag"]: self.pending["pin"]
        }
        self.save(verified_tags=tags, pending=None)
