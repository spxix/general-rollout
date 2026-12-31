"""One immutable evaluation per run directory, with an explicit resume path."""

import re

from general_rollout.abra import abra, checks
from general_rollout.abra.abra import require
from general_rollout.benchmarks import adapter
from general_rollout.data.fetch import Fetch
from general_rollout.data.recipe import Recipe
from general_rollout.paths import BASE, RUNS, SetupError, secure

from . import controller, decisions, ledger, prepare, reconcile
from .files import encoded, freeze, read, sha, write


def directory(name):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,95}", name):
        raise SetupError("运行名只允许字母、数字、下划线与短横线")
    return RUNS / name


def metrics(order):
    return {n: getattr(adapter(n)[0], "metrics", {"score": (0, 1)}) for n in order}


def signature(recipe):
    return sha(encoded([recipe.config, recipe.inventory, checks.build(recipe)]))


def config(recipe, alias, slots):
    p = recipe.config
    limits = p["limits"]
    if not 1 <= slots <= limits["slots"]:
        raise SetupError("作答并发必须在配方范围内")
    profile = checks.profile(alias)
    options = {
        k: p[k]
        for k in (
            "commit",
            "harness",
            "single_turn_context_window",
            "single_turn_max_tokens",
            "thinking_level",
            "sampling_params",
            "solve_timeout_sec",
        )
    }
    c = dict(
        **profile,
        **options,
        recipe=recipe.name,
        protocol_sha256=signature(recipe),
        image=checks.build(recipe)["image"],
        build_sha256=p["reuse_build_sha256"],
        route=checks.route(profile),
        slots=slots,
        verification_slots=limits["verification_slots"],
        service_slots=min(slots + limits["judge_workers"], limits["service_slots"]),
        sandbox_slots=min(
            slots + limits["verification_slots"], limits["sandbox_slots"]
        ),
        grading_workers=16,
        judge_workers=limits["judge_workers"],
        busy_judge_workers=limits["judge_workers"],
        min_batch=1,
        max_batch=4,
        merge_seconds=0,
        scoring=dict(require_complete=True),
        isolation_mode="sample",
        require_trajectory=True,
        trajectory_storage="agenticfs",
        direct_dispatch=True,
        independent_tool_runs=True,
    )
    if recipe.needs_judge:
        c["judge_route"] = checks.judge(p["judge"])
    for name in recipe.order:
        tools = adapter(name)[2] == "dind"
        model = abra.entry(c, {}, name, tools=tools)
        require(
            (model["contextWindow"], model["maxTokens"])
            == ((320000, 65536) if tools else (400000, 262144))
        )
        require(model["samplingParams"] == p["sampling_params"])
    c["revision"] = abra.cli("profile", "--json")["revision"]
    return c


def initialize(root, recipe, request, offline):
    idx = recipe.prepare(Fetch(offline=offline))
    schedule = recipe.schedule(idx)
    c = config(recipe, request["model"], request["slots"])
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


def execute(root, request=None, offline=False):
    with ledger.locked(secure(root)):
        if request is not None:
            if (root / "request.json").exists():
                raise SetupError("运行名已存在，请使用 resume")
            freeze(root / "request.json", dict(request, offline_data=offline))
        request = read(root / "request.json")
        recipe = Recipe(request["recipe"], request["datasets"])
        if (root / "retirement.json").exists():
            raise SetupError("运行已核销，请使用 report")
        if not (root / "manifest.sha256").exists():
            initialize(root, recipe, request, request["offline_data"])
        c = read(root / "config.json")
        require(
            signature(recipe) == c["protocol_sha256"] and c["slots"] == request["slots"]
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
            preflight = checks.online(
                recipe, c, controller.receipts(root), provision=True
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
    )
    return dict(
        name=root.name,
        recipe=request["recipe"],
        model=request["model"],
        prepared=(root / "manifest.sha256").exists(),
        certified=(root / "decisions.sha256").exists(),
        retired=(root / "retirement.json").exists(),
        paused=(root / "pause-controller").exists(),
        **{k: state[k] for k in fields if k in state},
    )
