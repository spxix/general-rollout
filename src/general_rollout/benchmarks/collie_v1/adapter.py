"""Official COLLIE checking over a restricted, data-only constraint representation."""

import json
import subprocess
from pathlib import Path

from .._collection import ENV, clean_answer
from .._pool import prepare_pool as prepare


def score_answer(src, lock, ref, answer):
    proc = subprocess.run(
        [ENV / "bin/python", "-I", "-B", Path(__file__).with_name("validate.py")],
        input=encoded_line([ref, answer]),
        capture_output=True,
        timeout=90,
    )
    if proc.returncode:
        raise RuntimeError("constraint checker failed")
    return json.loads(proc.stdout)


def encoded_line(row):
    return json.dumps(row, ensure_ascii=False).encode() + b"\n"


__all__ = ["clean_answer", "prepare", "score_answer"]
