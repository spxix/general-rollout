"""Optional ACR maintenance. Normal evaluation only uses immutable references."""

import base64
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import uuid
from pathlib import Path

from general_rollout import config
from general_rollout.engine.files import encoded, freeze, read, sha
from general_rollout.paths import SetupError

REGISTRY = "acr-spx-cnsh-registry-vpc.cn-shanghai.cr.aliyuncs.com"
REPO = r"[a-z0-9][a-z0-9_.-]*/[a-z0-9][a-z0-9_.-]*"
DIGEST = r"sha256:[a-f0-9]{64}"


def split(ref):
    match = re.fullmatch(re.escape(REGISTRY) + f"/({REPO})@({DIGEST})", ref)
    if not match:
        raise SetupError("镜像必须使用配方目标仓库和 sha256 摘要")
    return match.groups()


def connect():
    options = config.load().get("registry", {})
    instance = config.required(options, "instance")
    if not re.fullmatch("cri-[a-z0-9]+", instance):
        raise SetupError("请检查 registry.instance")
    try:
        from alibabacloud_cr20181201 import models
        from alibabacloud_cr20181201.client import Client
        from alibabacloud_tea_openapi.models import Config
    except ImportError:
        raise SetupError(
            "请执行 uv sync --locked --extra registry 安装镜像管理依赖"
        ) from None
    for name in ("no_proxy", "NO_PROXY"):
        os.environ[name] = os.environ.get(name, "") + ",cr.cn-shanghai.aliyuncs.com"
    client = Client(
        Config(
            access_key_id=config.required(options, "access_key_id"),
            access_key_secret=config.required(options, "access_key_secret"),
            region_id="cn-shanghai",
            endpoint="cr.cn-shanghai.aliyuncs.com",
            connect_timeout=10000,
            read_timeout=30000,
        )
    )
    return ACR(client, models, instance)


def digest(value):
    pin = "sha256:" + (value or "").removeprefix("sha256:")
    if not re.fullmatch(DIGEST, pin):
        raise SetupError("ACR 返回了无效摘要")
    return pin


class ACR:
    """Management plane. Only idempotent reads may be retried automatically."""

    def __init__(self, client, models, instance):
        self.client, self.models, self.instance = client, models, instance

    def call(self, action, **kwargs):
        name = "".join(w.title() for w in action.split("_")) + "Request"
        req = getattr(self.models, name)(instance_id=self.instance, **kwargs)
        for attempt in range(3):
            try:
                res = getattr(self.client, action)(req).body
                break
            except Exception as exc:
                kind = type(exc).__name__
                if (
                    attempt < 2
                    and action.startswith(("list_", "get_"))
                    and kind
                    in ("UnretryableException", "ThrottlingException", "TimeoutError")
                ):
                    time.sleep((8 if kind == "ThrottlingException" else 1) * 2**attempt)
                    continue
                raise SetupError(f"ACR {action} 未确认（{kind}）") from None
        if action == "get_repository" and res.code == "REPO_NOT_EXIST":
            return None
        if res.code != "success" or getattr(res, "is_success", True) is False:
            raise SetupError(f"ACR {action} 未成功")
        return res

    def pages(self, action, field, identity, **kwargs):
        # A moving tag list can shift page boundaries. Discard partial snapshots.
        for attempt in range(3):
            if attempt:
                time.sleep(attempt)
            result = {}
            total = None
            page = 1
            while True:
                part = self.call(action, page_no=page, page_size=100, **kwargs)
                if total is None:
                    total = int(part.total_count)
                rows = getattr(part, field) or []
                found = {getattr(r, identity): r for r in rows}
                if (
                    int(part.page_no) != page
                    or int(part.total_count) != total
                    or len(found) != len(rows)
                    or result.keys() & found.keys()
                    or not all(found)
                ):
                    break
                result.update(found)
                if len(result) == total:
                    return result
                if not rows or len(result) > total:
                    break
                page += 1
        raise SetupError(f"ACR {action} 分页重复或不完整")

    def repository(self, repo):
        if not re.fullmatch(REPO, repo):
            raise SetupError("ACR 仓库名称不合法")
        ns, name = repo.split("/")
        info = self.call("get_repository", repo_namespace_name=ns, repo_name=name)
        if info and (
            info.repo_type != "PRIVATE"
            or not info.repo_id
            or info.repo_name != name
            or info.repo_namespace_name != ns
        ):
            raise SetupError("ACR 私有仓库身份不符")
        return info

    def tags(self, rid):
        rows = self.pages("list_repo_tag", "images", "tag", repo_id=rid)
        return {
            k: digest(v.digest) if v.status == "NORMAL" else None
            for k, v in rows.items()
        }

    def ensure(self, repo, folder, *, immutable):
        """Create only an absent private repository and pin its identity."""
        ns, name = repo.split("/")
        intent = folder / "creating.json"
        proof = folder / "repository.json"
        existing = self.repository(repo)
        if not proof.exists():
            if intent.exists():
                raise SetupError("建仓回执不完整，请先核对仓库归属")
            if existing:
                if not immutable:
                    raise SetupError("不能接管已有中转仓")
                rid = existing.repo_id
            else:
                uid = str(uuid.uuid4())
                freeze(
                    intent, dict(repo=repo, uuid=uid, immutable=immutable, absent=True)
                )
                result = self.call(
                    "create_repository",
                    repo_namespace_name=ns,
                    repo_name=name,
                    repo_type="PRIVATE",
                    summary="General evaluation images " + uid,
                    tag_immutability=immutable,
                )
                rid = result.repo_id
            freeze(proof, dict(repo=repo, id=rid, immutable=immutable))
        record = read(proof)
        current = self.repository(repo)
        if (
            not current
            or current.tag_immutability is not immutable
            or record != dict(repo=repo, id=current.repo_id, immutable=immutable)
        ):
            raise SetupError("ACR 仓库身份或标签不可变策略已变化")
        return current.repo_id


