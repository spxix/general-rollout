"""Read pinned ACR manifests through the authenticated analysis host."""

import csv
import json
import os
import re
import shlex
from pathlib import Path

from general_rollout.paths import PRIVATE, SetupError

from . import analysis_host
from .service import private_text

REGISTRY = "acr-spx-cnsh-registry-vpc.cn-shanghai.cr.aliyuncs.com"


def settings():
    p = PRIVATE / "environment.json"
    config = json.loads(private_text(p)) if p.exists() else {}
    options = config.get("registry", {"mode": "local"})
    if options == {"mode": "local"}:
        return None
    instance = options.get("instance", "")
    if options.get("mode") != "analysis" or not re.fullmatch(
        r"cri-[a-z0-9]+", instance
    ):
        raise SetupError("镜像配置无效，请检查 registry.mode 和 instance")
    return instance


def credential():
    rows = list(csv.reader(private_text(PRIVATE / "Aliyun-AccessKey.csv").splitlines()))
    if len(rows) != 2 or len(rows[1]) != 2 or not all(rows[1]):
        raise SetupError("ACR 凭据格式无效")
    return rows[1]


def token(instance):
    from alibabacloud_cr20181201.client import Client
    from alibabacloud_cr20181201.models import GetAuthorizationTokenRequest
    from alibabacloud_tea_openapi.models import Config

    key, secret = credential()
    for name in ("no_proxy", "NO_PROXY"):
        os.environ[name] = os.environ.get(name, "") + ",cr.cn-shanghai.aliyuncs.com"
    try:
        client = Client(
            Config(
                access_key_id=key,
                access_key_secret=secret,
                region_id="cn-shanghai",
                endpoint="cr.cn-shanghai.aliyuncs.com",
                connect_timeout=10000,
                read_timeout=30000,
            )
        )
        result = client.get_authorization_token(
            GetAuthorizationTokenRequest(instance_id=instance)
        ).body
    except Exception:
        raise SetupError("ACR 临时授权请求失败，请检查实例、网络与凭据") from None
    if (
        result.code != "success"
        or not result.temp_username
        or not result.authorization_token
    ):
        raise SetupError("ACR 临时授权不可用")
    return result.temp_username, result.authorization_token


def verify(refs, instance, *, standalone=False):
    if standalone:
        analysis_host.configure(json.loads(private_text(PRIVATE / "environment.json")))
    private_text(PRIVATE / "analysis-ssh.key")
    if not refs or not all(
        re.fullmatch(re.escape(REGISTRY) + r"/[a-zA-Z0-9._/-]+@sha256:[a-f0-9]{64}", r)
        for r in refs
    ):
        raise SetupError("清单含未授权的镜像地址")
    user, access = token(instance)
    data = json.dumps(
        dict(user=user, token=access, registry=REGISTRY, refs=refs)
    ).encode()
    code = Path(__file__).with_name("registry_worker.py").read_text()
    try:
        response = analysis_host.ssh(
            "python3 -B -c " + shlex.quote(code), data, timeout=900
        )
        statuses = json.loads(response)
    except Exception:
        raise SetupError("分析机无法读取镜像，请检查 SSH 和 crane") from None
    if not isinstance(statuses, list) or len(statuses) != len(refs):
        raise SetupError("镜像核验记录不完整")
    for i, result in enumerate(statuses):
        if result != "ok":
            flag = (
                result
                if result
                in {"401", "403", "404", "429", "timeout", "digest", "missing"}
                else "read"
            )
            raise SetupError(
                f"镜像只读检查失败 {flag}，第 {i + 1} 个摘要 {refs[i].split('@')[-1]}"
            )
