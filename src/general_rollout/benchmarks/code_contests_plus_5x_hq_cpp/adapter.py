"""C++17 solution generation. Resolve only selected private fixtures, then replay in DinD."""

import gzip
import json
import re
from pathlib import Path

from general_rollout.engine.files import encoded, read, sha
from general_rollout.paths import RAW

from .._collection import digest, selected_pool
from ..material import local

verification = True
LOCK = Path(__file__).with_name("source.lock.json")

ROOT = RAW / __package__.split(".")[-1]
STORE = ROOT / "tests"


def prepare(src, lock, wanted=None):
    for line in selected_pool("contests", lock, wanted):
        r = json.loads(line)
        ref = r["reference"]
        path = STORE / (sha(encoded(ref)) + ".gz")
        manifest = read(path.with_suffix(".json"))
        if manifest != dict(shard=ref["shard"], row=ref["row"], sha256=digest(path)):
            raise ValueError("fixture drift")
        prompt = (
            r["prompt"]
            + "\n\nWrite a complete GNU C++17 solution in a single fenced cpp code block. Read standard input and write standard output."
        )
        yield (
            r["id"],
            local(
                r["id"], prompt.encode(), dict(locator=ref, fixture=manifest["sha256"])
            ),
        )


def verification_env(src, cid, ref):
    from general_rollout.abra import registry as api

    image = read(LOCK)["image"]
    return dict(
        execution_env="dind",
        verify_user="root",
        allow_internet=False,
        cwd="/tmp",
        artifact_mode="final_message",
        image=api.REGISTRY + "/" + image["repo"] + "@" + image["digest"],
        limits=dict(cpu=2, memory_mib=4096),
    )


def verify_input(src, cid, ref, a, files):
    loc = ref["locator"]
    raw = (STORE / (sha(encoded(loc)) + ".gz")).read_bytes()
    if sha(raw) != ref["fixture"]:
        raise ValueError("test suite drift")
    suite = json.loads(gzip.decompress(raw))
    if (
        not suite["test_cases"]
        or sha(suite["checker"].encode()) != loc["checker_sha256"]
        or set(suite) != {"checker", "test_cases", "time_limit", "memory_limit"}
    ):
        raise ValueError("invalid fixture")
    blocks = re.findall(
        r"```(?:cpp|c\+\+|cxx|gnu\+\+)?(?:17|20)?[ \t]*\r?\n(.*?)```",
        a["answer"],
        re.S | re.I,
    )
    suite["programs"] = [blocks[0] if len(blocks) == 1 else ""]
    data = {
        "runner.py": LOCK.with_name("runner.py").read_bytes(),
        "testlib.h": (ROOT / "testlib.h").read_bytes(),
    }
    if {k: sha(v) for k, v in data.items()} != read(LOCK)["verifier_files"]:
        raise ValueError("compiler drift")
    data["input.gz"] = gzip.compress(encoded(suite), mtime=0)
    return (
        data,
        dict(
            command="python3 /tests/runner.py",
            files={k: dict(path="/tests/" + k, sha256=sha(v)) for k, v in data.items()},
            outputs={
                "result.json": dict(path="/logs/verifier/result.json", required=True)
            },
        ),
        min(
            10200,
            300 + len(suite["test_cases"]) * (1 + int(suite["time_limit"] / 1000)),
        ),
    )


def verified(raw, files, issues):
    from general_rollout.engine.errors import InconclusiveVerifier

    [r] = json.loads(raw["result.json"])
    if (
        issues
        or r["label"] not in ("pass", "empty", "compile", "runtime", "timeout", "wrong")
        or not 0 <= r["passed"] <= r["total"]
        or not r["total"]
        or r["score"] != int(r["label"] == "pass")
        or r["score"] != int(r["passed"] == r["total"])
    ):
        raise InconclusiveVerifier("invalid_test_results")
    return r


__all__ = ["prepare", "verification", "verification_env", "verified", "verify_input"]
