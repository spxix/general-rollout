"""Read-only checks. No probe runs and no registry mutations."""

import base64
import re
import shlex
import shutil
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor

from general_rollout import config
from general_rollout.benchmarks import adapter
from general_rollout.engine import inventory
from general_rollout.engine.files import encoded, read, sha
from general_rollout.paths import SetupError

from . import abra, analysis_host, platform, registry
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


def verify_image(ref):
    if not ref.startswith(REGISTRY + "/"):
        raise SetupError("镜像仓库不匹配")
    user, password = registry.credential()
    token = base64.b64encode(f"{user}:{password}".encode()).decode()
    with tempfile.TemporaryFile(dir="/dev/shm") as auth:
        auth.write(encoded({"auths": {REGISTRY: {"auth": token}}}))
        auth.seek(0)
        p = subprocess.run(
            [
                "skopeo",
                "inspect",
                "--authfile",
                f"/proc/self/fd/{auth.fileno()}",
                "--raw",
                "docker://" + ref,
            ],
            pass_fds=(auth.fileno(),),
            capture_output=True,
            timeout=90,
        )
    if p.returncode or "sha256:" + sha(p.stdout) != ref.split("@")[1]:
        raise SetupError("无法核验镜像 " + ref + "，请检查只读仓库权限和网络")


def identity():
    account = config.load()["abra"]
    identity = {k: account.get(k) for k in ("owner", "email")}
    if not all(identity.values()):
        identity = config.check_identity(platform.identity())
    identity = dict(
        owner=identity["owner"],
        tenant=config.required(account, "tenant"),
        email=identity["email"],
    )
    identity["analysis"] = config.analysis()
    analysis_host.sessions(identity)
    return identity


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
    tools = ["abra", "ssh", "uv"]
    try:
        if registry.settings() is None:
            tools.append("skopeo")
        registry.credential()
        result["registry"] = True
    except Exception:
        result["registry"] = False
    for tool in tools:
        result[tool] = shutil.which(tool) is not None
    for name, fn in (
        (".private/config.yaml", config.load),
        (
            "analysis",
            lambda: (
                config.analysis(),
                config.required(config.load()["analysis"], "password"),
            ),
        ),
        ("eval_pre_session", platform.session),
        ("build", lambda: build(recipe)),
        ("tenant", lambda: config.required(config.load()["abra"], "tenant")),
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


def online(recipe, c, own, *, provision=False):
    require(route(c) == c["route"])
    if recipe.needs_judge:
        require(judge(recipe.config["judge"]) == c["judge_route"])
    return dict(
        environment(recipe, c, own, provision=provision), allocated_slots=c["slots"]
    )


def environment(recipe, c, own, *, provision):
    """Inspect shared infrastructure without choosing a model or reserving slots."""
    analysis_host.configure(c)
    abra.preflight(c)
    analysis_host.ssh(
        "test -r "
        + shlex.quote(analysis_host.sessions(c))
        + " && python3 -c 'import sys;assert sys.version_info>=(3,11)'"
    )
    math = {}
    if {"arxivmath", "apex"}.intersection(recipe.order):
        from general_rollout.grading.install_math import ensure

        math["analysis_math"] = ensure(provision=provision)
    refs = image_inventory(recipe, verify=True)
    other = [r for r in inventory.scan() if r["runId"] not in own]
    return dict(
        **math,
        images=len(refs),
        outside_active=len(other),
        at=abra.now(),
    )


def image_inventory(recipe, *, verify, standalone=False):
    refs = images(recipe)
    if verify and (instance := registry.settings()):
        registry.verify(refs, instance, standalone=standalone)
    elif verify:
        with ThreadPoolExecutor(max_workers=4) as workers:
            list(workers.map(verify_image, refs))
    return refs
