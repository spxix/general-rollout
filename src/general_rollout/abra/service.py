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


def endpoint_matches(spec, lock):
    endpoint = required(spec, "baseUrl").rstrip("/")
    return sha(endpoint.encode()) == lock["endpoint_sha256"]


def judge_config(lock):
    """Bind the recipe's judge to the current provider and its shared quota."""
    cfg = load()
    matches = [
        name
        for name, models in registered(cfg).items()
        if lock["model"] in models and endpoint_matches(cfg["providers"][name], lock)
    ]
    if not matches:
        raise SetupError("未登记与配方锁定的模型 ID 和服务地址匹配的裁判")
    if len(matches) != 1:
        raise SetupError("多个 provider 同时匹配固定裁判的模型 ID 和服务地址")
    (name,) = matches
    return dict(lock, service=name, quota=name)


def provider(c):
    cfg = load()
    name = c["service"]
    model_id = c["model"]
    model = select(registered(cfg), name, model_id)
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
    if "endpoint_sha256" in c and not endpoint_matches(spec, c):
        raise SetupError("固定裁判的服务地址与配方不匹配")
    return dict(spec, models=[model])
