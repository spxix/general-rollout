"""Read-only BFF requests, with a TLS connection per polling thread."""

import http.client
import json
import threading
import urllib.error
import urllib.parse
import urllib.request
import uuid

from general_rollout.config import check_identity, private_text
from general_rollout.engine.errors import RolloutError
from general_rollout.paths import PRIVATE, SetupError, secure

_local = threading.local()
_expected = None


ENDPOINT = "https://eval-pre.simplexfoundry.com"
LOGIN = PRIVATE / "spx-lab-orchestrator"


def session():
    secure(LOGIN)
    value = json.loads(private_text(LOGIN / "session.json"))
    if value["baseUrl"].rstrip("/") != ENDPOINT or not value.get("cookie"):
        raise SetupError("当前工作目录未登录 eval-pre，请执行 rollout login")
    return value


def login(email):
    import subprocess

    secure(LOGIN)
    args = ["abra", "login", ENDPOINT]
    if email:
        args.append(email)
    if subprocess.call(args):
        raise SetupError("Abra 登录未完成")
    check_identity(identity())
    return dict(logged_in=True)


def ensure_login():
    if (LOGIN / "session.json").exists():
        try:
            account = identity()
        except urllib.error.HTTPError as exc:
            if exc.code not in (401, 403):
                raise SetupError("无法检查 eval-pre 登录，请检查网络和账号") from None
        else:
            check_identity(account)
            return "reused"
    login(None)
    return "authorized"


def identity():
    req = urllib.request.Request(
        ENDPOINT + "/api/v1/auth/me", headers={"Cookie": session()["cookie"]}
    )
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
        req, timeout=15
    ) as response:
        account = json.load(response)
    return {k: account[k] for k in ("id", "email")}


def bind(url):
    global _expected
    _expected = url.rstrip("/")


def get(path):
    s = session()
    url = s["baseUrl"].rstrip("/")
    u = urllib.parse.urlsplit(url)
    if (
        (_expected and url != _expected)
        or u.scheme != "https"
        or not u.hostname
        or u.username
        or u.password
        or u.query
        or u.fragment
    ):
        raise ValueError("platform origin")
    for attempt in range(2):
        if getattr(_local, "url", None) != url:
            _local.connection = http.client.HTTPSConnection(
                u.hostname, u.port, timeout=70
            )
            _local.url = url
        c = _local.connection
        try:
            c.request(
                "GET",
                u.path + "/api/lab/" + path,
                headers={"Cookie": s["cookie"], "Origin": u.scheme + "://" + u.netloc},
            )
            response = c.getresponse()
            body = response.read()
            if response.status != 200:
                raise RolloutError("transport", "poll", status=response.status)
            return json.loads(body)
        except (OSError, http.client.HTTPException):
            c.close()
            if attempt:
                raise


def inventory():
    rows = []
    seen = set()
    path = "runs"
    while True:
        page = get(path)
        rows.extend(page["runs"])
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
