"""Optional ACR maintenance. Normal evaluation only uses immutable references."""

import base64
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from general_rollout import config
from general_rollout.engine.files import encoded, sha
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
    return client, models, instance


def tags(api, repo):
    client, models, instance = api
    namespace, name = repo.split("/")
    info = client.get_repository(
        models.GetRepositoryRequest(
            instance_id=instance, repo_namespace_name=namespace, repo_name=name
        )
    ).body
    if info.code != "success" or not info.repo_id:
        raise SetupError("目标仓库不可用，请检查名称和读取权限")
    page = 1
    result = {}
    while True:
        current = client.list_repo_tag(
            models.ListRepoTagRequest(
                instance_id=instance, repo_id=info.repo_id, page_no=page, page_size=100
            )
        ).body
        if current.code != "success" or current.page_no != page:
            raise SetupError("无法读取镜像分页")
        for item in current.images or []:
            if item.tag in result:
                raise SetupError("镜像标签在翻页时发生变化，请重试")
            result[item.tag] = (
                "sha256:" + item.digest if item.status == "NORMAL" else None
            )
        if len(result) == current.total_count:
            return result
        if not current.images or len(result) > current.total_count:
            raise SetupError("镜像清单不完整")
        page += 1


def verify(refs, build):
    from . import analysis_host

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
    results = json.loads(analysis_host.python(code, payload, timeout=900))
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
            raise SetupError("Harness 镜像的源码版本或平台不符")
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
    client, models, instance = api
    result = client.get_authorization_token(
        models.GetAuthorizationTokenRequest(instance_id=instance)
    ).body
    if (
        result.code != "success"
        or not result.temp_username
        or not result.authorization_token
    ):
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


def sync(source, target):
    repo, digest = split(target)
    if not re.fullmatch(
        r"[a-zA-Z0-9.-]+(?::\d+)?/[a-z0-9_./-]+(?::[a-zA-Z0-9_.-]+|@" + DIGEST + ")",
        source,
    ):
        raise SetupError("请指定来源镜像的仓库、路径和标签或摘要")
    if skopeo(source, source=True) != digest:
        raise SetupError("来源清单与目标版本锁不一致")
    api = connect()
    available = tags(api, repo)
    tag = digest.replace(":", "-")
    if tag in available and available[tag] != digest:
        raise SetupError("目标标签已被占用")
    auth = token(api)
    copied = digest not in available.values()
    if copied:
        origin = source.split("@")[0] if "@" in source else source.rsplit(":", 1)[0]
        skopeo(
            origin + "@" + digest,
            REGISTRY + "/" + repo + ":" + tag,
            auth=auth,
            copy=True,
        )
    if skopeo(target, auth=auth) != digest:
        raise SetupError("目标原始清单摘要不符")
    return copied
