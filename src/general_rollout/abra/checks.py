"""Read-only checks. No probe runs and no registry mutations."""

import json
import re
import shlex
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor

from general_rollout.benchmarks import adapter
from general_rollout.engine import inventory
from general_rollout.engine.files import encoded, read, sha
from general_rollout.paths import PRIVATE, SetupError

from . import abra, analysis_host, platform, registry
from .abra import require
from .service import private_text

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
    p = subprocess.run(
        [
            "skopeo",
            "inspect",
            "--authfile",
            str(PRIVATE / "registry.json"),
            "--raw",
            "docker://" + ref,
        ],
        capture_output=True,
        timeout=90,
    )
    if p.returncode or "sha256:" + sha(p.stdout) != ref.split("@")[1]:
        raise SetupError("无法核验镜像 " + ref + "，请检查只读仓库权限和网络")


def profile(alias):
    env = json.loads(private_text(PRIVATE / "environment.json"))
    if alias not in env["models"]:
        raise SetupError("模型别名未登记")
    model = env["models"][alias]
    require(
        set(model) == {"service", "model", "quota"}
        and all(type(x) is str and x for x in model.values())
    )
    host = env["analysis"]
    require(set(host) == {"host", "host_key", "user", "mount"})
    identity = {k: env[k] for k in ("owner", "tenant", "email", "analysis")}
    analysis_host.sessions(identity)
    return dict(**identity, **model)


def route(c):
    # Hash only the public request profile. Credentials may rotate independently.
    def stamp(sandbox):
        p = abra.provider(c, sandbox=sandbox)
        return sha(encoded({k: v for k, v in p.items() if k != "apiKey"}))

    return dict(host=stamp(False), sandbox=stamp(True))


def local(recipe, alias):
    result = {}
    try:
        instance = registry.settings()
        if instance:
            registry.credential()
        else:
            private_text(PRIVATE / "registry.json")
        result["registry"] = True
    except Exception:
        result["registry"] = False
        instance = None
    for tool in ("abra", "ssh", "uv") + (() if instance else ("skopeo",)):
        result[tool] = shutil.which(tool) is not None
    for filename in ("environment.json", "models.json", "analysis-ssh.key"):
        path = PRIVATE / filename
        result[filename] = (
            path.is_file()
            and not path.is_symlink()
            and path.stat().st_mode & 0o777 == 0o600
        )
    for name, fn in (
        ("eval_pre_session", platform.session),
        ("build", lambda: build(recipe)),
        ("model", lambda: route(profile(alias))),
        ("tokenizer", tokenizer),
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


def tokenizer():
    from general_rollout.grading.measure import bundle

    bundle()


def judge(cfg):
    p = abra.provider(cfg)
    require(
        sha(p["baseUrl"].encode()) == cfg["endpoint_sha256"]
        and [m["id"] for m in p["models"]] == [cfg["model"]]
    )
    return route(cfg)


def online(recipe, c, own):
    analysis_host.configure(c)
    private_text(PRIVATE / "analysis-ssh.key")
    tokenizer()
    require(route(c) == c["route"])
    if recipe.needs_judge:
        require(judge(recipe.config["judge"]) == c["judge_route"])
    abra.preflight(c)
    analysis_host.ssh(
        "test -r "
        + shlex.quote(analysis_host.sessions(c))
        + " && python3 -c 'import sys;assert sys.version_info[:2]==(3,11)'"
    )
    if {"arxivmath", "apex"}.intersection(recipe.order):
        from general_rollout.grading.matharena import grade_batch

        grade_batch([])
    refs = image_inventory(recipe, verify=True)
    other = [r for r in inventory.scan() if r["runId"] not in own]
    # --slots is the net capacity allocated to this batch, after accounting for peers.
    return dict(
        images=len(refs),
        outside_active=len(other),
        allocated_slots=c["slots"],
        at=abra.now(),
    )


def image_inventory(recipe, *, verify, standalone=False):
    refs = images(recipe)
    if verify and (instance := registry.settings()):
        registry.verify(refs, instance, standalone=standalone)
    elif verify:
        private_text(PRIVATE / "registry.json")
        with ThreadPoolExecutor(max_workers=4) as workers:
            list(workers.map(verify_image, refs))
    return refs
