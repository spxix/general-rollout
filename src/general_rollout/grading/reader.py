"""Verify original sessions on the AgenticFS host using only the standard library."""

import hashlib
import json
from collections import Counter
from pathlib import Path


def check(ok):
    if not ok:
        raise ValueError("trajectory integrity")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def fingerprint(obj):
    return digest(json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode())


def source_rows(source, join_sessions):
    path = Path(source["path"])
    session = path.parents[1] if path.parent.name == ".attempts" else path
    check(
        source["verified"]
        and session.name == source["session"]
        and source["events"]
        and source["sources"]
    )
    if path != session:
        check(path.name == source["execution"])

    def files(folder, names):
        for name, expected in sorted(names.items()):
            f = folder / name
            check(f.parent == folder and f.resolve() == f and f.suffix == ".jsonl")
            raw = f.read_bytes()
            check(digest(raw) == expected)
            yield f, expected, [json.loads(x) for x in raw.splitlines() if x.strip()]

    events = [
        r["event"]
        for _, _, rows in files(session / ".puck/journal", source["events"])
        for r in rows
        if r["event"].get("runId") == source["task"]
    ]
    check(events)
    logs = list(files(path / "state", source["sources"]))
    sessions = list(join_sessions(logs))
    check(
        {k: v for _, _, _, parts in sessions for k, v in parts.items()}
        == source["sources"]
    )
    roots = [
        name.name for name, _, rows, _ in sessions if not rows[0].get("parentSession")
    ]
    check(len(roots) == 1)
    grouped = {name.name: rows for name, _, rows, _ in sessions}
    for key in grouped:
        seen = set()
        while key != roots[0]:
            check(key in grouped and key not in seen)
            seen.add(key)
            key = Path(grouped[key][0]["parentSession"]).name
    root = roots[0]
    for name, rows in grouped.items():
        if name != root:
            check(any(x.get("customType") == "abra.projection" for x in rows))
            for _ in lite_requests(rows):
                pass
    return grouped[root], events


