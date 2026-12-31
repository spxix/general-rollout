"""Isolated Python environments, installed only for selected protocols."""

import shutil
import subprocess
import zipfile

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
                check=True,
                capture_output=True,
            )
        subprocess.run(
            [*uv, "pip", "sync", "--python", str(interpreter), str(lock)],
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


def setup(name, offline=False):
    requirements = {
        "math": ("3.12", "grading/math.txt"),
        "validators": ("3.12", "grading/validators.txt"),
        "automation": ("3.13", "benchmarks/automation/runtime/requirements.txt"),
    }
    version, file = requirements[name]
    return environment(name, version, BASE / file, offline)


def math(fetch):
    setup("math", fetch.offline)
    pins = read(BASE / "grading/matharena.json")
    fetch.many(
        (LOCAL / "math" / "sources" / k, m["sha256"], m["url"]) for k, m in pins.items()
    )


def validator(fetch, kind):
    setup("validators", fetch.offline)
    root = LOCAL / "validators"
    lock = read(BASE / "grading/validators.json")
    for repo, rev in lock["revisions"].items():
        name = repo.split("/")[-1]
        if name in lock["uses"][kind]:
            fetch.many(
                (root / "official" / name / k, h, github(repo, rev, k))
                for k, h in lock["files"][name].items()
            )
    if kind == "ifbench":
        for name, digest in lock["nltk"].items():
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


def abra_cli(offline=False):
    if shutil.which("abra"):
        return "available"
    if not shutil.which("npm"):
        raise SetupError("请先安装 Node.js 22.9 以上版本和 npm，再执行 rollout setup")
    target = secure(LOCAL / "abra")
    args = [
        "npm",
        "install",
        "--prefix",
        str(target),
        "--@spxix:registry=https://npm.simplexfoundry.com/",
        "@spxix/abra-cli@0.1.21",
        "--no-audit",
        "--no-fund",
    ]
    if offline:
        args.append("--offline")
    process = subprocess.run(args, capture_output=True)
    if process.returncode or not shutil.which(
        "abra", path=str(target / "node_modules/.bin")
    ):
        raise SetupError(
            "Abra CLI 安装失败，请检查内部 npm 源访问权限或提前安装 @spxix/abra-cli@0.1.21"
        )
    return "installed"


def templates():
    """Create editable private configurations, preserving every existing file."""
    from general_rollout.paths import CONFIGS, PRIVATE

    secure(PRIVATE / "llm")
    created = []
    for source, target in [
        ("environment.json", "environment.json"),
        ("models.json", "models.json"),
        ("service.env.example", "llm/ds_flash_1214_gateway.env"),
    ]:
        path = PRIVATE / target
        if not path.exists() and not path.is_symlink():
            write(path, (CONFIGS / source).read_bytes())
            created.append(target)
    return dict(created=created)
