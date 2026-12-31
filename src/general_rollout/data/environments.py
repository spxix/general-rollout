"""Isolated Python environments, installed only for selected protocols."""

import subprocess
import zipfile

from general_rollout.benchmarks import directory
from general_rollout.engine.files import encoded, read, sha, write
from general_rollout.paths import BASE, LOCAL, SetupError, secure

from .fetch import github


def environment(name, version, lock, offline=False):
    folder = secure(LOCAL / name)
    interpreter = folder / "bin/python"
    marker = folder / "requirements.sha256"
    digest = sha(lock.read_bytes())
    if marker.exists() and interpreter.exists() and read(marker) == digest:
        return interpreter
    uv = ["uv", "--offline"] if offline else ["uv"]
    try:
        if not interpreter.exists():
            subprocess.run(
                [*uv, "venv", "--no-project", "--python", version, str(folder)],
                stdin=subprocess.DEVNULL,
                check=True,
                capture_output=True,
            )
        subprocess.run(
            [*uv, "pip", "sync", "--python", str(interpreter), str(lock)],
            stdin=subprocess.DEVNULL,
            check=True,
            capture_output=True,
        )
    except subprocess.CalledProcessError:
        hint = (
            "请先联网准备依赖或补全 uv 缓存" if offline else "请检查 Python 版本和包源"
        )
        raise SetupError(f"{name} 环境安装失败，{hint}") from None
    write(marker, encoded(digest), replace=True)
    return interpreter


def math(fetch):
    environment("math", "3.12", BASE / "grading/math.txt", fetch.offline)
    pins = read(BASE / "grading/matharena.json")
    fetch.many(
        (LOCAL / "math" / "sources" / k, m["sha256"], m["url"]) for k, m in pins.items()
    )


def validator(fetch, kind):
    environment("validators", "3.12", BASE / "grading/validators.txt", fetch.offline)
    root = LOCAL / "validators"
    lock = read(directory(kind) / "validator.lock.json")
    repo = lock["repo"]
    fetch.many(
        (root / "official" / kind / k, h, github(repo, lock["revision"], k))
        for k, h in lock["files"].items()
    )
    for name, digest in lock.get("nltk", {}).items():
        path = fetch.get(
            root / "nltk" / name,
            digest,
            github("nltk/nltk_data", "gh-pages", "packages/" + name),
        )
        with zipfile.ZipFile(path) as archive:
            for member in archive.infolist():
                if member.is_dir():
                    continue
                target = path.parent / member.filename
                if not target.resolve().is_relative_to(path.parent):
                    raise ValueError("resource path")
                write(target, archive.read(member))


def worker(interpreter, module):
    """Load the checkout after the worker's own dependencies."""
    return [
        LOCAL / interpreter,
        "-I",
        "-B",
        "-c",
        "import runpy,sys; sys.path.append(sys.argv[1]); runpy.run_module(sys.argv[2],run_name='__main__')",
        str(BASE.parent),
        module,
    ]
