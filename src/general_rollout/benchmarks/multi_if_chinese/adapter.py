"""Run the release's strict per-instruction checks on each actual response."""

import functools
import json
import tarfile
import threading
import types

from general_rollout.engine.files import sha
from general_rollout.paths import RAW

from .._dialogue import prepare, score

DATASET = RAW / __package__.split(".")[-1]

_LANGDETECT_LOCK = threading.Lock()


@functools.cache
def evaluator(revision, digest):
    import os

    os.environ["NLTK_DATA"] = str(RAW.parents[1] / ".local/validators/nltk")
    import langdetect

    langdetect.DetectorFactory.seed = 0
    path = DATASET / (revision[:8] + ".tar.gz")
    if sha(path.read_bytes()) != digest:
        raise ValueError("Multi-IF checker drift")
    with tarfile.open(path) as tar:

        def source(name):
            [f] = [f for f in tar if f.name.endswith("/" + name)]
            return tar.extractfile(f).read()

        module = types.ModuleType("ifeval")
        exec(compile(source("ifeval.py"), "ifeval.py", "exec"), vars(module))
        env = {"ifeval": module}
        exec(
            compile(
                source("metrics.py").replace(b"import ifeval\n", b"\n"),
                "metrics.py",
                "exec",
            ),
            env,
        )
        return env["gen_acc_strict"]


def score_answer(src, lock, ref, answer):
    answers = json.loads(answer)
    with _LANGDETECT_LOCK:
        check = evaluator(lock["checker_revision"], lock["archive_sha256"])
        bits = []
        for reply, user, rule in zip(answers, ref["turns"], ref["checks"], strict=True):
            result = check(
                dict(
                    prompt=user,
                    response=reply,
                    instruction_id_list=rule["instructions"],
                    kwargs=rule["arguments"],
                )
            )
            bits.append(result["follow_instruction_list"])
    return score(bits)


__all__ = ["prepare", "score_answer"]
