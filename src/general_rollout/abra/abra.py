"""One platform request. The controller owns reservations and never logs payloads."""

import datetime
import json
import re
import subprocess
import tempfile
import uuid

from general_rollout.abra.service import (
    DIGEST_HEADER,
    is_gateway,
)
from general_rollout.abra.service import (
    provider as provider,
)
from general_rollout.engine.dispatch import external_runs
from general_rollout.engine.errors import RolloutError
from general_rollout.engine.files import encoded, freeze, read, sha
from general_rollout.engine.quota import exhausted, payment_required

from . import platform

OFFLINE = "http://127.0.0.1:1/v1"
RESOURCE_LIMITS = {
    "cpuMillis": (250, 16000),
    "memoryMiB": (256, 65536),
    "ephemeralStorageGiB": (15, 256),
}


def now():
    return datetime.datetime.now(datetime.UTC).isoformat()


def require(ok):
    if not ok:
        raise ValueError("platform request or evidence mismatch")


def cli(*args):
    if args == ("list", "--all"):
        return platform.inventory()
    if len(args) == 3 and args[0] == "status" and args[2] == "--json":
        return platform.get(platform.run_path(args[1]))
    if len(args) == 4 and args[:2] == ("profile", "--run") and args[3] == "--json":
        return platform.get(platform.run_path(args[2]) + "/template")
    p = subprocess.run(
        ["abra", *args], stdin=subprocess.DEVNULL, capture_output=True, timeout=120
    )
    require(p.returncode == 0)
    return json.loads(p.stdout)


def preflight(config):
    profile = cli("profile", "--json")
    require(not profile.get("startupEnv"))
    if config is not None:
        require(profile["revision"] == config["revision"])
    return {k: dict.fromkeys(profile["agentConfig"][k]) for k in ("env", "secretEnv")}


def agentic(spec):
    return bool(
        spec.get("tools", True) or spec.get("guest") or spec.get("enable_subagent")
    )


LITE_SWITCHES = {
    "compaction": "ABRA_COMPACTION_ENABLED",
    "microcompact": "ABRA_MICROCOMPACT_ENABLED",
    "warm_cache": "ABRA_COMPACT_WARM_CACHE",
    "spill": "ABRA_TOOL_SPILL_ENABLED",
    "fallback": "ABRA_COMPACT_FALLBACK",
    "memory": "ABRA_MEMORY_ENABLED",
    "time_guard": "ABRA_TIME_GUARD",
}


def harness(c):
    repo = c["repo"]
    require(repo in ("abranext", "abralite"))
    if repo == "abranext":
        require("lite_settings" not in c and "lite_defaults" not in c)
    return repo


def recorded_repo(c):
    """Sealed v2 records used the key harness before explicit repo selection."""
    return c["repo"] if "repo" in c else c["harness"]


def lite_settings(c, tools):
    opts = dict(c.get("lite_settings", {}))
    for old, key in (
        ("single_turn_context_window", "contextWindow"),
        ("single_turn_max_tokens", "maxTokens"),
    ):
        if old in c and not tools:
            require(key not in opts)
            opts[key] = c[old]
    for k, v in opts.items():
        if k in LITE_SWITCHES:
            require(type(v) is bool)
        else:
            require(
                k in ("contextWindow", "maxTokens", "reserveTokens")
                and type(v) is int
                and v > 0
            )
    return opts


def checked_limits(spec):
    require(
        set(spec) == {"contextWindow", "maxTokens", "reserveTokens"}
        and all(type(v) is int and v > 0 for v in spec.values())
        and spec["reserveTokens"] < spec["contextWindow"]
        and spec["maxTokens"] <= spec["contextWindow"]
    )
    return spec


def limits(c, tools):
    """The recipe defines one effective budget for either Harness."""
    spec = c["tool_limits"]
    if not tools:
        spec = dict(
            spec,
            contextWindow=c["single_turn_context_window"],
            maxTokens=c["single_turn_max_tokens"],
        )
    return checked_limits(spec)


def lite_limits(c, tools):
    base = checked_limits(c["lite_defaults"])
    opts = lite_settings(c, tools)
    return checked_limits({k: opts.get(k, v) for k, v in base.items()})


