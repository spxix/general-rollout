"""Compose a single-provider Pi configuration from a private service and a public model spec."""

import uuid
from urllib.parse import urlsplit

from general_rollout.config import load, registered, required, select
from general_rollout.paths import SetupError

GATEWAY = "ds_flash_1214_gateway"
GATEWAY_URL = "https://llm-gw-pre.simplexfoundry.com/v1"
DIGEST_HEADER = "X-Digest-Session-ID"


def gateway_headers(provider):
    if provider.get("baseUrl") != GATEWAY_URL:
        return {}
    return {DIGEST_HEADER: str(uuid.uuid4())}


def provider(c):
    """Isolate one native model in a freshly loaded provider, without translating it."""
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
    if name == GATEWAY and spec["baseUrl"] != GATEWAY_URL:
        raise SetupError("固定网关地址与配方不一致")
    if name == GATEWAY or "apiKey" in spec:
        required(spec, "apiKey")
    spec["models"] = [m for m in spec["models"] if m["id"] == model_id]
    return spec
