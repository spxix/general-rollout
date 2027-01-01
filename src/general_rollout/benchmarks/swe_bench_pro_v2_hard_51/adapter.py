"""SWE-bench Pro v2. Keep the official verifier in a fresh checkout."""

import json
import tomllib
from pathlib import Path

from general_rollout.engine.files import encoded, sha

from ..material import checked

backend = "dind"
allow_internet = False
verify_internet = True


def image(lock, cid):
    return lock["cases"][sha(cid.encode())]["image"]


def prepare(src, lock, wanted=None):
    ids = checked(src / "hard51_ids.txt", lock["list_sha256"]).decode().splitlines()
    for cid in ids:
        if wanted is not None and cid not in wanted:
            continue
        key = sha(cid.encode())
        hashes = lock["cases"][key]["files"]
        cfg = tomllib.loads(
            checked(src / key / "task.toml", hashes["task.toml"]).decode()
        )
        if (cfg["agent"]["network_mode"], cfg["verifier"]["network_mode"]) != (
            "no-network",
            "public",
        ):
            raise ValueError("unexpected network policy")
        prompt = checked(src / key / "instruction.md", hashes["instruction.md"])
        ref = dict(hashes=hashes, timeout=int(cfg["verifier"]["timeout_sec"]))
        yield (
            cid,
            (
                {"instruction.md": prompt},
                dict(
                    artifact_mode="git_patch",
                    patch_source="worktree",
                    timeout_sec=int(cfg["agent"]["timeout_sec"]),
                ),
                encoded(ref),
            ),
        )


def verification_env(src, cid, ref):
    from general_rollout.abra.registry import REGISTRY
    from general_rollout.engine.files import read

    folder = Path(__file__).parent
    pin = image(read(folder / "source.lock.json"), cid)
    return dict(
        execution_env="dind",
        artifact_mode="git_patch",
        patch_source="worktree",
        cwd="/app",
        image=REGISTRY + "/" + pin["repo"] + "@" + pin["digest"],
        setup_command=(folder / "verify-env.sh").read_text(),
        verify_user="root",
        allow_internet=verify_internet,
    )


def verification(timeout):
    # Run the publisher's test harness even on a rejected patch. The independent
    # apply result takes precedence over any score obtained on the unpatched base.
    return f"""set -eu
cd /app
chmod +x /tests/test.sh /tests/run_script.sh
log=/logs/verifier
rc=0
(git apply --verbose /tests/replay.patch || git apply --3way /tests/replay.patch || patch --fuzz=3 -p1 -i /tests/replay.patch) >"$log/apply.log" 2>&1 || rc=$?
echo "$rc" >"$log/apply-code"
rc=0
timeout --kill-after=5 {timeout} bash /tests/test.sh >"$log/test-stdout.txt" 2>&1 || rc=$?
echo "$rc" >"$log/exit-code"
"""


def verify_input(src, cid, ref, archive, files):
    key = sha(cid.encode())
    data = {
        k.removeprefix("tests/"): checked(src / key / k, h)
        for k, h in ref["hashes"].items()
        if k.startswith("tests/")
    }
    data["model.patch"] = files["model.patch"]
    command = verification(ref["timeout"])
    # node-gyp downloads the same headers for each native extension. Keep the
    # locked build input on the verifier side and use the publisher build as-is.
    lock = json.loads(Path(__file__).with_name("source.lock.json").read_bytes())
    if headers := lock["cases"][key].get("node_headers"):
        asset = "node-v18.20.8-headers.tar.gz"
        data[asset] = checked(src / key / asset, headers["sha256"])
        command = (
            """set -eu
test "$(node --version)" = v18.20.8
export npm_config_nodedir="$(mktemp -d)"
tar xzf /tests/node-v18.20.8-headers.tar.gz --strip-components=1 -C "$npm_config_nodedir"
test -s "$npm_config_nodedir/include/node/node.h"
"""
            + command
        )
    inputs = {
        name: dict(
            path="/tests/replay.patch" if name == "model.patch" else "/tests/" + name,
            sha256=sha(value),
        )
        for name, value in data.items()
    }
    outputs = {
        name: dict(
            path="/logs/verifier/" + name,
            required=name in ("exit-code", "apply-code"),
            log=name.endswith((".log", "stdout.txt")),
        )
        for name in (
            "exit-code",
            "apply-code",
            "reward.txt",
            "output.json",
            "apply.log",
            "test-stdout.txt",
            "run-script-stdout.txt",
            "run-script-stderr.txt",
        )
    }
    return (
        data,
        dict(
            base=archive["receipt"]["base_sha"],
            command=command,
            files=inputs,
            outputs=outputs,
        ),
        ref["timeout"] + 60,
    )


def verified(raw, files, issues):
    if not files["model.patch"]:
        return dict(score=0, label="empty_patch")
    if int(raw["apply-code"]):
        return dict(score=0, label="apply_failed")
    if int(raw["exit-code"]) == 124:
        return dict(score=0, label="tests_timeout")
    tests = json.loads(raw["output.json"])["tests"]
    reward = raw["reward.txt"].strip()
    valid = {"PASSED", "FAILED", "SKIPPED", "ERROR", "XFAIL", "XPASS"}
    if (
        reward not in (b"0", b"1")
        or not isinstance(tests, list)
        or not tests
        or not all(
            isinstance(t, dict) and t.get("name") and t.get("status") in valid
            for t in tests
        )
    ):
        raise ValueError("invalid publisher evidence")
    return dict(
        score=int(reward),
        label="correct" if int(reward) else "tests_failed",
        tests=len(tests),
        diagnostics=issues,
    )
