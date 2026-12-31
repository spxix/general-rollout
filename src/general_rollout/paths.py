"""The working directory owns private state. Package sources are always read-only."""

import os
import stat
from pathlib import Path

BASE = Path(__file__).resolve().parent
WORK = Path(os.environ.get("ROLLOUT_HOME", ".")).expanduser().resolve()
DATA = WORK / ".data"
PRIVATE = WORK / ".private"
LOCAL = WORK / ".local"
RAW = DATA / "raw"
PROCESSED = DATA / "processed"
POOLS = DATA / "pools"
RUNS = WORK / "runs"
ROOT = BASE.parents[1]
RECIPES = ROOT / "recipes"
CONFIG = PRIVATE / "config.yaml"
EXAMPLE = ROOT / "config.example.yaml"


def artifacts(root):
    """Restricted inputs, archived replies and grading evidence for one run."""
    return root / "artifacts"


class SetupError(Exception):
    """Only pass fixed, non-sensitive messages to this exception."""


def secure(path):
    path = Path(path)
    if path.resolve() != path or not path.is_relative_to(WORK):
        raise SetupError("工作目录中存在不安全的链接")
    current = WORK
    for part in path.relative_to(WORK).parts:
        current /= part
        current.mkdir(mode=0o700, exist_ok=True)
        info = current.lstat()
        if (
            not stat.S_ISDIR(info.st_mode)
            or stat.S_IMODE(info.st_mode) != 0o700
            or info.st_uid != os.getuid()
        ):
            raise SetupError("私有目录须由当前用户持有且权限为 0700")
    return path


def initialize():
    import subprocess

    os.umask(0o077)
    os.environ["ROLLOUT_HOME"] = str(WORK)
    # The native Abra CLI must use precisely the same account as API reads.
    os.environ["XDG_CONFIG_HOME"] = str(PRIVATE)
    WORK.mkdir(mode=0o700, parents=True, exist_ok=True)
    if any((p / ".git").exists() for p in (WORK, *WORK.parents)):
        for path in (
            CONFIG,
            *(p / "placeholder" for p in (DATA, PRIVATE, LOCAL, RUNS)),
        ):
            if subprocess.run(
                ["git", "check-ignore", "-q", str(path)], cwd=WORK
            ).returncode:
                raise SetupError(
                    "请先配置 .data/、.private/、.local/ 和 runs/ 的 Git 忽略规则"
                )
    for root in (RAW, PROCESSED, POOLS, PRIVATE, LOCAL, RUNS):
        secure(root)
    binary = LOCAL / "abra/node_modules/.bin"
    if (binary / "abra").is_file():
        prefer_cli(binary)


def prefer_cli(binary):
    if str(binary) not in os.get_exec_path():
        os.environ["PATH"] = os.pathsep.join([str(binary), *os.get_exec_path()])
