"""Read immutable manifests with the existing crane installation on the analysis host."""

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


def inspect(ref, binary, env):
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
            return "ok"
    return "digest"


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
                        pool.map(lambda ref: inspect(ref, binary, env), request["refs"])
                    )
                )
            )


if __name__ == "__main__":
    main()
