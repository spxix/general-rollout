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

HERE = Path(__file__).resolve().parent
ENV = Path(sys.prefix)
OFFICIAL = ENV.parent / "if_multi_constraints_upto5/validator"


def setup(kind):
    os.environ.update(
        NLTK_DATA=str(ENV / "nltk"), OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1"
    )
    from importlib.metadata import version

    for requirement in (HERE / "validators.txt").read_text().splitlines():
        package, pinned = requirement.split("==")
        if version(package) != pinned:
            raise RuntimeError("validator dependency mismatch")
    lock = json.loads((HERE / "collection.lock.json").read_text())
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


def instructions(kind, ref, answer):
    from langdetect import DetectorFactory

    DetectorFactory.seed = 0
    ids = ref["instruction_id_list"]
    if not ids or len(ids) != len(ref["kwargs"]):
        raise ValueError("invalid constraints")
    if kind == "ifevalg":
        import dataclasses
        import logging
        from abc import ABC, abstractmethod
        from typing import Any

        from open_instruct.IFEvalG import instructions_registry

        # Use the pinned verifier and its actual base/result classes without
        # importing unrelated distributed training and remote judge clients.
        scope = {
            **globals(),
            "dataclasses": dataclasses,
            "ABC": ABC,
            "abstractmethod": abstractmethod,
            "Any": Any,
            "instructions_registry": instructions_registry,
            "logger": logging.getLogger(__name__),
        }
        official = definitions(
            "open-instruct/open_instruct/ground_truth_utils.py",
            {
                "VerifierConfig",
                "VerificationResult",
                "VerifierFunction",
                "remove_thinking_section",
                "IFEvalVerifier",
            },
            scope,
        )
        verifier = official["IFEvalVerifier"]()

        def evaluate(keys, kwargs):
            label = repr([dict(instruction_id=keys, kwargs=kwargs)])
            return verifier([], answer, label, selected_input=True).score

        value = evaluate(ids, ref["kwargs"])
        constraints = [
            evaluate([key], [args])
            for key, args in zip(ids, ref["kwargs"], strict=True)
        ]
        if any(x not in (0, 1) for x in constraints) or (
            sum(constraints) / len(ids) != value
        ):
            raise ValueError("IFEvalG constraint score drift")
        return dict(
            score=value,
            constraints=constraints,
            training_eligible=value == 1,
            label="pass" if value == 1 else "partial" if value else "fail",
        )


def math_reference(ref, *, audited=False):
    from math_verify import LatexExtractionConfig, parse

    config = [LatexExtractionConfig()]
    gold = ref["answer"].strip().strip("$")
    expected = parse(
        r"\boxed{" + gold + "}",
        extraction_config=config,
        fallback_mode="no_fallback",
        raise_on_error=audited,
    )
    if not expected:
        raise ValueError("unparseable math reference")
    return expected


def math(ref, answer, *, audited=False):
    from math_verify import ExprExtractionConfig, LatexExtractionConfig, parse, verify
    from math_verify.errors import TimeoutException

    try:
        expected = math_reference(ref, audited=audited)
        config = [LatexExtractionConfig()]
        if audited:
            # Task-39 uses the standard text + LaTeX parser without a required wrapper.
            config.append(ExprExtractionConfig())
        actual = parse(
            answer,
            extraction_config=config,
            fallback_mode="no_fallback",
            raise_on_error=audited,
        )
        if audited and not actual:
            return dict(score=0, label="extraction_failed")
        return dict(
            score=int(bool(actual) and verify(expected, actual, raise_on_error=audited))
        )
    except (TimeoutException, TimeoutError):
        if not audited:
            raise
        return dict(issue="math_timeout")
    except Exception as exc:
        if not audited:
            raise
        if isinstance(exc, ValueError) and exc.args == ("unparseable math reference",):
            return dict(issue="math_reference")
        return dict(issue="math_runtime")


def validate(kind, ref, answer):
    if kind == "math_verify":
        return math(ref, answer, audited=True)
    if kind == "deepmath":
        return math(ref, answer)
    if kind != "ifevalg":
        raise ValueError("unknown validator")
    return instructions(kind, ref, answer)


if __name__ == "__main__":
    resource.setrlimit(resource.RLIMIT_AS, (2 << 30, 2 << 30))
    resource.setrlimit(resource.RLIMIT_CPU, (50, 55))
    signal.alarm(75)
    kind, ref, answer = json.load(sys.stdin)
    with contextlib.redirect_stdout(io.StringIO()):
        setup(kind)
        result = validate(kind, ref, answer)
    print(json.dumps(result))
