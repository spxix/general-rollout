"""Read immutable manifests with the existing crane installation on the AgenticFS host."""

import base64
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path


def matches(raw, build):
    image = json.loads(raw)
    labels = image["config"].get("Labels") or {}
    return (
        "commit" not in build
        or labels.get("org.opencontainers.image.revision") == build["commit"]
    ) and image["os"] + "/" + image["architecture"] == build["platform"]


def inspect(ref, binary, env, build=None):
    try:
        result = subprocess.run(
            [binary, "manifest", ref], env=env, capture_output=True, timeout=60
        )
    except subprocess.TimeoutExpired:
        return "timeout"
    if result.returncode:
        return "read"
    # Some crane versions add a trailing newline.
    for raw in (result.stdout, result.stdout.removesuffix(b"\n")):
        if ref.endswith("@sha256:" + hashlib.sha256(raw).hexdigest()):
            break
    else:
        return "digest"
    if build and ref == build["image"]:
        try:
            config = subprocess.run(
                [binary, "config", "--platform", build["platform"], ref],
                env=env,
                capture_output=True,
                timeout=60,
            )
            if config.returncode or not matches(config.stdout, build):
                return "revision"
        except (subprocess.TimeoutExpired, KeyError, ValueError, TypeError):
            return "revision"
    return "ok"


def main():
    os.umask(0o077)
    request = json.load(sys.stdin)
    binary = shutil.which("crane") or Path.home() / "bin/crane"
    if not os.access(binary, os.X_OK):
        print(json.dumps(["missing"] * len(request["refs"])))
        return
    user, token = request["auth"]
    key = base64.b64encode(f"{user}:{token}".encode()).decode()
    with tempfile.TemporaryDirectory(dir="/dev/shm") as folder:
        auth = {request["registry"]: {"auth": key}}
        Path(folder, "config.json").write_text(json.dumps({"auths": auth}))
        env = dict(os.environ, DOCKER_CONFIG=folder)
        with ThreadPoolExecutor(4) as pool:
            print(
                json.dumps(
                    list(
                        pool.map(
                            lambda ref: inspect(ref, binary, env, request["build"]),
                            request["refs"],
                        )
                    )
                )
            )


if __name__ == "__main__":
    main()
