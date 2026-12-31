"""Replay the original verification or judge evidence. Never call a model."""

import tempfile
from pathlib import Path

from general_rollout.abra.abra import require as need
from general_rollout.engine import grade
from general_rollout.engine.archive import material
from general_rollout.engine.errors import InconclusiveVerifier
from general_rollout.engine.files import encoded, read, sha
from general_rollout.paths import RAW


def recorded_verification(batch, s, meta, mod, ref, a, files):
    """Re-evaluate archived test evidence only. A changed verifier needs a fresh sandbox."""
    proof = read(batch / s.path / "verification.json")
    receipt, logs = grade.original(batch, s, proof, "verify")
    data, spec, timeout = mod.verify_input(RAW / s.dataset, s.case, ref, a, files)
    verified = receipt["receipt"]
    need(verified["verification"] == spec)
    need(
        {k: sha(v) for k, v in data.items()}
        == {k: v["sha256"] for k, v in spec["files"].items()}
    )
    issues = verified["verifier_issues"]
    if hasattr(mod, "verified_with_reference"):
        return mod.verified_with_reference(logs, files, issues, ref)
    return mod.verified(logs, files, issues)


def recorded_judge(batch, s, ref, answer, *, folder=None):
    """Use the production stage parser on a private copy. Missing calls cannot go online."""
    from general_rollout.engine.quota import QuotaPaused
    from general_rollout.grading.judge import JudgeExhausted, TransportExhausted, judge

    if folder is None:
        folder = material(batch, s) / s.path.name / "judge"
    model = read(batch / "schedule.json")["judge"]["model"]
    n = len(list(folder.glob("*.request")))
    need(n > 0 and n == len(list(folder.glob("*.json"))))
    with tempfile.TemporaryDirectory(dir="/dev/shm") as tmp:
        copy = Path(tmp)
        before = {}
        for i in range(n):
            for suffix in ("request", "json"):
                name = f"{i}.{suffix}"
                data = (folder / name).read_bytes()
                before[name] = sha(data)
                (copy / name).write_bytes(data)
            try:
                result = judge(
                    copy, s.dataset, ref, answer, model, {}, lambda: True, None
                )
            except QuotaPaused:
                # The next recorded call is allowed only if the protocol needed it.
                need(i + 1 < n)
            except (JudgeExhausted, TransportExhausted, InconclusiveVerifier):
                need(i + 1 == n)
                need(
                    all(sha((folder / k).read_bytes()) == v for k, v in before.items())
                )
                raise
            else:
                need(i + 1 == n)
        need(all(sha((folder / k).read_bytes()) == v for k, v in before.items()))
        return result


def recorded_score(batch, s, meta):
    result = grade.evaluate(
        batch, s, meta, verify=recorded_verification, replay_judge=recorded_judge
    )
    if result.get("error_message"):
        result = dict(result)
        result["error_message_sha256"] = sha(encoded(result.pop("error_message")))
    return result
