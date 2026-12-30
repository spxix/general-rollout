"""Remote read-only worker. Receive short-lived credentials only through SSH stdin."""

import hashlib
import json
import os
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HELPER = """#!/usr/bin/env python3
import json,sys,os
if sys.argv[1:]!=['get'] or sys.stdin.read().strip()!=os.environ['TARGET_REGISTRY']:
    sys.exit(1)
print(json.dumps({'Username':os.environ['R_USER'],'Secret':os.environ['R_TOKEN']}))
"""


def inspect(ref, env):
    binary = Path.home() / "bin/crane"
    if not binary.is_file():
        return "missing"
    try:
        p = subprocess.run(
            [binary, "manifest", ref], env=env, capture_output=True, timeout=60
        )
    except subprocess.TimeoutExpired:
        return "timeout"
    if p.returncode:
        return next(
            (
                x
                for x in ("401", "403", "404", "429", "timeout")
                if x.encode() in p.stderr.lower()
            ),
            "read",
        )
    # Some crane versions add a newline when printing a manifest.
    for raw in (p.stdout, p.stdout.removesuffix(b"\n")):
        if ref.endswith("@sha256:" + hashlib.sha256(raw).hexdigest()):
            return "ok"
    return "digest"


def main():
    os.umask(0o077)
    request = json.load(sys.stdin)
    with tempfile.TemporaryDirectory(dir=Path.home()) as folder:
        root = Path(folder)
        (root / "config.json").write_text(
            json.dumps({"credHelpers": {request["registry"]: "rollout"}})
        )
        helper = root / "docker-credential-rollout"
        helper.write_text(HELPER)
        helper.chmod(0o700)
        env = dict(
            os.environ,
            PATH=folder + ":" + os.environ["PATH"],
            DOCKER_CONFIG=folder,
            TARGET_REGISTRY=request["registry"],
            R_USER=request["user"],
            R_TOKEN=request["token"],
        )
        with ThreadPoolExecutor(4) as pool:
            print(
                json.dumps(
                    list(pool.map(lambda ref: inspect(ref, env), request["refs"]))
                )
            )


if __name__ == "__main__":
    main()