def lite_requests(rows):
    """Resolve Pi's entry references on the request's branch, before later edits."""
    entries, contexts, traces, cuts = {}, {}, {}, {}
    prior, projection, summary = [], None, None
    transport = expected = None
    sent = True

    def body_hash(payload):
        params = {k: v for k, v in payload.items() if k not in ("messages", "tools")}
        return fingerprint([payload["messages"], payload.get("tools"), params])

    for row in rows:
        if row["type"] == "session":
            continue
        tag, data = row.get("customType"), row.get("data") or {}
        key = row["id"]
        check(
            key not in entries
            and (not row.get("parentId") or row["parentId"] in entries)
        )
        entries[key] = row
        if tag == "abra.context":
            check(
                fingerprint({k: v for k, v in data.items() if k != "hash"})
                == data["hash"]
            )
            contexts[data["hash"]] = data
        elif tag in ("abra.http.start", "abra.summary_http"):
            check(tag == transport and data["hash"] == expected)
            sent = True
        elif tag == "abra.summary_request":
            check(sent)
            ms = [prior[m] if type(m) is int else m for m in data["messages"]]
            check(fingerprint(ms) == data["hash"])
            summary = data
            payload = dict(data["params"], messages=ms)
            transport, expected, sent = "abra.summary_http", body_hash(payload), False
            yield "summary", payload
        elif row["type"] == "compaction":
            check(summary and row["firstKeptEntryId"] in entries)
            cuts[key] = (row, summary)
            summary = None
        elif tag == "abra_compaction_trace":
            cid = data["compactionEntryId"]
            check(cid in cuts and cid not in traces)
            cut, request = cuts[cid]
            details = cut["details"]
            check(
                data["version"] == 2
                and data["traceNonce"] == details["traceNonce"]
                and data["path"] == details["path"] == request["path"]
                and data["trainingExclude"] == details["trainingExclude"]
                and data["summarySha256"] == digest(cut["summary"].encode())
                and data["model"]["id"] == request["params"]["model"]
                and data["usage"]
                and data["responseContent"]
                and data["compactInstructions"]
                and (
                    data["prefixEndEntryId"] is None
                    or data["prefixEndEntryId"] in entries
                )
            )
            traces[cid] = data
        elif tag == "abra.projection":
            check(projection is None)
            projection = data
            path = []
            parent = row.get("parentId")
            while parent:
                path.append(entries[parent])
                parent = path[-1].get("parentId")
            path.reverse()
            cut = next((x for x in reversed(path) if x["type"] == "compaction"), None)
            if cut:
                check(cut["id"] in traces)
                ids = [x["id"] for x in path]
                check(ids.index(cut["firstKeptEntryId"]) < ids.index(cut["id"]))
                path = path[ids.index(cut["firstKeptEntryId"]) :]
            active = {x["id"]: x for x in path}
            edits = [x for x in path if x["type"] == "context_edit"]
            check([e["id"] for e in edits] == data["edits"])
            replacements = {e["targetId"]: e["replacement"] for e in edits}
            ctx = contexts[data["context"]]
            check(0 <= data["prefix"] <= len(prior))
            ms = prior[: data["prefix"]]
            for part in data["order"]:
                if type(part) is int:
                    ms.append(ctx["messages"][part])
                    continue
                m = dict(part["rest"])
                for field, ref in part["refs"].items():
                    src = active[ref]["message"]
                    visible = replacements.get(ref, src)
                    check(visible is not None)
                    blocks = visible["content"]
                    kind = "text" if field == "content" else "thinking"
                    sep = (
                        "\n"
                        if src["role"] == "toolResult" or kind == "thinking"
                        else ""
                    )
                    m[field] = (
                        blocks
                        if isinstance(blocks, str)
                        else sep.join(b[kind] for b in blocks if b["type"] == kind)
                    )
                ms.append({k: m[k] for k in part["keys"]})
            check(fingerprint(ms) == data["messagesHash"])
            check(
                [m for m in ms if m["role"] in ("user", "system", "developer")]
                == ctx["messages"]
            )
            if cut:
                check(
                    any(
                        cut["summary"] in b.get("text", "")
                        for m in ms
                        if m["role"] == "user"
                        for b in (
                            [{"text": m["content"]}]
                            if isinstance(m["content"], str)
                            else m["content"]
                        )
                    )
                )
            prior = ms
        elif tag == "abra.request":
            check(
                projection
                and data["context"] == projection["context"]
                and data["harness"] == "abralite"
            )
            params = projection["params"]
            check(
                {
                    k: digest(v.encode()) if isinstance(v, str) else fingerprint(v)
                    for k, v in params.items()
                }
                == data["params"]
            )
            check(len(ctx["tools"]) == data["tools"])
            payload = dict(params, messages=prior)
            if projection["toolsPresent"]:
                payload["tools"] = ctx["tools"]
            check(sent)
            transport, expected, sent = "abra.http.start", body_hash(payload), False
            yield "answer", payload
            projection = None
    check(sent and projection is None and traces.keys() == cuts.keys())


