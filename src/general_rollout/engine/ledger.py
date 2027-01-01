"""One immutable experiment identity for dispatch, reporting and retirement."""

import fcntl
import os
import re
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from .errors import RolloutError
from .files import freeze, read, sha


@dataclass(frozen=True)
class Sample:
    dataset: str
    case: str
    index: int

    def __post_init__(self):
        if not all(
            re.fullmatch(r"[A-Za-z0-9_][-A-Za-z0-9_.]*", x)
            for x in (self.dataset, self.case)
        ):
            raise ValueError("invalid sample path")
        if type(self.index) is not int or self.index < 1:
            raise ValueError("invalid sample index")

    @property
    def path(self):
        return Path(self.dataset, self.case, f"sample_{self.index}")


@contextmanager
def locked(root):
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(root / "lock", os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def isolation_limits(config):
    window = config.get("isolation_window", 20)
    threshold = config.get("isolation_threshold", 5)
    if not (type(window) is type(threshold) is int and 1 <= threshold <= window):
        raise ValueError("invalid isolation window or threshold")
    return window, threshold


def protocol(root):
    config = read(root / "config.json")
    from .inventory import isolation_mode

    isolation_mode(config)
    isolation_limits(config)
    schedule = read(root / "schedule.json")
    for key in ("isolation_mode", "slots", "verification_slots"):
        config.pop(key, None)
    return dict(config=config, schedule=schedule)


def snapshot(base, files):
    return {
        p.relative_to(base).as_posix(): sha(p.read_bytes()) for p in sorted(set(files))
    }


def sample_counts(schedule, dataset, count):
    """Optional repetitions align with the frozen question order, never with grades."""
    default = schedule["samples_per_case"]
    overrides = schedule.get("sample_counts", {})
    if (
        type(default) is not int
        or default < 1
        or not isinstance(overrides, dict)
        or overrides.keys() - set(schedule["order"])
    ):
        raise RolloutError("invalid_config", "manifest", field="samples_per_case")
    counts = overrides.get(dataset, [default] * count)
    if (
        not isinstance(counts, list)
        or len(counts) != count
        or any(type(n) is not int or n < 1 for n in counts)
    ):
        raise RolloutError("invalid_config", "manifest", field="samples_per_case")
    return counts


def check(root, base, files, cases):
    identity = protocol(root)
    schedule = identity["schedule"]
    order = schedule["order"]
    if not order or len(set(order)) != len(order) or set(order) != set(cases):
        raise ValueError("dataset coverage")
    selection = schedule.get("ids", {})
    if not isinstance(selection, dict) or selection.keys() - cases.keys():
        raise ValueError("select ids by dataset")
    groups = []
    for dataset in order:
        ids = selection.get(dataset, list(cases[dataset]))
        if (
            not isinstance(ids, list)
            or not ids
            or len(set(ids)) != len(ids)
            or set(ids) - cases[dataset].keys()
        ):
            raise ValueError("invalid case selection")
        for cid, n in zip(ids, sample_counts(schedule, dataset, len(ids)), strict=True):
            Sample(dataset, cid, 1)
            groups.append(
                dict(dataset=dataset, case=cid, count=n, inputs=cases[dataset][cid])
            )
    freeze(
        root / "manifest.json",
        dict(**identity, versions=snapshot(base, files), schema=2, cases=groups),
    )

    freeze(root / "manifest.sha256", sha((root / "manifest.json").read_bytes()))


def manifest(root, base, *, archived=False):
    if read(root / "manifest.sha256") != sha((root / "manifest.json").read_bytes()):
        raise RolloutError("protocol_drift", "manifest", field="manifest")
    m = read(root / "manifest.json")
    frozen = dict(
        m,
        config={k: v for k, v in m["config"].items() if k != "isolation_mode"},
    )
    if any(frozen[k] != v for k, v in protocol(root).items()):
        raise RolloutError("protocol_drift", "manifest", field="schedule")
    if (
        not archived
        and snapshot(base, [base / p for p in m["versions"]]) != m["versions"]
    ):
        raise ValueError("runtime changed")
    rows = {}
    if m.get("schema") == 2 and "rows" not in m:
        for group in m["cases"]:
            count = group["count"]
            if type(count) is not int or count < 1:
                raise RolloutError(
                    "invalid_config", "manifest", field="samples_per_case"
                )
            for i in range(1, count + 1):
                sample = Sample(group["dataset"], group["case"], i)
                if sample in rows:
                    raise ValueError("duplicate sample")
                rows[sample] = group["inputs"]
    if not rows:
        raise ValueError("invalid manifest")
    return rows


def record_answer(root, sample, identity, artifacts, termination):
    if not all(identity.get(k) for k in ("run", "session", "task")) or not (
        identity.get("execution") or identity.get("layout") == "session"
    ):
        raise ValueError("incomplete trajectory identity")
    freeze(
        root / sample.path / "answer.json",
        dict(
            sample=vars(sample),
            identity=identity,
            artifacts=artifacts,
            termination=termination,
        ),
    )


def record_score(root, sample, result):
    folder = root / sample.path
    freeze(
        folder / "score.json",
        dict(
            sample=vars(sample),
            answer_sha256=sha((folder / "answer.json").read_bytes()),
            result=result,
        ),
    )


def summary(root, base, metrics, *, rows=None):
    from general_rollout.benchmarks import adapter

    from .groups import aggregate, case_stats
    from .progress import Journal

    groups = {}
    cases = {}
    rows = rows if rows is not None else manifest(root, base)
    journal = Journal(root, read(root / "config.json"), readonly=True)
    missing = []
    from .decisions import effective

    final = effective(root, rows)
    recorded = Counter()
    isolated = journal.quarantine
    if not isolated.issubset(rows):
        raise ValueError("invalid quarantine membership")
    for sample, meta in rows.items():
        group = groups.setdefault(
            sample.dataset,
            dict(
                planned=0,
                scored=0,
                quarantined=0,
                backend=meta.get("backend"),
                labels=Counter(),
                totals=Counter(),
            ),
        )
        group["planned"] += 1
        group["quarantined"] += int(sample in isolated)
        values = cases.setdefault(sample.dataset, {}).setdefault(sample.case, [])
        values.append(None)
        folder = root / sample.path
        result = None
        if (folder / "score.json").exists():
            recorded[sample.dataset] += 1
            if sample not in journal.scores:
                missing.append((folder / "score.json", sample))
            score = read(folder / "score.json")
            answer = folder / "answer.json"
            if (
                score["sample"] != vars(sample)
                or read(answer)["sample"] != vars(sample)
                or score["answer_sha256"] != sha(answer.read_bytes())
            ):
                raise ValueError("score provenance mismatch")
            result = score["result"]
        if final is not None:
            result = final[sample]["result"]
        if result is None:
            continue
        for key, allowed in metrics[sample.dataset].items():
            if allowed is None:
                # A continuous metric needs the adapter's scoring evidence for validation.
                if not adapter(sample.dataset)[0].valid_metric(key, result):
                    raise ValueError("invalid continuous metric")
            elif type(result[key]) is not int or result[key] not in allowed:
                raise ValueError("invalid metric")
            group["totals"][key] += result[key]
        values[-1] = result
        group["labels"][result["label"]] += 1
        group["scored"] += 1
    journal.recover_scores(missing)
    for name, g in groups.items():
        if (
            journal.count[name] != recorded[name]
            or journal.isolated[name] != g["quarantined"]
        ):
            raise ValueError("settlement mismatch")
        if any(len(v) > 1 for v in cases[name].values()):

            def passed(r):
                return r["score"] == 1

            if metrics[name].get("score") and min(metrics[name]["score"]) < 0:
                passed = adapter(name)[0].passed
            g["sampling"] = aggregate(
                {
                    cid: case_stats(v, metrics[name], passed)
                    for cid, v in cases[name].items()
                },
                metrics[name],
            )
        g["pending"] = g["planned"] - g["scored"]
        if final is not None:
            g["audited_pending"] = g["pending"]
            g["original_regular"] = recorded[name]
        g["percent"] = (
            {k: 100 * v / g["planned"] for k, v in g["totals"].items()}
            if not g["pending"]
            else None
        )
    return dict(
        groups=groups,
        isolation={b: journal.stats(b) for b in groups},
        quarantined=len(isolated),
        scored_all=all(not g["pending"] for g in groups.values()),
    )


def require_scored(root, base, metrics):
    if not summary(root, base, metrics)["scored_all"]:
        raise ValueError("unsettled planned samples")
