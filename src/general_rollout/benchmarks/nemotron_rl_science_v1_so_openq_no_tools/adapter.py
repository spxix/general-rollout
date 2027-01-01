"""Gym's configured extraction and equivalence labels with the shared judge transport."""

import json
import os
import subprocess
from pathlib import Path

from .._collection import LOCAL, digest
from .._pool import prepare_pool as prepare


def call(*args, dataset=__package__.split(".")[-1]):
    root = LOCAL / dataset / "gym"
    lock = json.loads(Path(__file__).with_name("source.lock.json").read_bytes())
    for name, h in lock["files"].items():
        if digest(root / name) != h:
            raise ValueError("science verifier mismatch")
    p = subprocess.run(
        [
            LOCAL / "gym/bin/python",
            "-B",
            Path(__file__).with_name("official.py"),
        ],
        env=dict(
            os.environ,
            PYTHONPATH=os.pathsep.join(map(str, [root, Path(__file__).parents[1]])),
        ),
        input=json.dumps(args).encode(),
        capture_output=True,
        timeout=90,
    )
    if p.returncode:
        raise ValueError("invalid Gym evidence or verdict")
    return json.loads(p.stdout)


def judge_payload(ref, answer, model, **kwargs):
    return dict(
        model=model,
        messages=call("prompt", ref, answer, **kwargs),
    )


def verdict(content, **kwargs):
    return call("verdict", {}, content, **kwargs)


__all__ = ["judge_payload", "prepare", "verdict"]
