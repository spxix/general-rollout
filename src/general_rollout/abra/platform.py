"""Read-only requests using the active Abra CLI account and one connection per thread."""

import http.client
import json
import os
import threading
import time
import urllib.parse
import uuid
from pathlib import Path

from general_rollout.engine.errors import RolloutError

_local = threading.local()


def get(path):
    config = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    session = json.loads((config / "spx-lab-orchestrator/session.json").read_bytes())
    url = urllib.parse.urlsplit(session["baseUrl"])
    origin = f"{url.scheme}://{url.netloc}"
    headers = (
        {"Authorization": "Bearer " + session["bearerToken"]}
        if "bearerToken" in session
        else {"Cookie": session["cookie"], "Origin": origin}
    )
    if getattr(_local, "origin", None) != origin:
        if hasattr(_local, "connection"):
            _local.connection.close()
        transport = {
            "https": http.client.HTTPSConnection,
            "http": http.client.HTTPConnection,
        }
        _local.connection = transport[url.scheme](url.hostname, url.port, timeout=90)
        _local.origin = origin
    conn = _local.connection
    path = url.path.rstrip("/") + "/api/lab/" + path
    for attempt in range(4):
        try:
            conn.request("GET", path, headers=headers)
            response = conn.getresponse()
            body = response.read()
            if response.status == 200:
                return json.loads(body)
            if response.status not in (408, 429, 500, 502, 503, 504) or attempt == 3:
                raise RolloutError("transport", "poll", status=response.status)
            delay = response.getheader("Retry-After", "")
        except (OSError, http.client.HTTPException):
            conn.close()
            if attempt == 3:
                raise RolloutError("transport", "poll") from None
            delay = ""
        time.sleep(min(int(delay), 30) if delay.isdecimal() else 0.5 * 2**attempt)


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
