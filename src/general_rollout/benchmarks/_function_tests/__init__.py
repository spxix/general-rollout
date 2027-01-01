"""Replay only the exact test suite and runtime bound during calibration."""

import gzip
import json
import re
from pathlib import Path

from general_rollout.engine.files import encoded, read, sha
from general_rollout.paths import RAW

from .._collection import selected_pool
from ..deepcoder_preview_dataset_python.adapter import verification_env
from ..material import local

NAMES = {
    "bigcode": "bigcodebench_v0_1_0_hf_complete_python",
    "kodcode": "kodcode_v1_algorithm_data_structure_python",
}

verification = True


def prepare(src, lock, wanted=None):
    for raw in selected_pool(lock["pool"], lock, wanted):
        row = json.loads(raw)
        if wanted is not None and row["id"] not in wanted:
            continue
        fn = row["reference"]["entry"]
        if not fn.isidentifier():
            raise ValueError("invalid function name")
        prompt = (
            row["prompt"]
            + f"\n\nReturn the entire Python 3 solution, including imports and the top-level function {fn}, in one fenced python block."
        )
        yield (
            row["id"],
            local(
                row["id"], prompt.encode(), dict(row["reference"], kind=lock["pool"])
            ),
        )


def verify_input(src, cid, ref, a, files):
    blocks = re.findall(
        r"```(?:python3?|py)?[ \t]*\r?\n(.*?)```", a["answer"], re.S | re.I
    )
    code = blocks[0] if len(blocks) == 1 else ""
    src = read(Path(__file__).parents[1] / NAMES[ref["kind"]] / "source.lock.json")
    test = dict(kind=ref["kind"], test=ref["test"], programs=[code])
    data = {
        "input.gz": gzip.compress(encoded([test]), mtime=0),
        "runner.py": Path(__file__).with_name("runner.py").read_bytes(),
    }
    scientific = ref.get("scientific", False)
    if scientific:
        data["verifier.py"] = data["runner.py"]
        data["runner.py"] = Path(__file__).with_name("scientific.py").read_bytes()
    manifest = src["scientific_verifier_files" if scientific else "verifier_files"]
    for name, digest in manifest.items():
        if name == "runner.py":
            raw = data[name]
        elif scientific and name == "verifier.py":
            raw = data[name]
        elif scientific and name in ("libraries-a.bin", "libraries-b.bin"):
            raw = (RAW / NAMES["bigcode"] / "bigcode-libraries.tar.xz").read_bytes()
            raw = (
                raw[: len(raw) // 2]
                if name == "libraries-a.bin"
                else raw[len(raw) // 2 :]
            )
        elif name.endswith(".whl") and Path(name).name == name:
            raw = (RAW / NAMES[ref["kind"]] / "wheels" / name).read_bytes()
        else:
            raise ValueError("invalid verifier dependency")
        if sha(raw) != digest:
            raise ValueError("changed verifier dependency")
        data[name] = raw
    return (
        data,
        dict(
            command="python3 /tests/runner.py",
            files={k: dict(path="/tests/" + k, sha256=sha(b)) for k, b in data.items()},
            outputs={
                "result.json": dict(path="/logs/verifier/result.json", required=True)
            },
        ),
        180,
    )


def verified_with_reference(raw, files, issues, ref):
    if issues:
        raise ValueError("function verifier issue")
    [[[count, failed]]] = json.loads(raw["result.json"])
    if not (
        type(count) is int
        and type(failed) is int
        and count >= 0
        and failed >= 0
        and ref["count"] > 0
    ):
        raise ValueError("invalid test evidence")
    # For parameterized suites pytest expands one test definition into multiple cases.
    ok = (
        count >= ref["count"] if ref.get("collected") else count == ref["count"]
    ) and not failed
    return dict(
        score=int(ok),
        label="pass" if ok else "failed_tests" if count else "not_executable",
        executed=count,
        expected=ref["count"],
        failures=failed,
    )


__all__ = [
    "prepare",
    "verification",
    "verification_env",
    "verified_with_reference",
    "verify_input",
]
