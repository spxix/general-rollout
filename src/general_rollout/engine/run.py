"""One immutable evaluation per run directory, with an explicit resume path."""

import re

from general_rollout.abra import abra, checks
from general_rollout.abra.abra import require
from general_rollout.abra.service import judge_config
from general_rollout.benchmarks import adapter
from general_rollout.data.fetch import Fetch
from general_rollout.data.recipe import Recipe
from general_rollout.paths import BASE, RUNS, SetupError, secure

from . import allocation, controller, decisions, ledger, prepare, reconcile
from .files import encoded, freeze, read, sha, write


def directory(name):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,95}", name):
        raise SetupError("评测名称只允许字母、数字、下划线与短横线")
    return RUNS / name


def metrics(order):
    return {n: getattr(adapter(n)[0], "metrics", {"score": (0, 1)}) for n in order}


def signature(recipe):
    return sha(encoded([recipe.protocol, recipe.inventory]))


def concurrency(recipe, slots, judge_slots, verification_slots):
    needs = {
        "slots": True,
        "judge_slots": recipe.needs_judge,
        "verification_slots": recipe.needs_verification,
    }
    values = dict(
        slots=slots, judge_slots=judge_slots, verification_slots=verification_slots
    )
    missing = [
        "--" + k.replace("_", "-")
        for k, needed in needs.items()
        if needed and values[k] is None
    ]
    if missing:
        raise SetupError("所选基准还需指定 " + "、".join(missing))
    for k, v in values.items():
        if v is not None and (type(v) is not int or v < 1):
            raise SetupError("--" + k.replace("_", "-") + " 必须是正整数")
    return {k: values[k] if needed else None for k, needed in needs.items()}


def config(recipe, request):
    p = recipe.config
    service = request["provider"]
    slots = concurrency(
        recipe, request["slots"], request["judge_slots"], request["verification_slots"]
    )
    profile = dict(service=service, model=request["model"], quota=service)
    options = {
        k: p[k]
        for k in (
            "commit",
            "repo",
            "lite_defaults",
            "lite_settings",
            "tool_limits",
            "dind",
            "single_turn_context_window",
            "single_turn_max_tokens",
            "thinking_level",
            "sampling_params",
            "solve_timeout_sec",
        )
        if k in p
    }
    c = dict(
        **profile,
        **options,
        recipe=recipe.name,
        protocol_sha256=signature(recipe),
        image=checks.build(recipe)["image"],
        build_sha256=p["builds"][p["repo"]],
        route=checks.route(profile),
        **slots,
        request_sha256=sha(encoded(request)),
        scoring=dict(require_complete=True),
        isolation_mode="sample",
        require_trajectory=True,
        trajectory_storage="agenticfs",
        direct_dispatch=True,
    )
    if recipe.needs_judge:
        c["judge_route"] = checks.judge(p["judge"])
    try:
        checks.validate_model(recipe, c)
    except (TypeError, ValueError, KeyError):
        raise SetupError("所选模型的能力或运行参数与评测配方不匹配") from None
    c["revision"] = abra.cli("profile", "--json")["revision"]
    return c


def initialize(root, recipe, c, offline):
    idx = recipe.prepare(Fetch(offline=offline))
    schedule = recipe.schedule(idx)
    if recipe.needs_judge:
        schedule["judge"] = judge_config(recipe.config["judge"])
    c["index_sha256"] = sha(encoded(idx))
    freeze(root / "config.json", c)
    freeze(root / "schedule.json", schedule)
    cases = prepare.prepare(root)
    proof = recipe.verify(cases, schedule)
    freeze(root / "alignment.json", proof)
    ledger.check(root, BASE, prepare.dependencies(), cases)


