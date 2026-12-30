"""Isolated Python 3.12 worker for pinned, publisher-supplied validators."""

import ast
import contextlib
import hashlib
import io
import json
import os
import resource
import signal
import sys
from pathlib import Path
from types import SimpleNamespace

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
    lock = json.loads((HERE / "validators.json").read_text())
    for name in lock["uses"].get(kind, []):
        for rel, sha in lock["files"][name].items():
            if hashlib.sha256((OFFICIAL / name / rel).read_bytes()).hexdigest() != sha:
                raise ValueError("changed validator")
        sys.path.insert(0, str(OFFICIAL / name))


def definitions(path, names, scope):
    """Load only named definitions from the checked upstream file, without server startup."""
    tree = ast.parse((OFFICIAL / path).read_text())
    tree.body = [n for n in tree.body if getattr(n, "name", None) in names]
    if {n.name for n in tree.body} != set(names):
        raise ValueError("missing official definitions")
    exec(compile(tree, path, "exec"), scope)
    return scope


def mmmu(ref, answer):
    import numpy as np

    # A failed extraction scores zero. Suppress only the publisher's random guess.
    api = definitions(
        "MMMU/mmmu-pro/evaluate.py",
        {"parse_multi_choice_response", "get_multi_choice_info"},
        dict(np=np, random=SimpleNamespace(choice=lambda _: None)),
    )
    options, letters = api["get_multi_choice_info"](ref["options"])
    if not 2 <= len(letters) <= 12 or ref["answer"] not in letters:
        raise ValueError("invalid options")
    pred = api["parse_multi_choice_response"](answer, letters, options)
    return dict(score=int(pred == ref["answer"]), label=pred or "extraction_failed")


def instructions(kind, ref, answer):
    from langdetect import DetectorFactory

    DetectorFactory.seed = 0
    ids = ref["instruction_id_list"]
    if not ids or len(ids) != len(ref["kwargs"]):
        raise ValueError("invalid constraints")
    if kind == "ifbench":
        import evaluation_lib as official

        row = official.InputExample(**ref)
        responses = {row.prompt: answer}
        strict = official.test_instruction_following_strict(row, responses)
        loose = official.test_instruction_following_loose(row, responses)
        return dict(
            score=int(loose.follow_all_instructions),
            strict=int(strict.follow_all_instructions),
        )
    raise ValueError("unknown validator")


def validate(kind, ref, answer):
    return mmmu(ref, answer) if kind == "mmmu_pro" else instructions(kind, ref, answer)


if __name__ == "__main__":
    resource.setrlimit(resource.RLIMIT_AS, (2 << 30, 2 << 30))
    resource.setrlimit(resource.RLIMIT_CPU, (50, 55))
    signal.alarm(75)
    kind, ref, answer = json.load(sys.stdin)
    with contextlib.redirect_stdout(io.StringIO()):
        setup(kind)
        result = validate(kind, ref, answer)
    print(json.dumps(result))
