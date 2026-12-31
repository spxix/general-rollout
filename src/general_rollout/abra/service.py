"""Compose a single-provider Pi configuration from a private service and a public model spec."""

import copy
import json
import uuid
from urllib.parse import urlsplit, urlunsplit

from general_rollout.config import load, required

GATEWAY = "ds_flash_1214_gateway"
GATEWAY_URL = "https://llm-gw-pre.simplexfoundry.com/v1"
DIGEST_HEADER = "X-Digest-Session-ID"


def gateway_headers(provider):
    if provider.get("baseUrl") != GATEWAY_URL:
        return {}
    return {DIGEST_HEADER: str(uuid.uuid4())}


def transport_model(model):
    result = copy.deepcopy(model)
    if "extra_body" not in result:
        return result
    extra = result.pop("extra_body")
    if not isinstance(extra, dict) or any(
        not isinstance(k, str) or not k for k in extra
    ):
        raise ValueError("Expected extra_body object with nonempty keys")
    json.dumps(extra, allow_nan=False)
    params = result.setdefault("samplingParams", {})
    if "extra_body" in params or params.keys() & extra.keys():
        raise ValueError("Duplicate model parameters")
    params["extra_body"] = extra
    return result


def provider(c, *, sandbox=False):
    service, model = c["service"], c["model"]
    settings = load()["services"][service]
    token = required(settings, "token")
    key = "sandbox_url" if sandbox and "sandbox_url" in settings else "url"
    url = urlsplit(required(settings, key))
    if (
        url.scheme != "https"
        or not url.hostname
        or url.username
        or url.password
        or url.query
        or url.fragment
    ):
        raise ValueError("Expected HTTPS service root without credentials")
    path = url.path.rstrip("/")
    if not path.endswith(("/v1", "/v2")):
        path += "/v1"
    matches = [m for m in settings["models"].values() if m["id"] == model]
    if len(matches) != 1:
        raise ValueError("Expected one matching model on the requested service")
    entry = matches[0]
    config = {
        "api": required(settings, "api"),
        "authHeader": settings.get("authHeader", True),
        "compat": copy.deepcopy(settings.get("compat", {})),
        "models": [transport_model(entry)],
        "baseUrl": urlunsplit((url.scheme, url.netloc, path, "", "")),
        "apiKey": token,
    }
    if service == GATEWAY and config["baseUrl"] != GATEWAY_URL:
        raise ValueError("Gateway endpoint mismatch")
    return config
