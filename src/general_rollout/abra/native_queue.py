"""Plan pinned images by digest, then publish through independent ACR workers."""

import json
import re
import threading
import uuid
from collections import Counter, deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from general_rollout import config
from general_rollout.engine.files import encoded, freeze, sha
from general_rollout.engine.ledger import locked
from general_rollout.paths import LOCAL, SetupError, secure

from . import agenticfs, registry, registry_copy, subscription

# Independent of evaluation concurrency. One task per owned subscription rule.
WORKERS = 4


def group(pairs, refs):
    jobs = {}
    tags = {}
    for source, target in pairs:
        if target not in refs:
            raise SetupError("目标必须是当前配方中锁定的完整镜像地址")
        repo, pin = registry.split(target)
        if tags.setdefault((repo, pin[:31]), pin) != pin:
            raise SetupError("目标标签前缀冲突，无法安全发布")
        if source:
            if source.startswith("docker.io/") and source.endswith("@" + pin):
                source = source.split("@")[0]
            if (
                not re.fullmatch(
                    r"[a-zA-Z0-9.-]+(?::\d+)?/[a-z0-9_./-]+(?::[a-zA-Z0-9_.-]+|@"
                    + registry.DIGEST
                    + ")",
                    source,
                )
                or ".." in source
            ):
                raise SetupError("来源须包含仓库、路径和精确标签或摘要")
            if "@" in source and not source.endswith("@" + pin):
                raise SetupError("来源摘要与目标版本锁不一致")
            if source.startswith(registry.REGISTRY + "/"):
                registry.split(source)
        job = jobs.setdefault(pin, dict(targets=[], sources=[]))
        if repo not in job["targets"]:
            job["targets"].append(repo)
        if source and source not in job["sources"]:
            job["sources"].append(source)
    if not jobs:
        raise SetupError("所选范围没有可同步的镜像")
    return jobs


def transfer(api, src, dst, pin, tag, commit):
    # Use the same program on the VPC host or directly on an attached machine.
    args = dict(
        registry=registry.REGISTRY,
        auth=registry.token(api),
        src=src,
        dst=dst,
        digest=pin,
        tag=tag,
        commit=commit,
    )
    if config.load().get("agenticfs", {}).get("host"):
        program = Path(registry_copy.__file__).read_text()
        result = json.loads(agenticfs.python(program, encoded(args), timeout=900))
    else:
        result = registry_copy.execute(args)
    if result.get("digest") != pin or result.get("layer_transfer_bytes") != 0:
        raise SetupError("原始清单、配置或镜像层核验失败")
    return result


def snapshot(api, jobs):
    repos = {r for j in jobs.values() for r in j["targets"]}
    repos.update(
        registry.split(s)[0]
        for j in jobs.values()
        for s in j["sources"]
        if s.startswith(registry.REGISTRY + "/")
    )
    records = {}

    def add(repo):
        info = api.repository(repo)
        return (
            dict(
                id=info.repo_id,
                tags=api.tags(info.repo_id),
                immutable=info.tag_immutability,
            )
            if info
            else dict(id=None, tags={})
        )

    for repo in sorted(repos):
        records[repo] = add(repo)
    missing = set(jobs) - {d for r in records.values() for d in r["tags"].values()}
    # Only search private, immutable libraries in the selected ACR namespaces.
    if missing:
        for ns in sorted({r.split("/")[0] for r in repos}):
            rows = api.pages(
                "list_repository", "repositories", "repo_id", repo_namespace_name=ns
            )
            for row in rows.values():
                repo = ns + "/" + row.repo_name
                if (
                    repo in records
                    or row.repo_namespace_name != ns
                    or row.repo_type != "PRIVATE"
                    or not row.tag_immutability
                ):
                    continue
                other = add(repo)
                pins = missing.intersection(other["tags"].values())
                if pins and other["id"] == row.repo_id and other["immutable"]:
                    records[repo] = other
                    missing -= pins
                if not missing:
                    return records
    return records


def choose(jobs, records):
    for pin, job in jobs.items():
        tag = "sha-" + pin[7:31]
        for repo in job["targets"]:
            record = records[repo]
            tags = record["tags"]
            if tag in tags and tags[tag] != pin:
                raise SetupError("镜像标签与完整摘要冲突，拒绝覆盖")
            if record["id"] and pin not in tags.values() and not record["immutable"]:
                raise SetupError("镜像发布要求正式仓库标签不可变")
        src = next(
            (repo for repo, row in records.items() if pin in row["tags"].values()), None
        )
        if src:
            job.update(origin=src, method="mount")
            continue
        public = [
            s for s in job["sources"] if not s.startswith(registry.REGISTRY + "/")
        ]
        if not public:
            raise SetupError(f"镜像 {pin[:19]} 缺少可复用摘要或已登记来源")
        source = next((s for s in public if s.startswith("docker.io/")), public[0])
        method = "subscribe" if source.startswith("docker.io/") else "external"
        if method == "subscribe":
            subscription.spec(source, job["targets"][0], False)
        job.update(method=method, origin=source)


