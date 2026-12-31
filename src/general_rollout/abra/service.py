"""Select exactly one native model. Only its provider may cross the sandbox boundary."""

import uuid
from urllib.parse import urlsplit

from general_rollout.config import load, registered, required, select
from general_rollout.engine.files import sha
from general_rollout.paths import SetupError

GATEWAY_URL = "https://llm-gw-pre.simplexfoundry.com/v1"
DIGEST_HEADER = "X-Digest-Session-ID"


def is_gateway(url):
    return url.rstrip("/") == GATEWAY_URL


def gateway_headers(provider):
    if not is_gateway(provider.get("baseUrl", "")):
        return {}
    return {DIGEST_HEADER: str(uuid.uuid4())}


def check_endpoint(spec, lock):
    endpoint = required(spec, "baseUrl").rstrip("/")
    if sha(endpoint.encode()) != lock["endpoint_sha256"]:
        raise SetupError("固定裁判的模型 ID 与锁定服务地址不匹配")


def judge_config(lock):
    """Bind the recipe's judge to the current provider and its shared quota."""
    cfg = load()
    name = select(registered(cfg), lock["model"])["service"]
    check_endpoint(cfg["providers"][name], lock)
    return dict(lock, service=name, quota=name)


def provider(c):
    cfg = load()
    name = c["service"]
    model_id = c["model"]
    if select(registered(cfg), model_id)["service"] != name:
        raise SetupError("原始模型 ID 与运行记录指定的 provider 不一致")
    spec = cfg["providers"][name]
    url = urlsplit(required(spec, "baseUrl"))
    if (
        url.scheme != "https"
        or not url.hostname
        or url.username is not None
        or url.password is not None
        or url.query
        or url.fragment
    ):
        raise SetupError("baseUrl 须为不含凭据、查询参数和片段的 HTTPS 地址")
    if is_gateway(spec["baseUrl"]) or "apiKey" in spec:
        required(spec, "apiKey")
    if "endpoint_sha256" in c:
        check_endpoint(spec, c)
    return dict(spec, models=[m for m in spec["models"] if m["id"] == model_id])
