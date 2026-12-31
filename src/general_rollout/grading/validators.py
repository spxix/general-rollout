"""Isolated Python 3.12 worker for pinned, publisher-supplied validators."""

import contextlib
import hashlib
import io
import json
import os
import resource
import signal
import sys
from importlib import import_module
from pathlib import Path

from general_rollout.benchmarks import directory

HERE = Path(__file__).resolve().parent
ENV = Path(sys.prefix)
OFFICIAL = ENV / "official"


def setup(kind):
    os.environ.update(
        NLTK_DATA=str(ENV / "nltk"), OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1"
    )
    from importlib.metadata import version

    for requirement in (HERE / "validators.txt").read_text().splitlines():
        package, pinned = requirement.split("==")
        if version(package) != pinned:
            raise RuntimeError("validator dependency mismatch")
    lock = json.loads((directory(kind) / "validator.lock.json").read_bytes())
    folder = OFFICIAL / lock["repo"].split("/")[-1]
    for rel, digest in lock["files"].items():
        if hashlib.sha256((folder / rel).read_bytes()).hexdigest() != digest:
            raise ValueError("changed validator")
    sys.path.insert(0, str(folder))


def score_answer(src, lock, ref, answer):
    import subprocess

    from general_rollout.data.environments import worker
    from general_rollout.engine.files import encoded

    p = subprocess.run(
        worker("validators/bin/python", "general_rollout.grading.validators"),
        input=encoded([lock["kind"], ref, answer]),
        capture_output=True,
        timeout=90,
    )
    if p.returncode:
        raise RuntimeError("isolated validator failed")
    result = json.loads(p.stdout)
    result.setdefault("label", "pass" if result["score"] else "fail")
    return result


if __name__ == "__main__":
    resource.setrlimit(resource.RLIMIT_AS, (2 << 30, 2 << 30))
    resource.setrlimit(resource.RLIMIT_CPU, (50, 55))
    signal.alarm(75)
    kind, ref, answer = json.load(sys.stdin)
    with contextlib.redirect_stdout(io.StringIO()):
        setup(kind)
        validator = import_module(f"general_rollout.benchmarks.{kind}.validator")
        result = validator.validate(ref, answer)
    print(json.dumps(result))
