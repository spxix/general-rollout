"""Content-addressed publisher files and audited, ordered training snapshots."""

import hashlib
import io
import json
import random
import struct
import tempfile
import zipfile
from pathlib import Path

from general_rollout.engine.files import encoded, read, sha, write
from general_rollout.paths import BASE, LOCAL, POOLS, RAW, SetupError, secure

from .environments import environment, math, validator

ENTRY = struct.Struct(">QQ32s32s")


def checked_path(root, relative):
    path = root / relative
    if path.resolve() != path or not path.is_relative_to(root):
        raise SetupError("快照路径越界")
    return path


def extract(archive, dest):
    with zipfile.ZipFile(archive) as z:
        for member in z.infolist():
            if member.is_dir():
                continue
            path = checked_path(dest, member.filename)
            secure(path.parent)
            write(path, z.read(member))


def setup(fetch, lock):
    raw = fetch.raw
    jobs = []
    for key, item in lock["assets"].items():
        jobs.append((checked_path(raw, key), item["sha256"], item.get("url")))
    fetch.many(jobs)
    for kind in lock.get("environments", ()):
        if kind == "math":
            math(fetch)
        elif kind == "validators":
            validator(fetch, "ifbench")
        else:
            version = {"gym": "3.13", "smith": "3.12", "easy": "3.12"}[kind]
            environment(
                kind, version, BASE / "grading" / (kind + ".txt"), fetch.offline
            )
    for name in lock.get("extract", ()):
        if name not in lock["assets"]:
            raise ValueError("unlocked verifier archive")
        extract(raw / name, LOCAL / raw.name / Path(name).stem)


def index(name, binding):
    path = POOLS / name / "records.idx"
    raw = path.read_bytes()
    if (
        sha(raw) != binding["index_sha256"]
        or len(raw) != ENTRY.size * binding["count"]
        or binding["rescan_hits"] != 0
        or not binding["audit_sha256"]
    ):
        raise ValueError("invalid audited index")
    return raw


def records(pool, lock, wanted=None):
    if pool != lock["pool"]:
        raise ValueError("pool binding mismatch")
    name = lock["dataset_id"]
    binding = lock["pool_index"]
    data = index(name, binding)
    target = (
        None
        if wanted is None
        else {hashlib.sha256(i.encode()).digest() for i in wanted}
    )
    found = set()
    full = hashlib.sha256()
    with (RAW / name / "records.bin").open("rb") as f:
        for start, size, expected, identity in ENTRY.iter_unpack(data):
            if target is not None and identity not in target:
                continue
            f.seek(start)
            line = f.read(size)
            if len(line) != size or hashlib.sha256(line).digest() != expected:
                raise ValueError("record drift")
            if (
                hashlib.sha256(str(json.loads(line)["id"]).encode()).digest()
                != identity
                or identity in found
            ):
                raise ValueError("record identity drift")
            found.add(identity)
            full.update(line)
            yield line
    if target is None:
        if full.hexdigest() != binding["sha256"]:
            raise ValueError("pool order drift")
    elif target != found:
        raise ValueError("missing record")


