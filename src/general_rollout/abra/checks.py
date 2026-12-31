"""Read-only checks. No probe runs and no registry mutations."""

import json
import re
import shutil

from general_rollout import config
from general_rollout.benchmarks import adapter
from general_rollout.engine import inventory
from general_rollout.engine.files import sha
from general_rollout.paths import SetupError

from . import abra, analysis_host, platform, registry
from .abra import require

REGISTRY = registry.REGISTRY


def build(recipe):
    repo = recipe.config["repo"]
    if repo not in ("abranext", "abralite") or repo not in recipe.protocol["builds"]:
        raise SetupError("配方没有该 repo 的已验证构建")
    path = recipe.folder / "builds" / f"{repo}.json"
    raw = path.read_bytes()
    if sha(raw) != recipe.protocol["builds"][repo]:
        raise SetupError("Harness 构建凭证与配方摘要不符")
    b = json.loads(raw)
    require(
        b["repo"] == repo
        and re.fullmatch("[0-9a-f]{40}", b["commit"])
        and b["answer_verified"] is True
        and b["platform"] == "linux/amd64"
        and registry.split(b["image"])[0] == f"spx-sandbox/{repo}"
        and all(b[k] for k in ("run", "session", "task"))
    )
    if repo == "abralite":
        abra.lite_limits(b, True)
    else:
        require("lite_defaults" not in b)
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
    return dict(owner=who["id"], email=who["email"], **analysis_host.resolve(who["id"]))


def route(c):
    return abra.stamp(abra.provider(c))


def validate_model(recipe, profile):
    build_lock = build(recipe)
    require(
        all(
            profile.get(k) == build_lock.get(k)
            for k in (
                "repo",
                "commit",
                "lite_defaults",
                "lite_settings",
                "compact_threshold",
            )
        )
    )
    if "image" in profile:
        require(profile["image"] == build_lock["image"])
    for tools in {adapter(name)[2] == "dind" for name in recipe.order}:
        model = abra.entry(profile, tools=tools)
        if abra.harness(profile) == "abralite":
            limits = abra.lite_limits(profile, tools)
            if tools:
                require(
                    all(
                        k not in model or model[k] == limits[k]
                        for k in ("contextWindow", "maxTokens")
                    )
                )
            model = limits | model
        require(model["maxTokens"] == (65536 if tools else 262144))
        require(
            model["contextWindow"]
            == (
                build_lock.get("lite_defaults", {}).get("contextWindow", 320000)
                if tools
                else 400000
            )
        )
        if (
            not tools
            and set(recipe.protocol["image_inputs"]).intersection(recipe.order)
            and "input" in model
        ):
            require(isinstance(model["input"], list) and "image" in model["input"])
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
    for command in ("uv", "ssh"):
        result[command] = shutil.which(command) is not None
    for name, fn in (
        (".private/config.yaml", config.load),
        ("eval_pre_session", platform.session),
        ("analysis", analysis_host.settings),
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
        **math,
        agenticfs="ready",
        locked_images=len(refs),
        outside_active=len(other),
        at=abra.now(),
    )
