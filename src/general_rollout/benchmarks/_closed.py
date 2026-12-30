"""Closed-book material stays private. Only the prompt and original image go to Abra."""

import hashlib
import json
import subprocess
from pathlib import Path

from general_rollout.engine.files import encoded
from general_rollout.paths import LOCAL, RAW

ENV = LOCAL / "validators"


def clean_answer(answer):
    """The collector already selected the final text channel."""
    return answer


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def source(lock, name):
    path = RAW / lock["repo"] / name
    if digest(path) != lock["files"][name]:
        raise ValueError("source digest mismatch")
    return path


def image(data):
    import io

    from PIL import Image

    with Image.open(io.BytesIO(data)) as im:
        mime = Image.MIME[im.format]
        im.verify()
    if mime not in ("image/png", "image/jpeg", "image/webp", "image/gif"):
        raise ValueError("unsupported original image")
    return mime, data


def score_answer(src, lock, ref, answer):
    answer = clean_answer(answer)
    if not answer.strip() and lock["kind"] != "ifevalg":
        return {"score": 0, "label": "empty"} | (
            {"strict": 0} if lock["kind"] == "ifbench" else {}
        )
    p = subprocess.run(
        [
            ENV / "bin/python",
            "-I",
            "-B",
            Path(__file__).parents[1] / "grading/validators.py",
        ],
        input=encoded([lock["kind"], ref, answer]),
        capture_output=True,
        timeout=90,
    )
    if p.returncode:
        raise RuntimeError("isolated validator failed")
    result = json.loads(p.stdout)
    if lock["kind"] == "math_verify" and "issue" in result:
        return result
    result.setdefault("label", "pass" if result["score"] else "fail")
    return result


def verdict(content):
    label = json.loads(content)["verdict"]
    return dict(score={"CORRECT": 1, "INCORRECT": 0}[label], label=label)


def payload(model, system, user):
    return dict(
        model=model,
        response_format={"type": "json_object"},
        messages=[dict(role="system", content=system), dict(role="user", content=user)],
    )