def target(c):
    return (
        dict(repo="abralite")
        if harness(c) == "abralite"
        else dict(repo="abranext", buildFlags={"disable-dag-filter": True})
    )


def stamp(native):
    # Only a digest is recorded. Credentials can rotate without changing a run.
    return sha(
        encoded({k: v for k, v in native.items() if k not in ("apiKey", "headers")})
    )


def entry(c, *, tools, native=None):
    (model,) = (provider(c) if native is None else native)["models"]
    if harness(c) == "abralite":
        opts = lite_settings(c, tools)
        model = dict(model)
        for key in ("contextWindow", "maxTokens"):
            model.pop(key, None)
            if key in opts:
                model[key] = opts[key]
    else:
        budget = limits(c, tools)
        model = dict(
            model, contextWindow=budget["contextWindow"], maxTokens=budget["maxTokens"]
        )
    level = c["thinking_level"]
    require(model.get("thinkingLevelMap", {}).get(level))
    sampling = {**model.get("samplingParams", {}), **c["sampling_params"]}
    require(
        not sampling.keys()
        & {
            "messages",
            "tools",
            "model",
            "stream",
            "max_tokens",
            "max_completion_tokens",
            "reasoning_effort",
            "reasoning",
        }
    )
    if sampling:
        model["samplingParams"] = sampling
    return model


def dind(c, dataset):
    """Resolve complete native settings, without modifying the shared recipe."""
    plan = c["dind"]
    override = plan.get("overrides", {}).get(dataset, {})
    return {
        key: plan[key] | override.get(key, {})
        for key in ("outer_sandbox", "inner_container")
    }


def validate_dind(plan, datasets):
    def check(valid):
        if not valid:
            raise RolloutError("invalid_config", "preflight", field="dind")

    sections = {
        "outer_sandbox": set(RESOURCE_LIMITS),
        "inner_container": {"cpu", "memory_mib"},
    }
    check(
        isinstance(plan, dict)
        and sections.keys() <= plan.keys() <= sections.keys() | {"overrides"}
    )
    overrides = plan.get("overrides", {})
    check(isinstance(overrides, dict) and overrides.keys() <= datasets)
    for part in [plan, *overrides.values()]:
        check(
            isinstance(part, dict)
            and part
            and (part is plan or part.keys() <= sections.keys())
        )
        for key, names in sections.items():
            if key not in part:
                continue
            spec = part[key]
            check(
                isinstance(spec, dict)
                and spec
                and spec.keys() <= names
                and (part is not plan or spec.keys() == names)
            )
            for name, value in spec.items():
                check(type(value) is int and value > 0)
                if key == "outer_sandbox":
                    low, high = RESOURCE_LIMITS[name]
                    check(low <= value <= high)
    for name in (None, *overrides):
        config = dind({"dind": plan}, name)
        outer, inner = config["outer_sandbox"], config["inner_container"]
        check(
            inner["cpu"] * 1000 <= outer["cpuMillis"]
            and inner["memory_mib"] <= outer["memoryMiB"]
        )


