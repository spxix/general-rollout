"""Read only new complete journal records. Never return messages or HTTP bodies."""

import io
import json
import re
from datetime import datetime

from . import workspace


def scan(sid, state, pattern):
    prefix, top = workspace.attempt(sid, None)
    state.pop("guest_status", None)
    if "work" in top:
        path = prefix + "work/outputs"
        if "outputs" in workspace.directory(sid, prefix + "work"):
            if "sandbox_receipt.json" in workspace.directory(sid, path):
                raw = workspace.download(sid, path + "/sandbox_receipt.json")
                status = json.loads(raw).get("status")
                if status in (
                    "preparing",
                    "running",
                    "finished",
                    "failed",
                    "cancelled",
                ):
                    state["guest_status"] = status
    if "state" not in top:
        return state
    offsets = state.setdefault("offsets", {})
    for name, entry in workspace.directory(sid, prefix + "state").items():
        if name in ("runner.jsonl", "events.jsonl") or not name.endswith(".jsonl"):
            continue
        key = prefix + "state/" + name
        offset = offsets.get(key, 0)
        if entry["type"] != "file" or entry["size"] < offset:
            raise ValueError("journal changed")
        if entry["size"] == offset:
            continue
        with io.BytesIO(workspace.download(sid, key)) as stream:
            stream.seek(offset)
            while (line := stream.readline()).endswith(b"\n"):
                x = json.loads(line)
                kind = x.get("customType")
                data = x.get("data") or {}
                msg = x.get("message") or {}
                if (
                    kind in ("abra.http.headers", "abra.http")
                    and data.get("status") == 402
                ):
                    state["payment_required"] = True
                if kind == "abra.request":
                    state["requests"] = state.get("requests", 0) + 1
                    state["pending"] = True
                    state["header_since"] = datetime.fromisoformat(
                        x["timestamp"].replace("Z", "+00:00")
                    ).timestamp()
                elif kind == "abra.response":
                    state["tokens"] = state.get("tokens", 0) + int(
                        data.get("total_tokens", 0)
                    )
                    state["pending"] = False
                elif kind == "abra.http":
                    state.pop("header_since", None)
                    status = int(data["status"])
                    if status == 401:
                        state["auth_failures"] = state.get("auth_failures", 0) + 1
                    if status >= 400:
                        state["pending"] = False
                        state["http_errors"] = state.get("http_errors", 0) + 1
                        if status in (429, 504):
                            state["limited"] = state.get("limited", 0) + 1
                if msg.get("role") == "assistant":
                    state.pop("header_since", None)
                    state["pending"] = False
                    if re.search(pattern, str(msg.get("errorMessage", "")), re.I):
                        state["quota"] = True
                offsets[key] = stream.tell()
    return state