def project(rows):
    """Preserve the original conversation across compaction, never append a replayed prefix."""
    messages, tools, pending, trace = [], [], {}, Counter()
    previous = reply = None
    waiting = False
    for row in rows:
        tag, data = row.get("customType"), row.get("data") or {}
        if tag == "abra.context":
            check(
                not data.get("instructions")
                and all(m["role"] in ("system", "user") for m in data["messages"])
            )
            check(
                fingerprint(
                    {
                        k: data[k]
                        for k in ("instructions", "messages", "tools")
                        if k in data
                    }
                )
                == data["hash"]
            )
            if not messages:
                messages.extend(data["messages"])
                tools = data["tools"]
        elif tag == "abra.request":
            check(not waiting)
            trace["requests"] += 1
            waiting = True
        elif tag == "abra.response":
            if waiting:
                reply = data
                trace["responses"] += 1
                waiting = False
                trace["missing_usage"] += int(
                    any(
                        type(data.get(k)) is not int
                        for k in ("prompt_tokens", "completion_tokens")
                    )
                )
            else:
                check(data == previous and not trace["duplicate_responses"])
                trace["duplicate_responses"] += 1
            previous = data
        if row.get("type") == "compaction":
            trace["compactions"] += 1
        msg = row.get("message") or {}
        role = msg.get("role")
        if role == "user" and trace["turns"]:
            check(not waiting and not pending and messages[-1]["role"] == "assistant")
            content = msg["content"]
            if isinstance(content, list):
                check(all(b["type"] == "text" for b in content))
                content = "".join(b["text"] for b in content)
            check(isinstance(content, str) and content.strip())
            messages.append(dict(role="user", content=content))
        if role not in ("assistant", "toolResult"):
            continue
        check(messages)
        blocks = msg.get("content") or []
        if isinstance(blocks, str):
            blocks = [dict(type="text", text=blocks)]
        if role == "toolResult":
            key, name = msg["toolCallId"], msg["toolName"]
            trace["unpaired"] += int(pending.pop(key, None) != name)
            check(all(b["type"] in ("text", "image") for b in blocks))
            parts = [
                dict(type="text", text=b["text"])
                if b["type"] == "text"
                else dict(
                    type="image_url",
                    image_url={"url": "data:" + b["mimeType"] + ";base64," + b["data"]},
                )
                for b in blocks
            ]
            content = (
                "\n".join(x["text"] for x in parts)
                if all("text" in x for x in parts)
                else parts
            )
            messages.append(
                dict(role="tool", tool_call_id=key, name=name, content=content)
            )
            trace["python_calls"] += int(name == "stateful_python_code_exec")
            trace["tool_errors"] += int(bool(msg.get("isError")))
            trace["last_tool_error"] = int(bool(msg.get("isError")))
            continue
        trace["unpaired"] += len(pending)
        pending.clear()
        trace["turns"] += 1
        if msg.get("stopReason") == "error":
            trace["error_turns"] += 1
        check(all(b["type"] in ("thinking", "text", "toolCall") for b in blocks))
        text = "".join(b["text"] for b in blocks if b["type"] == "text")
        thinking = "".join(
            b.get("thinking") or "" for b in blocks if b["type"] == "thinking"
        )
        trace["redacted"] += sum(bool(b.get("redacted")) for b in blocks)
        trace["missing"] += int(not thinking.strip())
        normal = msg.get("stopReason") in (
            "stop",
            "end_turn",
            "toolUse",
            "tool_use",
        ) and (reply or {}).get("finish_reason") not in ("length", "max_tokens")
        trace["normal_missing"] += int(normal and not thinking.strip())
        hashes = (reply or {}).get("reasoning") or {}
        visible = {
            v
            for k, v in hashes.items()
            if k in ("reasoning_content", "reasoning", "reasoning_text")
        }
        trace["thinking_mismatch"] += int(
            bool(visible) and digest(thinking.encode()) not in visible
        )
        reply = None
        current = dict(role=role, reasoning_content=thinking, content=text)
        for b in blocks:
            if b["type"] != "toolCall":
                continue
            key = b["id"]
            trace["calls"] += 1
            trace["unpaired"] += int(key in pending)
            pending[key] = b["name"]
            current.setdefault("tool_calls", []).append(
                dict(
                    id=key,
                    type="function",
                    function=dict(name=b["name"], arguments=b["arguments"]),
                )
            )
        messages.append(current)
    trace["unpaired"] += len(pending)
    check(messages and not waiting)
    if any(
        x.get("customType") == "abra.request"
        and (x.get("data") or {}).get("harness") == "abralite"
        for x in rows
    ):
        trace["lite"] = 1
        for kind, _ in lite_requests(rows):
            trace[kind + "_requests"] += 1
        check(trace["answer_requests"] == trace["requests"])
    return messages, tools, trace


def review(rows, events):
    messages, tools, trace = project(rows)
    return dict(
        trace=trace,
        projection_sha256=fingerprint([messages, tools]),
        delivery=[
            e["type"]
            for e in events
            if e["type"] in ("answer", "run.started", "run.completed", "run.failed")
        ],
    )