def payload(c, clear, dataset, backend, inputs, verify=False):
    require(
        re.fullmatch("[a-f0-9]{40}", c["commit"])
        and set(clear) == {"env", "secretEnv"}
        and all(v is None for m in clear.values() for v in m.values())
    )
    require(inputs and (not verify or backend == "dind"))
    sandbox = dind(c, dataset) if backend == "dind" else None
    cases = []
    modes = set()
    durations = []
    for cid, (folder, hashes) in inputs.items():
        files = []
        for name, digest in hashes.items():
            p = folder / name
            require(
                p.parent == folder
                and p.resolve() == p
                and p.is_file()
                and sha(p.read_bytes()) == digest
            )
            files.append(dict(src=str(p), dest=name))
        spec = read(folder / "task_spec.json")
        require(
            spec["execution_env"] == backend
            and spec["mode"] == ("verify" if verify else "solve")
        )
        if sandbox:
            require(spec["limits"] == sandbox["inner_container"])
        modes.add(agentic(spec))
        durations.append(
            spec["timeout_sec"] + spec.get("post_verify", {}).get("timeout_sec", 0)
        )
        cases.append(
            dict(id=cid, query="Use the attached instruction.md.", files=files)
        )
    (tools,) = modes
    lite = harness(c) == "abralite"
    images = any(
        read(folder / "task_spec.json").get("images") for folder, _ in inputs.values()
    )
    if lite:
        require(backend in ("local", "dind") and (backend != "local" or not tools))
    env = dict(
        ABRA_HARNESS_MODE="general",
        ABRA_GENERAL_IMAGE_MODEL=c["model"],
        ABRA_GENERAL_REQUEST_AUDIT="1",
        ABRA_GENERAL_TRACE="0" if verify else "1",
    )
    if verify:
        # The verifier has no model access, including native provider extensions.
        offline = dict(
            baseUrl=OFFLINE,
            api="openai-completions",
            apiKey="unused",
            models=[dict(id=c["model"])],
        )
        env["ABRA_MODELS_JSON"] = json.dumps(
            dict(providers=dict(offline=offline)), separators=(",", ":")
        )
    if lite:
        del env["ABRA_GENERAL_IMAGE_MODEL"]
        opts = lite_settings(c, tools)
        for k, name in LITE_SWITCHES.items():
            if k in opts:
                env[name] = str(int(opts[k]))
        if "reserveTokens" in opts:
            env["ABRA_GENERAL_RESERVE_TOKENS"] = str(opts["reserveTokens"])
    config = dict(agentConfig=clear)
    if backend == "dind":
        config.update(dind=True, resources=sandbox["outer_sandbox"])
    else:
        require(backend == "local")
    timeout = max(2400 if verify else 0, max(durations) + 1200)
    return encoded(
        dict(
            mode="rollout",
            **(
                {}
                if verify
                else {
                    "_selection": dict(
                        tools=tools,
                        images=images,
                        provider=c["service"],
                        model=c["model"],
                    )
                }
            ),
            **target(c),
            sandbox="v2",
            commit=c["commit"],
            concurrency=len(cases),
            samplesPerCase=1,
            episodeTimeoutS=timeout,
            deadlineS=max(27600 if backend == "local" else 0, timeout + 3600),
            cases=cases,
            config=config,
            env=env,
        )
    )


def reserve(root, c, kind, inputs, data):
    rid = str(uuid.uuid4())
    receipt = dict(
        run_id=rid,
        experiment=root.name,
        kind=kind,
        ids=list(inputs),
        inputs=inputs,
        prepared=now(),
        payload_sha256=sha(data),
        **{k: c[k] for k in ("repo", "commit", "image", "revision")},
    )
    if kind == "answer":
        receipt.update(provider=c["service"], model=c["model"])
        url = provider(c)["baseUrl"]
        receipt["endpoint_sha256"] = sha(url.rstrip("/").encode())
        freeze(root / "answer-endpoint.sha256", receipt["endpoint_sha256"])
    freeze(root / "runs" / rid / "receipt.json", receipt)
    return receipt


def authorize(data, c):
    """Attach only the selected native provider, at the in-memory transport boundary."""
    body = json.loads(data)
    require(
        body["repo"] == harness(c)
        and body["commit"] == c["commit"]
        and body.get("buildFlags") == target(c).get("buildFlags")
    )
    selection = body.pop("_selection")
    require(selection["provider"] == c["service"] and selection["model"] == c["model"])
    native = provider(c)
    require(stamp(native) == c["route"])
    model = entry(c, tools=selection["tools"], native=native)
    if selection["images"]:
        if harness(c) == "abralite":
            model.setdefault("input", ["text", "image"])
        if "input" in model:
            require(isinstance(model["input"], list) and "image" in model["input"])
    wire = dict(native, models=[model])
    env = body["env"]
    env["ABRA_MODELS_JSON"] = json.dumps(
        {"providers": {c["service"]: wire}}, separators=(",", ":"), allow_nan=False
    )
    if is_gateway(native["baseUrl"]):
        env["ABRA_SESSION_AFFINITY_HEADER"] = DIGEST_HEADER
    return encoded(body)