def restore_pool(fetch, lock, root):
    """Convert an authorized indexed export. Never infer a new audit or selection."""
    binding = lock["pool_index"]
    source = binding["source"]
    pool = lock["pool"]
    full = fetch.source / ".data"
    blob = checked_path(full, f"processed/records/{pool}.bin")
    if not blob.exists():
        return
    table = checked_path(full, f"pools/{pool}/{source['sha256']}.idx")
    from .fetch import authorized

    authorized(table, source["index_sha256"])
    if not blob.is_file() or blob.stat().st_mode & 0o777 != 0o600:
        raise SetupError("原始记录文件须为 0600 普通文件")
    raw = table.read_bytes()
    if len(raw) != ENTRY.size * source["count"]:
        raise ValueError("invalid source index")
    split = (
        lock["dataset_id"].removeprefix("dr_tulu2_")
        if pool in {"vqa", "dr_tulu2"}
        else None
    )
    digest = hashlib.sha256()
    ids = []
    converted = bytearray()
    with blob.open("rb") as f, tempfile.TemporaryFile(dir=secure(fetch.raw)) as output:
        for start, size, expected, identity in ENTRY.iter_unpack(raw):
            f.seek(start)
            line = f.read(size)
            if len(line) != size or hashlib.sha256(line).digest() != expected:
                raise ValueError("source record drift")
            digest.update(line)
            row = json.loads(line)
            cid = row["id"]
            if hashlib.sha256(cid.encode()).digest() != identity:
                raise ValueError("invalid source identity")
            if split is not None and row["split"] != split:
                continue
            ids.append(cid)
            converted.extend(ENTRY.pack(output.tell(), size, expected, identity))
            output.write(line)
        if (
            digest.hexdigest() != source["sha256"]
            or len(ids) != binding["count"]
            or output.tell() != binding["bytes"]
            or sha(converted) != binding["index_sha256"]
            or sha(encoded(ids)) != lock["ids_sha256"]
        ):
            raise ValueError("source export mismatch")
        output.seek(0)
        fetch.get(fetch.raw / "records.bin", binding["sha256"], origin=output)
        fetch.get(
            root / "records.idx", binding["index_sha256"], origin=io.BytesIO(converted)
        )
        fetch.get(
            root / "ids.json", lock["ids_sha256"], origin=io.BytesIO(encoded(ids))
        )


def inventory(fetch, lock):
    name = lock["dataset_id"]
    if fetch.raw != RAW / name:
        raise ValueError("dataset mismatch")
    root = POOLS / name
    if (
        fetch.source
        and "pool_index" in lock
        and not (
            (root / "ids.json").exists()
            or (fetch.source / ".data" / "pools" / name / "ids.json").exists()
        )
    ):
        restore_pool(fetch, lock, root)
    ids = read(fetch.get(root / "ids.json", lock["ids_sha256"]))
    if not isinstance(ids, list) or len(ids) != len(set(ids)):
        raise ValueError("duplicate publisher ID")
    if "pool_index" in lock:
        b = lock["pool_index"]
        fetch.get(root / "records.idx", b["index_sha256"])
        fetch.get(fetch.raw / "records.bin", b["sha256"])
        entries = ENTRY.iter_unpack(index(name, b))
        offset = 0
        for cid, (start, size, _, identity) in zip(ids, entries, strict=True):
            if (
                start != offset
                or size <= 0
                or hashlib.sha256(cid.encode()).digest() != identity
            ):
                raise ValueError("ordered pool identity drift")
            offset += size
        if offset != b["bytes"] or offset != (fetch.raw / "records.bin").stat().st_size:
            raise ValueError("invalid record offsets")
    return ids


def select(ids, info):
    if len(ids) != info["count"] or len(set(ids)) != len(ids):
        raise ValueError("population drift")
    if "sample" not in info:
        return ids
    rule = info["sample"]
    chosen = random.Random(rule["seed"]).sample(sorted(ids), rule["count"])
    if (
        sha(json.dumps(chosen, ensure_ascii=False, separators=(",", ":")).encode())
        != rule["sha256"]
    ):
        raise ValueError("sample drift")
    # Recover an evidenced subset of the same draw without sampling replacements.
    if "positions" in rule:
        positions = rule["positions"]
        if (
            not isinstance(positions, list)
            or not positions
            or any(type(i) is not int or not 0 <= i < len(chosen) for i in positions)
            or positions != sorted(set(positions))
        ):
            raise ValueError("invalid frozen selection")
        return [chosen[i] for i in positions]
    return chosen


def prepare(fetch, lock, info):
    setup(fetch, lock)
    ids = inventory(fetch, lock)
    if lock.get("calibrated_only"):
        ids = [cid for cid in ids if sha(cid.encode()) in lock["cases"]]
    if "dynamic_source_rel" in lock:
        source = read(fetch.raw / lock["dynamic_source_rel"])
        if set(ids) != set(source["cases"]):
            raise ValueError("dynamic source drift")
    return select(ids, info)


def numbered(fetch, lock, info):
    """Publisher files with one-based row numbers need no private ID snapshot."""
    from general_rollout.engine.files import encoded

    setup(fetch, lock)
    ids = [str(i + 1) for i in range(info["count"])]
    if sha(encoded(ids)) != lock["ids_sha256"]:
        raise ValueError("publisher row numbering drift")
    return select(ids, info)
