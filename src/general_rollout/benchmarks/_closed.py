"""Closed-book material stays private. Only the prompt and original image go to Abra."""

import hashlib
import json

from general_rollout.paths import LOCAL, RAW

ENV = LOCAL / "validators"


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


def verdict(content):
    label = json.loads(content)["verdict"]
    return dict(score={"CORRECT": 1, "INCORRECT": 0}[label], label=label)


def payload(model, system, user):
    return dict(
        model=model,
        response_format={"type": "json_object"},
        messages=[dict(role="system", content=system), dict(role="user", content=user)],
    )
