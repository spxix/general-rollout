"""Discover benchmark packages only when selected by a recipe."""

import re
from importlib import import_module
from pathlib import Path

from general_rollout.engine.files import read

ROOT = Path(__file__).parent


def benchmark_id(name):
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


def directory(name):
    if not name or benchmark_id(name) != name:
        raise ValueError("invalid benchmark")
    path = ROOT / name
    if path.resolve() != path or not (path / "source.lock.json").is_file():
        raise ValueError("unknown benchmark")
    return path


def describe(name):
    """Report metadata lives in each package, independent of grading dependencies."""
    directory(name)
    return import_module(f".{name}", __name__)


def adapter(name, binding=None):
    folder = directory(name)
    lock = read(folder / "source.lock.json")
    mod = import_module(f".{name}.adapter", __name__)
    backend = getattr(mod, "backend", "local")
    if backend not in ("local", "dind"):
        raise ValueError("unsupported backend")
    if binding:
        if set(binding) != {"corpus"} or not getattr(mod, "corpus", False):
            raise ValueError("unexpected binding")
        lock.update(binding)
    return mod, lock, backend
