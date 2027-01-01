"""Restore the exact hidden tests from a snapshot or a verified publisher shard."""

import gzip
import io
import json
import shlex
from pathlib import Path

from general_rollout.abra import agenticfs
from general_rollout.data import snapshot
from general_rollout.engine.files import encoded, read, sha
from general_rollout.paths import DATA, SetupError

HERE = Path(__file__).parent


def extract(ref, lock):
    manifest = HERE / "shards.json"
    if sha(manifest.read_bytes()) != lock["shards_sha256"]:
        raise ValueError("shard manifest drift")
    source = read(manifest)[ref["shard"]]
    script = (HERE / "fixture.py").read_text()
    try:
        result = agenticfs.ssh(
            "umask 077; python3 -B -c " + shlex.quote(script),
            encoded([source, ref]),
            timeout=7200,
        )
    except Exception:
        raise SetupError(
            "无法在分析机核验并提取发布方测试，请检查网络、磁盘与 PyArrow"
        ) from None
    row = json.loads(gzip.decompress(result))
    if not row["test_cases"] or sha(row["checker"].encode()) != ref["checker_sha256"]:
        raise ValueError("invalid publisher checker")
    return result


def fixture(fetch, lock, ref):
    key = "tests/" + sha(encoded(ref))
    payload = fetch.raw / (key + ".gz")
    metadata = payload.with_suffix(".json")
    assets = lock["assets"]
    expected = assets[key + ".gz"]["sha256"]
    origin = None
    if not (
        payload.exists()
        or fetch.offline
        or (
            fetch.source
            and (fetch.source / DATA.name / payload.relative_to(DATA)).is_file()
        )
    ):
        origin = io.BytesIO(extract(ref, lock))
    fetch.get(payload, expected, origin=origin)
    declaration = encoded(dict(shard=ref["shard"], row=ref["row"], sha256=expected))
    fetch.get(metadata, assets[key + ".json"]["sha256"], origin=io.BytesIO(declaration))
    if metadata.read_bytes() != declaration:
        raise ValueError("fixture identity drift")


def prepare(fetch, lock, info):
    common = {k: v for k, v in lock["assets"].items() if not k.startswith("tests/")}
    ids = snapshot.prepare(fetch, dict(lock, assets=common), info)
    for raw in snapshot.records(lock["pool"], lock, ids):
        fixture(fetch, lock, json.loads(raw)["reference"])
    return ids
