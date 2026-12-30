"""Isolated Python environments, installed only for selected protocols."""

import subprocess
import zipfile

from general_rollout.engine.files import freeze, read, sha
from general_rollout.paths import BASE, LOCAL, SetupError, secure

from .fetch import github


def environment(name, version, lock, offline=False):
    folder = secure(LOCAL / name)
    interpreter = folder / "bin/python"
    marker = folder / "requirements.sha256"
    digest = sha(lock.read_bytes())
    if marker.exists() and interpreter.exists() and read(marker) == digest:
        return interpreter
    if offline:
        raise SetupError(f"请先运行 rollout setup {name} 安装隔离环境")
    if not interpreter.exists():
        subprocess.run(
            ["uv", "venv", "--no-project", "--python", version, str(folder)],
            check=True,
            capture_output=True,
        )
    subprocess.run(
        ["uv", "pip", "sync", "--python", str(interpreter), str(lock)],
        check=True,
        capture_output=True,
    )
    freeze(marker, digest)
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
                    data = archive.read(member)
                    from general_rollout.engine.files import write

                    write(target, data)


def tokenizer(model, wheels=None, offline=False):
    """Use an authorized K3 snapshot. The worker needs only the locked files."""
    from pathlib import Path

    import requests

    from general_rollout.grading.measure import LOCK, bundle

    from .fetch import Fetch

    fetch = Fetch(offline=offline)
    for name, digest in LOCK["assets"].items():
        target = LOCAL / "tokenizer" / name
        if target.exists():
            fetch.get(target, digest)
        elif name.endswith(".whl") and wheels is None:
            if offline:
                raise SetupError("缺少分词器 wheel，请指定 --wheels")
            project, version, *_ = name.split("-")
            response = requests.get(
                f"https://pypi.org/pypi/{project}/{version}/json", timeout=30
            )
            response.raise_for_status()
            (url,) = (
                x["url"]
                for x in response.json()["urls"]
                if x["filename"] == name and x["digests"]["sha256"] == digest
            )
            fetch.get(target, digest, url)
        else:
            source = Path(wheels if name.endswith(".whl") else model) / name
            with source.open("rb") as stream:
                fetch.get(target, digest, origin=stream)
    bundle()


def worker(interpreter, module):
    """Load the evaluator after the worker's own dependencies, even from a wheel."""
    return [
        LOCAL / interpreter,
        "-I",
        "-B",
        "-c",
        "import runpy,sys; sys.path.append(sys.argv[1]); runpy.run_module(sys.argv[2],run_name='__main__')",
        str(BASE.parent),
        module,
    ]


def templates():
    """Create editable private examples, preserving every existing file."""
    from general_rollout.engine.files import write
    from general_rollout.paths import PRIVATE, RECIPES

    examples = RECIPES.parent / "examples"
    secure(PRIVATE / "llm")
    created = []
    for source, target in [
        ("environment.json", "environment.json"),
        ("models.json", "models.json"),
        ("service.env.example", "llm/ds_flash_1214_gateway.env"),
    ]:
        path = PRIVATE / target
        if not path.exists() and not path.is_symlink():
            write(path, (examples / source).read_bytes())
            created.append(target)
    return dict(created=created)
