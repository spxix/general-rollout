"""Read the session root via the native FS API. No shell, mounts or text truncation."""

import re
from pathlib import Path
from urllib.parse import urlencode

from general_rollout.engine.files import freeze, read, sha, write

from . import platform


class MissingMetadata(ValueError):
    """A local download cannot prove sandbox file ownership without the API."""


def component(name):
    if (
        not isinstance(name, str)
        or name in ("", ".", "..")
        or any(c in name for c in "/\\\0")
    ):
        raise ValueError("invalid workspace component")
    return name


def endpoint(sid, action, **query):
    if not re.fullmatch(r"ses_[0-9A-HJKMNP-TV-Z]{26}", sid):
        raise ValueError("invalid session")
    return f"sessions/{sid}/workspace/{action}?" + urlencode(
        dict(root="session", **query)
    )


def directory(sid, path=""):
    query = dict(depth=1)
    if path:
        query["path"] = path
    seen = set()
    entries = {}
    while True:
        page = platform.get(endpoint(sid, "tree", **query))
        for entry in page["entries"]:
            name = component(entry["name"])
            if name in entries:
                raise ValueError("duplicate workspace entry")
            entries[name] = entry
        cursor = page.get("nextAfter")
        if not cursor and not page.get("truncated"):
            return entries
        if not cursor or cursor in seen:
            raise ValueError("incomplete workspace listing")
        seen.add(cursor)
        query["after"] = cursor


def download(sid, path):
    return platform.download(endpoint(sid, "file", path=path, mode="download"))


def attempt(sid, execution):
    root = directory(sid)
    if ".attempts" not in root:
        return "", root
    attempts = directory(sid, ".attempts")
    if not execution:
        (execution,) = [k for k in attempts if k.startswith("exe_")]
    if (
        not re.fullmatch("exe_[A-Za-z0-9_-]+", execution)
        or attempts[execution]["type"] != "dir"
    ):
        raise ValueError("execution identity")
    prefix = f".attempts/{execution}/"
    return prefix, directory(sid, prefix.rstrip("/"))


def checked(data, entry):
    digest = sha(data)
    if len(data) != entry["size"] or entry.get("sha256", digest) != digest:
        raise ValueError("workspace file changed")
    return digest


def snapshot(request):
    """Fetch terminal artifacts. Each completed file survives an interrupted transfer."""
    sid = request["sessionId"]
    endpoint(sid, "tree")
    folder = Path(request["root"]) / sid
    if folder.resolve() != folder:
        raise ValueError("unsafe session path")
    identity = {
        k: request.get(k) for k in ("runId", "sessionId", "taskId", "executionId")
    }
    commit = folder / "snapshot.json"
    if commit.exists():
        snapshot = read(commit)
        if snapshot["identity"] != identity:
            raise ValueError("session identity changed")
        for name, digest in snapshot["files"].items():
            p = folder / name
            if (
                not p.resolve().is_relative_to(folder)
                or p.resolve() != p
                or sha(p.read_bytes()) != digest
            ):
                raise ValueError("local archive changed")
        return snapshot["owners"]

    if request.get("read_answer"):
        raise ValueError("missing local original")
    prefix, top = attempt(sid, identity["executionId"])
    files, owners = {}, {}
    freeze(folder / "identity.json", identity)

    def fetch(path, entry):
        dest = folder / path
        if (
            entry["type"] != "file"
            or dest.resolve() != dest
            or not dest.is_relative_to(folder)
        ):
            raise ValueError("unsafe workspace file")
        marker = folder / ".download" / sha(path.encode())
        if marker.exists():
            binding = read(marker)
            if binding["entry"] != entry:
                raise ValueError("terminal file changed")
            digest = checked(dest.read_bytes(), entry)
            if digest != binding["sha256"]:
                raise ValueError("cached file changed")
        else:
            raw = download(sid, path)
            digest = checked(raw, entry)
            write(dest, raw)
            freeze(marker, dict(entry=entry, sha256=digest))
        files[path] = digest

    def logs(path):
        entries = directory(sid, path)
        for name, entry in sorted(entries.items()):
            if name.endswith(".jsonl"):
                fetch(path + "/" + name, entry)

    if "state" in top:
        logs(prefix + "state")
    if request["spec"]["mode"] == "solve":
        logs(".puck/journal")
    if "inputs" in top:
        entries = directory(sid, prefix + "inputs")
        for name in request["files"]:
            path = prefix + "inputs/" + component(name)
            fetch(path, entries[name])
            if files[path] != request["files"][name]:
                raise ValueError("workspace input changed")
    output = prefix + "work/outputs"
    entries = directory(sid, output)
    receipt = "sandbox_receipt.json"
    fetch(output + "/" + receipt, entries[receipt])
    r = read(folder / output / receipt)
    required = {receipt, *r.get("verifier_files", {}), *r.get("exports", {})}
    if r.get("required_artifact") and r.get("export_ok"):
        required.add(r["required_artifact"])
    for name in sorted(required):
        entry = entries[component(name)]
        if name != receipt:
            fetch(output + "/" + name, entry)
        owners[name] = [entry.get("uid"), entry.get("gid")]
    if request["spec"]["execution_env"] == "dind" and any(
        type(x) is not int for pair in owners.values() for x in pair
    ):
        raise MissingMetadata("workspace API missing original uid/gid")
    freeze(commit, dict(identity=identity, files=files, owners=owners))
    return owners
