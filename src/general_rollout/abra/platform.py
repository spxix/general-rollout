"""Read-only requests using the active Abra CLI account and one connection per thread."""

import http.client
import json
import os
import shutil
import threading
import time
import urllib.parse
import uuid
from pathlib import Path

from general_rollout.config import private_text
from general_rollout.engine.errors import RolloutError
from general_rollout.paths import SetupError

_local = threading.local()
_pinned = None
ENDPOINT = "https://eval-pre.simplexfoundry.com"
LOGIN_HINT = "请用原生 Abra CLI 登录 eval-pre 后重试"


def session():
    if not shutil.which("abra"):
        raise SetupError("未找到 Abra CLI，请先安装并登录 eval-pre")
    base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    try:
        value = json.loads(private_text(base / "spx-lab-orchestrator/session.json"))
        if not isinstance(value, dict) or not isinstance(value.get("baseUrl"), str):
            raise ValueError
        if value["baseUrl"].rstrip("/") != ENDPOINT:
            raise SetupError("Abra CLI 当前环境不正确，" + LOGIN_HINT)
        key = "bearerToken" if "bearerToken" in value else "cookie"
        if not isinstance(value.get(key), str) or not value[key].strip():
            raise ValueError
    except (OSError, ValueError):
        raise SetupError("无法读取有效的 Abra 登录状态，" + LOGIN_HINT) from None
    if _pinned is not None and _pinned != value:
        raise SetupError("Abra 登录状态已切换，请核对批次账号后重新启动")
    return value


def match(account, config):
    if account["id"] != config["owner"] or account["email"] != config["email"]:
        raise SetupError("当前 Abra 账号与批次归属不符，请切换回原账号")


def identity():
    global _pinned
    value = session()
    try:
        account = json.loads(_request("/api/v1/auth/me", value))
        fields = {k: account[k] for k in ("id", "email")}
        if not all(isinstance(v, str) and v for v in fields.values()):
            raise ValueError
    except RolloutError as exc:
        if exc.http_status in (401, 403):
            raise SetupError("Abra 登录已失效或无权限，" + LOGIN_HINT) from None
        raise SetupError("无法连接 eval-pre，请检查网络及登录状态") from None
    except (KeyError, TypeError, ValueError):
        raise SetupError("无法确认当前 Abra 账号，" + LOGIN_HINT) from None
    _pinned = value
    return fields


def _request(path, value):
    headers = (
        {"Authorization": "Bearer " + value["bearerToken"]}
        if "bearerToken" in value
        else {"Cookie": value["cookie"], "Origin": ENDPOINT}
    )
    if not hasattr(_local, "connection"):
        _local.connection = http.client.HTTPSConnection(
            urllib.parse.urlsplit(ENDPOINT).hostname, timeout=90
        )
    conn = _local.connection
    for attempt in range(4):
        try:
            conn.request("GET", path, headers=headers)
            response = conn.getresponse()
            body = response.read()
            if response.status == 200:
                return body
            if response.status not in (408, 429, 500, 502, 503, 504) or attempt == 3:
                raise RolloutError("transport", "poll", status=response.status)
            delay = response.getheader("Retry-After", "")
        except (OSError, http.client.HTTPException):
            conn.close()
            if attempt == 3:
                raise RolloutError("transport", "poll") from None
            delay = ""
        time.sleep(min(int(delay), 30) if delay.isdecimal() else 0.5 * 2**attempt)


def download(path):
    return _request("/api/lab/" + path, session())


def get(path):
    return json.loads(download(path))


def inventory():
    rows = []
    seen = set()
    path = "runs"
    while True:
        page = get(path)
        rows.extend(dict(runId=r["runId"], status=r["status"]) for r in page["runs"])
        cursor = page.get("cursor")
        if not cursor:
            return rows
        if cursor in seen:
            raise ValueError("repeated inventory cursor")
        seen.add(cursor)
        path = "runs?" + urllib.parse.urlencode({"cursor": cursor})


def run_path(rid):
    if str(uuid.UUID(rid)) != rid:
        raise ValueError("invalid run identity")
    return "runs/" + rid