def verify(refs, build):
    from . import agenticfs

    for ref in refs:
        split(ref)
    if build["image"] not in refs:
        raise SetupError("缺少 Harness 镜像")
    code = Path(__file__).with_name("registry_worker.py").read_text()
    payload = encoded(
        dict(
            registry=REGISTRY,
            refs=refs,
            auth=token(connect()),
            build={k: build[k] for k in ("image", "commit", "platform")},
        )
    )
    results = json.loads(agenticfs.python(code, payload, timeout=900))
    if not refs or not isinstance(results, list) or len(results) != len(refs):
        raise SetupError("镜像核验结果不完整")
    if "missing" in results:
        raise SetupError("分析机未找到 crane，可在能访问目标仓库的本机用 --inspect")
    for i, status in enumerate(results, 1):
        if status == "revision":
            raise SetupError("无法核实 Harness 镜像的源码版本或平台")
        if status != "ok":
            raise SetupError(f"第 {i} 个镜像清单读取或摘要核对失败")


def skopeo(*args, auth=None, copy=False, source=False, build=None):
    if not shutil.which("skopeo"):
        raise SetupError("同步或读取原始清单需要先安装 skopeo")
    with tempfile.TemporaryFile(dir="/dev/shm") as f:
        if auth:
            user, token = auth
            key = base64.b64encode(f"{user}:{token}".encode()).decode()
            f.write(encoded({"auths": {REGISTRY: {"auth": key}}}))
            f.seek(0)
        flags = (
            ["copy", "--all", "--preserve-digests"] if copy else ["inspect", "--raw"]
        )
        if build:
            flags.append("--config")
        if auth:
            flags.extend(
                [
                    "--dest-authfile" if copy else "--authfile",
                    f"/proc/self/fd/{f.fileno()}",
                ]
            )
        proc = subprocess.run(
            ["skopeo", *flags, *("docker://" + ref for ref in args)],
            capture_output=True,
            pass_fds=(f.fileno(),),
            timeout=3600 if copy else 90,
        )
    if proc.returncode:
        raise SetupError("skopeo 操作失败，请检查版本、网络和仓库权限")
    if build:
        from .registry_worker import matches

        if not matches(proc.stdout, build):
            raise SetupError("镜像的源码版本或平台不符")
        return
    if source:
        variants = json.loads(proc.stdout).get("manifests")
        if variants is not None:
            candidates = [
                m["digest"]
                for m in variants
                if m.get("platform", {}).get("os") == "linux"
                and m["platform"].get("architecture") == "amd64"
            ]
            if len(candidates) != 1:
                raise SetupError("来源镜像缺少唯一的 linux/amd64 清单")
            return candidates[0]
    return "sha256:" + sha(proc.stdout)


def token(api):
    result = api.call("get_authorization_token")
    if not result.temp_username or not result.authorization_token:
        raise SetupError("ACR 临时授权不可用")
    return result.temp_username, result.authorization_token


def inspect(refs, build):
    for ref in refs:
        split(ref)
    if build["image"] not in refs:
        raise SetupError("缺少 Harness 镜像")
    auth = token(connect())
    for ref in refs:
        if skopeo(ref, auth=auth) != split(ref)[1]:
            raise SetupError("原始镜像清单摘要不符")
    skopeo(build["image"], auth=auth, build=build)
