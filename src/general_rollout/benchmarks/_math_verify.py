"""Final-answer grading in the same isolated environment as DeepMath and SAND-Math."""

import subprocess

from general_rollout.engine.errors import InconclusiveVerifier

from ._collection import score_answer as isolated


def score_answer(src, lock, ref, answer):
    # Only the validator sees the kind. The pool renderer must not add an answer-format instruction.
    try:
        result = isolated(
            src, dict(lock, kind="math_verify"), {"answer": ref["answer"]}, answer
        )
    except subprocess.TimeoutExpired:
        raise InconclusiveVerifier("math_timeout") from None
    except (RuntimeError, ValueError, OSError, KeyError):
        raise InconclusiveVerifier("math_runtime") from None
    if "issue" in result:
        raise InconclusiveVerifier(result["issue"])
    return dict(result, validator="math-verify-0.9.0", sympy="1.14.0")