def audit_entry(c, model):
    """Wire checks inspect only the protocol's active reasoning level."""
    level = c["thinking_level"]
    return dict(model, thinkingLevelMap={level: model["thinkingLevelMap"][level]})


def send(root, receipt, data, quota):
    rid = receipt["run_id"]
    folder = root / "runs" / rid
    require(
        read(folder / "receipt.json") == receipt
        and sha(data) == receipt["payload_sha256"]
    )
    c = read(root / "config.json")
    require(all(receipt[k] == c[k] for k in ("repo", "commit", "image", "revision")))
    if receipt["kind"] == "answer":
        if quota.paused():
            raise RuntimeError("quota paused")
        data = authorize(data, c)
    with tempfile.TemporaryFile(dir="/dev/shm") as f:
        f.write(data)
        f.seek(0)
        p = subprocess.run(
            ["abra", "submit", rid, f"/proc/self/fd/{f.fileno()}"],
            pass_fds=(f.fileno(),),
            capture_output=True,
            timeout=900,
        )
    if receipt["kind"] == "answer":
        error = p.stderr.decode(errors="replace")
        if exhausted(error):
            quota.stop(rid, "answer")
        elif payment_required(error):
            quota.stop(rid, "http_402_check")
    accepted = p.returncode == 0 and p.stdout.strip() == rid.encode()
    diagnostic = {}
    if not accepted:
        match = re.search(rb"POST api/lab/runs: ([45]\d\d) ([a-z_]{2,48})\b", p.stderr)
        trace = re.search(rb"\btrace ([a-f0-9-]{16,40})\b", p.stderr)
        if match:
            diagnostic.update(http=int(match[1]), code=match[2].decode())
        if trace:
            diagnostic["trace"] = trace[1].decode()
    freeze(
        folder / ("submit-" + uuid.uuid4().hex + ".json"),
        dict(at=now(), accepted=accepted, exit=p.returncode, **diagnostic),
    )
    return accepted


def submit_history(root, rid):
    folder = root / "runs" / rid
    if not folder.exists():
        return []
    return [
        read(p)
        for p in sorted(
            folder.glob("submit-*.json"), key=lambda f: f.stat().st_mtime_ns
        )
    ]


def check_unaccepted(root, c, rid):
    """Verify whether an unaccepted run actually exists on the platform."""
    require(str(uuid.UUID(rid)) == rid)
    folder = root / "runs" / rid
    receipt = read(folder / "receipt.json")
    require(
        receipt["run_id"] == rid
        and receipt["experiment"] == root.name
        and all(receipt[k] == c[k] for k in ("repo", "commit", "image", "revision"))
    )
    try:
        status = cli("status", rid, "--json")
        require(status["runId"] == rid)
        return "exists", status
    except Exception as exc:
        if type(exc).__name__ == "RolloutError" and "http=404" in str(exc):
            require(
                not (folder / "observed.json").exists()
                and not any(h.get("accepted") for h in submit_history(root, rid))
            )
            return "absent", None
        return "error", dict(error=type(exc).__name__)


def reconcile_absent(root, c, rid):
    require(str(uuid.UUID(rid)) == rid)
    folder = root / "runs" / rid
    receipt = read(folder / "receipt.json")
    require(
        receipt["run_id"] == rid
        and receipt["experiment"] == root.name
        and all(receipt[k] == c[k] for k in ("repo", "commit", "image", "revision"))
    )
    require(
        not (folder / "observed.json").exists()
        and not any(read(f)["accepted"] for f in folder.glob("submit-*.json"))
    )
    p = subprocess.run(
        ["abra", "status", rid, "--json"], capture_output=True, timeout=90
    )
    require(
        p.returncode != 0
        and f"GET api/lab/runs/{rid}: 404 not_found".encode() in p.stderr
    )
    from general_rollout.engine.inventory import strict

    if not strict(c):
        return receipt
    runs = cli("list", "--all")
    own = {p.parent.name for p in root.glob("runs/*/receipt.json")}
    require(
        not any(r["runId"] == rid for r in runs)
        and not external_runs(root, own, runs)[1]
    )
    return receipt
