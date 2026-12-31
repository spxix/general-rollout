"""Read-only checks. No probe runs and no registry mutations."""

import re
import shutil

from general_rollout import config
from general_rollout.benchmarks import adapter
from general_rollout.engine import inventory
from general_rollout.engine.files import read, sha
from general_rollout.paths import SetupError

from . import abra, platform, registry
from .abra import require

REGISTRY = registry.REGISTRY


def build(recipe):
    path = recipe.folder / "build.json"
    b = read(path)
    require(
        sha(path.read_bytes()) == recipe.config["reuse_build_sha256"]
        and b["commit"] == recipe.config["commit"]
        and re.fullmatch("[0-9a-f]{40}", b["commit"])
        and b.get("harness", "abranext") == recipe.config["harness"]
        and b["answer_verified"] is True
        and b["platform"] == "linux/amd64"
        and re.fullmatch(r"[^@]+@sha256:[0-9a-f]{64}", b["image"])
    )
    return b


def images(recipe):
    refs = {build(recipe)["image"]}
    for name in recipe.order:
        mod, lock, backend = adapter(name)
        if backend != "dind":
            continue
        pins = (
            [mod.image(lock, cid) for cid in lock["cases"]]
            if hasattr(mod, "image")
            else [lock["image"]]
        )
        for image in pins:
            require(re.fullmatch(r"sha256:[0-9a-f]{64}", image["digest"]))
            refs.add(f"{REGISTRY}/{image['repo']}@{image['digest']}")
    return sorted(refs)


def identity():
    who = platform.identity()
    return dict(owner=who["id"], email=who["email"])


def route(c):
    return abra.stamp(abra.provider(c))


def validate_model(recipe, profile):
    for name in recipe.order:
        tools = adapter(name)[2] == "dind"
        model = abra.entry(profile, tools=tools)
        require(
            (model["contextWindow"], model["maxTokens"])
            == ((320000, 65536) if tools else (400000, 262144))
        )
        require(
            all(
                model["samplingParams"][key] == v
                for key, v in recipe.config["sampling_params"].items()
            )
        )


def local(recipe, selected):
    def check_models():
        for model in selected:
            validate_model(recipe, recipe.config | model)

    result = {}
    result["uv"] = shutil.which("uv") is not None
    for name, fn in (
        (".private/config.yaml", config.load),
        ("eval_pre_session", platform.session),
        ("build", lambda: build(recipe)),
        ("model", check_models),
    ):
        try:
            fn()
        except Exception:
            result[name] = False
        else:
            result[name] = True
    if recipe.needs_judge:
        try:
            judge(recipe.config["judge"])
        except Exception:
            result["judge"] = False
        else:
            result["judge"] = True
    return result


def judge(cfg):
    p = abra.provider(cfg)
    require(
        sha(p["baseUrl"].encode()) == cfg["endpoint_sha256"]
        and [m["id"] for m in p["models"]] == [cfg["model"]]
    )
    return route(cfg)


def online(recipe, c, own):
    require(route(c) == c["route"])
    if recipe.needs_judge:
        require(judge(recipe.config["judge"]) == c["judge_route"])
    return dict(environment(recipe, c, own), allocated_slots=c["slots"])


def environment(recipe, c, own):
    """Check the active user and locked references without registry access."""
    abra.preflight(c)
    math = {}
    if {"arxivmath", "apex"}.intersection(recipe.order):
        from general_rollout.grading.matharena import grade_batch

        try:
            grade_batch([])
        except Exception:
            raise SetupError(
                "本地数学判分环境不可用，请执行 uv run rollout setup"
            ) from None
        math["local_math"] = "ready"
    refs = images(recipe)
    other = [r for r in inventory.scan() if r["runId"] not in own]
    return dict(
        **math, locked_images=len(refs), outside_active=len(other), at=abra.now()
    )