def publish(api, folder, records, pin, job, build, src):
    results = []
    tag = "sha-" + pin[7:31]
    for repo in job["targets"]:
        before = records[repo]
        info = api.repository(repo)
        if not info or info.repo_id != before["id"]:
            raise SetupError("发布前目标仓库身份变化")
        ref = registry.REGISTRY + "/" + repo + "@" + pin
        commit = build["commit"] if build["image"] == ref else None
        rec = folder / repo / pin[7:]
        reuse = pin in before["tags"].values()
        method = "reuse" if reuse else ("mount" if src else "external")
        freeze(
            rec / "intent.json",
            dict(method=method, repo=repo, id=info.repo_id, tag=tag, digest=pin),
        )
        if not reuse:
            if not info.tag_immutability:
                raise SetupError("目标标签策略已变化")
            if src is None:
                registry.skopeo(
                    job["pinned_source"],
                    registry.REGISTRY + "/" + repo + ":" + tag,
                    auth=registry.token(api),
                    copy=True,
                )
            elif (
                src != job["landing"]
                and api.repository(src).repo_id != records[src]["id"]
            ):
                raise SetupError("复用仓库身份变化")
        proof = transfer(api, repo if reuse or not src else src, repo, pin, tag, commit)
        if not reuse:
            live = api.call("get_repo_tag", repo_id=info.repo_id, tag=tag)
            if (
                live.tag != tag
                or live.status != "NORMAL"
                or registry.digest(live.digest) != pin
            ):
                raise SetupError("目标标签与管理面回读不符")
        freeze(rec / "verified.json", proof)
        results.append(method)
        src = repo
    return results


def synchronize(pairs, refs, build):
    jobs = group(pairs, refs)
    api = registry.connect()
    root = secure(LOCAL / "images" / api.instance)
    with locked(root):
        folder = root / "operations" / uuid.uuid4().hex
        records = snapshot(api, jobs)
        choose(jobs, records)
        freeze(
            folder / "before.json",
            dict(records=records, plan_sha256=sha(encoded(jobs))),
        )
        counts = Counter()
        queues = deque()
        slots = []
        pending = {}
        for path in sorted(root.glob("slot-*")):
            slot = subscription.Slot(api, path)
            slots.append(slot)
            if slot.pending:
                pin = slot.pending["pin"]
                if (
                    pin in pending
                    or pin not in jobs
                    or slot.pending["source"] not in jobs[pin]["sources"]
                    or slot.pending["targets"] != sorted(jobs[pin]["targets"])
                ):
                    raise SetupError("存在未核销订阅，请先恢复原同步范围")
                pending[pin] = slot
                jobs[pin].update(method="subscribe", origin=slot.pending["source"])
        need = sum(j["method"] == "subscribe" for j in jobs.values())
        if need:
            existing = subscription.rules(api)
            capacity = len(slots) + max(0, subscription.BASIC_RULES - len(existing))
            for i in range(len(slots), min(capacity, WORKERS, need)):
                slots.append(subscription.Slot(api, root / f"slot-{i + 1}"))
            if not slots:
                raise SetupError("没有可用订阅规则额度，已有规则保持不变")
        for pin, j in jobs.items():
            if j["method"] == "external":
                source = j["origin"]
                if registry.skopeo(source, source=True) != pin:
                    raise SetupError("外部源 linux/amd64 清单摘要与版本锁不一致")
                origin = (
                    source.split("@")[0] if "@" in source else source.rsplit(":", 1)[0]
                )
                j["pinned_source"] = origin + "@" + pin
                expected = dict(platform="linux/amd64")
                if build["image"] in [
                    registry.REGISTRY + "/" + r + "@" + pin for r in j["targets"]
                ]:
                    expected["commit"] = build["commit"]
                registry.skopeo(j["pinned_source"], build=expected)
        for repo in sorted({r for j in jobs.values() for r in j["targets"]}):
            if records[repo]["id"] is None:
                records[repo]["id"] = api.ensure(
                    repo, root / "repositories" / repo, immutable=True
                )
        lock = threading.Lock()
        direct = deque()
        for pin, j in jobs.items():
            if pin not in pending:
                (queues if j["method"] == "subscribe" else direct).append(pin)

        def do(pin, slot=None):
            j = jobs[pin]
            src = j["origin"] if j["method"] == "mount" else None
            j["landing"] = None
            if slot:
                with lock:
                    slot.start(j["origin"], pin, j["targets"])
                src = j["landing"] = slot.collect()
            methods = publish(api, folder, records, pin, j, build, src)
            if slot:
                slot.finish()
                methods.append("subscribed")
            with lock:
                counts.update(methods)

        def worker(slot):
            if slot and slot.pending:
                do(slot.pending["pin"], slot)
            while True:
                with lock:
                    if direct:
                        pin, active = direct.popleft(), None
                    elif slot and queues:
                        pin, active = queues.popleft(), slot
                    else:
                        return
                do(pin, active)

        with ThreadPoolExecutor(WORKERS) as pool:
            workers = slots + [None] * max(0, WORKERS - len(slots))
            futures = [pool.submit(worker, slot) for slot in workers]
            for future in futures:
                future.result()
        if queues or direct:
            raise SetupError("镜像队列尚未清空")
        for repo in {r for j in jobs.values() for r in j["targets"]}:
            info = api.repository(repo)
            if not info or info.repo_id != records[repo]["id"]:
                raise SetupError("目标仓库身份已变化")
            tags = api.tags(info.repo_id)
            if any(tags.get(k) != d for k, d in records[repo]["tags"].items() if d):
                raise SetupError("同步期间存量标签发生变化")
            for pin, j in jobs.items():
                if repo in j["targets"] and pin not in tags.values():
                    raise SetupError("回读未覆盖全部目标摘要")
        summary = dict(
            digests=len(jobs),
            targets=sum(len(j["targets"]) for j in jobs.values()),
            **counts,
        )
        freeze(folder / "complete.json", summary)
        return summary