def ready_for_review(root, rows):
    """Only a fully settled batch can bypass dispatch and its runtime checks."""
    from .progress import Journal

    if not (root / "status.json").exists():
        return False
    state = read(root / "status.json")
    if (
        state.get("scored") != len(rows)
        or any(state["reserved"].values())
        or state["unknown"]
        or state["holds"]
        or state["quarantined"]
    ):
        return False
    journal = Journal(root, read(root / "config.json"), readonly=True)
    if journal.quarantine or journal.scores.keys() != rows.keys():
        return False
    records = controller.receipts(root)
    active = controller.owners(root, records, rows)
    return all(
        (root / "runs" / rid / "settled.json").exists() for rid in records
    ) and all(
        ("answer", sample) in active and (root / sample.path / "score.json").is_file()
        for sample in rows
    )


def execute(root, request=None, recipe=None):
    if (root / "retirement.json").exists():
        raise SetupError("评测已核销，请使用 report")
    if request is not None:
        if (root / "request.json").exists():
            raise SetupError("评测名称已存在，请使用 resume")
        # Reject an invalid selection before reserving the evaluation name.
        prepared = config(recipe, request)
    with ledger.locked(secure(root)):
        if request is not None:
            if (root / "request.json").exists():
                raise SetupError("评测名称已存在，请使用 resume")
            freeze(root / "request.json", request)
        else:
            request = read(root / "request.json")
            recipe = Recipe(
                request["recipe"],
                request["datasets"],
                repo=request["repo"],
                commit=request["commit"],
            )
            prepared = None
        if not (root / "manifest.sha256").exists():
            if prepared is None:
                prepared = config(recipe, request)
            initialize(root, recipe, prepared, request["offline_data"])
        c = read(root / "config.json")
        require(
            c["request_sha256"] == sha(encoded(request))
            and signature(recipe) == c["protocol_sha256"]
            and c["service"] == request["provider"]
            and all(
                c[k] == request[k]
                for k in (
                    "slots",
                    "judge_slots",
                    "verification_slots",
                    "model",
                    "recipe",
                    "repo",
                    "commit",
                )
            )
            and c["build_sha256"] == recipe.config["builds"][c["repo"]]
            and c["image"] == checks.build(recipe)["image"]
        )
        rows = ledger.manifest(root, BASE, archived=True)
        require(
            len(rows) == recipe.count
            and read(root / "schedule.json")["order"] == recipe.order
        )
        if (root / "pause-controller").exists():
            return status(root)
        if not (root / "decisions.json").exists() and not ready_for_review(root, rows):
            # No version change may launch model calls against a frozen batch.
            ledger.manifest(root, BASE)
            if prepared is None:
                checks.validate_model(recipe, c)
            if recipe.needs_judge:
                require(
                    read(root / "schedule.json")["judge"]
                    == judge_config(recipe.config["judge"])
                )
            preflight = checks.online(
                recipe,
                c | allocation.current(root, c),
                controller.receipts(root),
            )
            write(root / "preflight.json", encoded(preflight), replace=True)
            controller.run(root)
            if (root / "pause-controller").exists():
                return status(root)
        else:
            abra.preflight(c)
        if not (root / "decisions.sha256").exists():
            decisions.assess(root, root / "checks")
        from general_rollout.reporting.report import generate

        generate(root)
        reconcile.retire(root, metrics(recipe.order))
        return status(root)


def status(root):
    request = read(root / "request.json")
    state = read(root / "status.json") if (root / "status.json").exists() else {}
    c = read(root / "config.json") if (root / "config.json").exists() else request
    fields = (
        "at",
        "planned",
        "scored",
        "reserved",
        "quarantined",
        "unknown",
        "quota_paused",
        "judge_paused",
        "holds",
        "idle_reason",
        "free",
        "dispatchable",
        "reserved_by_dataset",
        "applied_capacity",
    )
    return dict(
        name=root.name,
        recipe=request["recipe"],
        provider=c["service"] if "service" in c else request["provider"],
        model=c["model"],
        repo=abra.recorded_repo(c),
        commit=c["commit"],
        **(
            {"target_capacity": allocation.current(root, c)}
            if (root / "scaling").exists()
            else {}
        ),
        prepared=(root / "manifest.sha256").exists(),
        certified=(root / "decisions.sha256").exists(),
        retired=(root / "retirement.json").exists(),
        paused=(root / "pause-controller").exists(),
        **{k: state[k] for k in fields if k in state},
    )
