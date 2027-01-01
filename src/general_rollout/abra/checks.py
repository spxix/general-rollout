"""Read-only checks. No probe runs and no registry mutations."""

import json
import re
import subprocess

from general_rollout.benchmarks import adapter
from general_rollout.engine import inventory
from general_rollout.engine.files import sha
from general_rollout.paths import SetupError

from . import abra, agenticfs, registry
from .abra import require
from .service import judge_config

REGISTRY = registry.REGISTRY


def build(recipe):
    repo = recipe.config["repo"]
    if repo not in ("abranext", "abralite") or repo not in recipe.protocol["builds"]:
        raise SetupError("--repo 在指定配方中没有已验证的构建")
    path = recipe.folder / "builds" / f"{repo}.json"
    if not path.is_file():
        raise SetupError("缺少所选 Harness 的构建凭证")
    raw = path.read_bytes()
    if sha(raw) != recipe.protocol["builds"][repo]:
        raise SetupError("Harness 构建凭证与配方摘要不符")
    b = json.loads(raw)
    require(
        "compact_threshold" not in b
        and b["repo"] == repo
        and re.fullmatch("[0-9a-f]{40}", b["commit"])
        and b["answer_verified"] is True
        and b["platform"] == "linux/amd64"
        and registry.split(b["image"])[0] == f"spx-sandbox/{repo}"
        and all(b[k] for k in ("run", "session", "task"))
    )
    if repo == "abralite":
        measured = abra.lite_limits(b, True)
    else:
        require("lite_defaults" not in b)
        measured = b.get("tool_limits")
        if not isinstance(measured, dict):
            raise SetupError("AbraNext 构建凭证缺少工具题预算")
        abra.checked_limits(measured)
    if measured != abra.limits(recipe.protocol, True):
        raise SetupError("Harness 构建凭证中的工具题预算与配方不符")
    return b


def tool_images(recipe):
    """Keep all source bindings until the synchronization queue groups by digest."""
    for name in recipe.order:
        mod, lock, backend = adapter(name)
        if backend != "dind":
            if not hasattr(mod, "verification_env"):
                continue
            image = lock.get("verifier_image") or lock.get("image")
            if not image:
                raise SetupError("缺少独立验证镜像")
            pins = [(image, image.get("source"))]
        elif "runtime_images" in lock:
            pins = [(pin, pin.get("source")) for pin in lock["runtime_images"]]
        elif lock.get("calibrated_only") or lock.get("repository"):
            pins = (
                (lock.get("compact", {}).get(key, case)["image"], case.get("source"))
                for key, case in lock["cases"].items()
            )
        elif hasattr(mod, "image"):
            pins = (
                (mod.image(lock, cid), row.get("source"))
                for cid, row in lock["cases"].items()
            )
        else:
            pins = [(lock["image"], lock["image"].get("source"))]
        for image, source in pins:
            ref = f"{REGISTRY}/{image['repo']}@{image['digest']}"
            registry.split(ref)
            yield source, ref


def images(recipe):
    return sorted({build(recipe)["image"], *(ref for _, ref in tool_images(recipe))})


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
            )
        )
    )
    if "image" in profile:
        require(profile["image"] == build_lock["image"])
    for tools in {adapter(name)[2] == "dind" for name in recipe.order}:
        model = abra.entry(profile, tools=tools)
        expected = abra.limits(recipe.protocol, tools)
        require(abra.limits(profile, tools) == expected)
        if abra.harness(profile) == "abralite":
            installed = abra.lite_limits(profile, tools)
            require(installed == expected)
            model = installed | model
        require(all(model[k] == expected[k] for k in ("contextWindow", "maxTokens")))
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


def tools():
    result = {}
    for command, flag in (
        ("git", "--version"),
        ("uv", "--version"),
        ("ssh", "-V"),
        ("abra", "--help"),
    ):
        try:
            proc = subprocess.run(
                [command, flag],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=10,
            )
            result[command] = proc.returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            result[command] = False
    return result


def judge(lock):
    return route(judge_config(lock))


def online(recipe, c, own):
    require(route(c) == c["route"])
    if recipe.needs_judge:
        require(judge(recipe.config["judge"]) == c["judge_route"])
    abra.preflight(c)
    return dict(
        environment(recipe, own),
        locked_images=len(images(recipe)),
        allocated_slots=c["slots"],
    )


def environment(recipe, own):
    """Read-only platform and grading checks shared by setup and run."""
    runtime = {}
    agenticfs.sessions()
    checks = dict.fromkeys(
        getattr(adapter(n)[0], "check_runtime", None) for n in recipe.order
    )
    for check in checks:
        if check is not None:
            runtime.update(check())
    other = [r for r in inventory.scan() if r["runId"] not in own]
    return dict(
        **runtime,
        agenticfs="ready",
        outside_active=len(other),
        at=abra.now(),
    )
