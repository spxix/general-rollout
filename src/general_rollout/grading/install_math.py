"""Provision the locked evaluator once, without touching an existing installation."""

import json
import subprocess
import sys

from general_rollout.abra import analysis_host
from general_rollout.abra.service import private_text
from general_rollout.data.environments import math
from general_rollout.engine.files import read
from general_rollout.paths import BASE, LOCAL, PRIVATE

from .matharena import grade_batch


def install(fetch):
    analysis_host.configure(json.loads(private_text(PRIVATE / "environment.json")))
    math(fetch)
    ensure(provision=True)


def ensure(*, provision):
    """A read-only preflight never installs software on the analysis host."""
    state = analysis_host.ssh(
        "if test -d ~/.private/general-rollout/math; then echo ready; "
        "else echo missing; fi"
    ).strip()
    if state == b"missing":
        if not provision:
            return "install_on_run"
        upload()
    elif state != b"ready":
        raise ValueError("unexpected math environment status")
    grade_batch([])
    return "ready"


def upload():
    src = LOCAL / "math/sources"
    pins = read(BASE / "grading/matharena.json")
    site = LOCAL / "math/lib/python3.12/site-packages"
    modules = ["antlr4", "loguru", "mpmath", "regex", "sympy"]
    modules.extend(p.name for p in site.glob("*.dist-info"))
    data = subprocess.run(
        [
            "tar",
            "czf",
            "-",
            "--exclude=__pycache__",
            "--exclude=site-packages",
            "--exclude=tests",
            "--exclude=test",
            "-C",
            sys.base_prefix,
            "bin/python3.12",
            "lib/python3.12",
            "-C",
            str(site),
            *modules,
            "-C",
            str(src),
            *pins,
        ],
        capture_output=True,
        check=True,
    ).stdout
    analysis_host.ssh(
        """set -eu
umask 077
mkdir -p ~/.private/general-rollout
cd ~/.private/general-rollout
if test -d math; then cat >/dev/null; exit 0; fi
stage=$(mktemp -d .math.XXXXXXXX)
tar xzf - -C "$stage"
(cd "$stage" && bin/python3.12 -B -c 'from sympy.parsing.latex import parse_latex; assert str(parse_latex("x+1"))=="x + 1"')
mv -T -n "$stage" math
""",
        data,
    )
