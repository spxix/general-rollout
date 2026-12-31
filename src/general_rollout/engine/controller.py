"""The controller owns reservations. Only workers perform slow transfers and scoring."""

import collections
import json
import time
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from general_rollout.abra import abra
from general_rollout.abra import activity as live
from general_rollout.abra.workspace import MissingMetadata
from general_rollout.benchmarks import adapter
from general_rollout.paths import BASE, SetupError

from . import ledger
from .archive import capture, stop_session, validate
from .archive import inputs as input_folder
from .dispatch import TERMINAL, capacities, dispatch
from .errors import InconclusiveVerifier, RolloutError
from .files import encoded, freeze, read, sha, write
from .grade import grade, quota
from .inventory import Inventory, isolation_mode, strict
from .progress import Merge, Progress
from .quota import EXHAUSTED, QuotaPaused, exhausted, payment_required
from .workers import pools

MAX_UNACCEPTED_RETRIES = 2


def judge_backoff(root, sample, exc):
    # Reference disputes and failures before a teacher delivered an answer
    # are local audit outcomes. Neither signals pressure on the judge.
    from general_rollout.grading.judge import JudgeExhausted, TransportExhausted

    if isinstance(exc, (InconclusiveVerifier, JudgeExhausted)):
        return False
    return isinstance(exc, (TransportExhausted, ConnectionError, TimeoutError)) or (
        type(exc) is RuntimeError and str(exc) == "retryable judge transport failure"
    )


def recover_unaccepted(root, c, rec, data, q, *, max_retries=MAX_UNACCEPTED_RETRIES):
    """Auto-verify an unaccepted submit via platform status; retry 404 up to max_retries under original UUID."""
    rid = rec["run_id"]
    history = abra.submit_history(root, rid)
    if any(h.get("accepted") for h in history):
        return "exists"
    state, info = abra.check_unaccepted(root, c, rid)
    if state == "exists":
        event(root, "submit_verified", run=rid, attempts=len(history))
        return "exists"
    last = history[-1] if history else {}
    if state != "absent":
        return (
            "hold",
            dict(
                at=abra.now(),
                stage="submit",
                run=rid,
                reason="unaccepted_submit_status_error",
                attempts=len(history),
                error=(info or {}).get("error"),
            ),
        )
    if last.get("http") == 413:
        return (
            "hold",
            dict(
                at=abra.now(),
                stage="submit",
                run=rid,
                reason="http_413_payload_too_large",
                attempts=len(history),
                http=413,
                code=last.get("code"),
            ),
        )
    if len(history) > max_retries:
        return (
            "hold",
            dict(
                at=abra.now(),
                stage="submit",
                run=rid,
                reason="unaccepted_submit_exhausted",
                attempts=len(history),
                http=last.get("http"),
                code=last.get("code"),
            ),
        )
    if data is None or (rec["kind"] == "answer" and q.paused()):
        return (
            "hold",
            dict(
                at=abra.now(),
                stage="submit",
                run=rid,
                reason="unaccepted_submit_unrecoverable",
                attempts=len(history),
            ),
        )
    ok = abra.send(root, rec, data, q)
    event(
        root,
        "submit_retry",
        run=rid,
        attempt=len(history) + 1,
        accepted=ok,
    )
    return "accepted" if ok else "retry"


def save(path, value):
    write(path, encoded(value), replace=True)


def event(root, kind, **values):
    with (root / "events.jsonl").open("a") as f:
        f.write(json.dumps(dict(at=abra.now(), kind=kind, **values)) + "\n")


def mode_history(root):
    path = root / "events.jsonl"
    if not path.exists():
        return []
    with path.open() as f:
        return [
            e
            for line in f
            if '"isolation_mode"' in line
            and (e := json.loads(line)).get("kind") == "isolation_mode"
        ]


def activate_mode(root, config):
    history = mode_history(root)
    previous = history[-1]["current"] if history else None
    current = isolation_mode(config)
    if previous != current:
        event(root, "isolation_mode", previous=previous, current=current)


def receipts(root):
    result = {}
    for p in root.glob("runs/*/receipt.json"):
        r = read(p)
        rid = r["run_id"]
        abra.require(
            str(uuid.UUID(rid)) == p.parent.name
            and r["experiment"] == root.name
            and set(r["ids"]) == r["inputs"].keys()
        )
        result[rid] = r
    return result


def run_backend(kind, row):
    # FC verification is handled directly, outside the Abra Run ledger.
    abra.require(kind in ("answer", "verify"))
    return "dind" if kind == "verify" else row["backend"]


def owners(root, records, rows):
    used = {}
    for rid, r in records.items():
        for cid, m in r["inputs"].items():
            s = ledger.Sample(**m["sample"])
            k = (r["kind"], s)
            abra.require(s in rows and m["backend"] == run_backend(r["kind"], rows[s]))
            if (root / "runs" / rid / (cid + ".released.json")).exists():
                continue
            abra.require(k not in used)
            used[k] = rid
    return used


def request(root, rows, group, kind, c, clear):
    inputs = {}
    metadata = {}
    name = group[0].dataset
    backend = run_backend(kind, rows[group[0]])
    for s in group:
        require = abra.require
        require(s.dataset == name and run_backend(kind, rows[s]) == backend)
        dest = input_folder(root, s, kind)
        if kind == "answer":
            hashes = dict(rows[s]["files"])
        else:
            hashes = read(root / s.path / "verify-ready.json")
        cid = "s-" + sha(str(s.path).encode())[:32]
        require(cid not in inputs)
        inputs[cid] = (dest, hashes)
        metadata[cid] = dict(sample=vars(s), files=hashes, backend=backend, clear=clear)
    return metadata, abra.payload(c, clear, name, backend, inputs, kind == "verify")


def activity(root, c, sessions, q, unidentified=0):
    path = root / "activity.json"
    prior = read(path) if path.exists() else {}
    previous = prior.get("sessions", {})

    def probe(sid):
        from copy import deepcopy

        last = previous.get(sid, {})
        try:
            current = live.scan(sid, deepcopy(last), EXHAUSTED)
            current.pop("unavailable", None)
            return current
        except Exception as error:
            return dict(last, unavailable=type(error).__name__)

    with ThreadPoolExecutor(6) as readers:
        rows = dict(zip(sessions, readers.map(probe, sessions), strict=True))
    for sid, r in rows.items():
        for i in range(
            previous.get(sid, {}).get("auth_failures", 0), r.get("auth_failures", 0)
        ):
            q.auth_failure(sid + str(i))
        if r.get("quota") or r.get("payment_required"):
            stop_session(root, sessions[sid], sid, q, payment=not r.get("quota"))
    observed = time.time()
    elapsed = observed - prior.get("observed_epoch", observed)
    paired = [
        sid
        for sid, r in rows.items()
        if sid in previous
        and "unavailable" not in r
        and "unavailable" not in previous[sid]
    ]
    delta = sum(
        rows[sid].get("tokens", 0) - previous[sid].get("tokens", 0) for sid in paired
    )
    save(
        path,
        dict(
            at=abra.now(),
            observed_epoch=observed,
            paired_sessions=len(paired),
            observed_tokens_per_second=delta / elapsed
            if paired and elapsed > 0
            else None,
            sessions=rows,
            pending=sum(bool(r.get("pending")) for r in rows.values()),
            visible=sum(
                r.get("guest_status") == "running" or bool(r.get("pending"))
                for r in rows.values()
            ),
            limited=sum(r.get("limited", 0) for r in rows.values()),
            new_limits=sum(
                max(0, r.get("limited", 0) - previous.get(sid, {}).get("limited", 0))
                for sid, r in rows.items()
            ),
            long_headers=sum(
                bool(r.get("header_since") and time.time() - r["header_since"] >= 60)
                for r in rows.values()
            ),
            missing=unidentified
            + sum(
                not r.get("guest_status") and not r.get("requests")
                for r in rows.values()
            ),
        ),
    )


def run(root, limit=None):
    rows = ledger.manifest(root, BASE)
    c = read(root / "config.json")
    schedule = read(root / "schedule.json")
    order = schedule["order"]
    tools = {s.dataset for s, m in rows.items() if m["backend"] != "local"}
    abra.require(not (root / "retirement.json").exists())
    activate_mode(root, c)
    clear = abra.preflight(c)
    q = quota(c)
    jobs = {}
    submit_payloads = {}
    frozen = ledger.protocol(root)
    retry = {}
    failures = collections.Counter()
    last_activity = 0
    judge_quota = quota(schedule["judge"]) if schedule.get("judge") else None
    recs = receipts(root)
    for r in recs.values():
        abra.require(
            all(r.get(k) == c.get(k) for k in ("owner", "commit", "image", "revision"))
        )
    from . import recovery

    recovery.pending(root)
    recovered_checks = set()
    used = owners(root, recs, rows)
    progress = Progress(root, rows, schedule, recs, used, c)
    merge = Merge(c)
    sample_mode = not strict(c)
    modules = {b: adapter(b)[0] for b in order}
    by_path = {str(s.path): s for s in rows}
    shared = bool(
        judge_quota
        and (
            schedule["judge"]["quota"] == c["quota"]
            or schedule["judge"]["service"] == c["service"]
        )
    )
    service_cap = c.get("service_slots", c["slots"])
    if type(service_cap) is not int or service_cap < (1 if shared else 0):
        raise ValueError("service slots")
    backoff_until = 0
    dirty = dict(progress.unfinished)
    queues = {k: {} for k in ("fast_grade", "judge", "verify")}
    backlog = collections.Counter()

    def remove(s):
        for queue in queues.values():
            if s in queue:
                del queue[s]
                backlog[s.dataset] -= 1

    inaccessible = set()
    previous_snapshot = None
    heartbeat = 0
    finished = collections.deque()
    for path in sorted(
        (root / "incidents").glob("*.json"), key=lambda p: p.stat().st_mtime_ns
    ):
        problem = read(path)
        if "key" in problem:
            key = tuple(problem["key"])
            failures[key] = problem["attempts"]
            if "retry_after" in problem:
                retry[key] = time.monotonic() + max(
                    0, problem["retry_after"] - time.time()
                )

    def isolate(s, problem):
        if s not in progress.quarantine:
            remove(s)
            progress.isolate(s, problem)

    def launch(key, pool, fn, *args):
        if key not in jobs and time.monotonic() >= retry.get(key, 0):
            jobs[key] = pool.submit(fn, *args)
            jobs[key].add_done_callback(lambda _: finished.append(key))

    with (
        pools(c) as workers,
        ThreadPoolExecutor(12) as poll,
        ThreadPoolExecutor(1) as scans,
    ):
        inventory = Inventory(root, c, scans)
        snapshot = None
        while True:
            # Settle scores and incidents together in completion order.
            while finished:
                key = finished.popleft()
                if key[0] in ("grade",):
                    dirty[by_path[key[1]]] = None
                elif key[0] == "audit":
                    rid, cid = key[1].split("/")
                    dirty[ledger.Sample(**recs[rid]["inputs"][cid]["sample"])] = None
                try:
                    outcome = jobs.pop(key).result()
                    inaccessible.discard(key)
                    failures.pop(key, None)
                    if key[0] == "submit":
                        rid = key[1]
                        if outcome is False:
                            retry[("submit_verify", rid)] = time.monotonic() + 5
                            event(root, "submit_unaccepted", run=rid)
                        else:
                            submit_payloads.pop(rid, None)
                            event(root, "finished", stage=key[0], target=key[1])
                    elif key[0] == "submit_verify":
                        rid = key[1]
                        if outcome in ("exists", "accepted"):
                            submit_payloads.pop(rid, None)
                            event(root, "finished", stage=key[0], target=rid)
                        elif outcome == "retry":
                            retry[("submit_verify", rid)] = time.monotonic() + 5
                        elif isinstance(outcome, tuple) and outcome[0] == "hold":
                            submit_payloads.pop(rid, None)
                            problem = outcome[1]
                            rec = recs[rid]
                            for ds in sorted(
                                {m["sample"]["dataset"] for m in rec["inputs"].values()}
                            ):
                                save(root / "holds" / ds, problem)
                                event(
                                    root,
                                    "submit_hold",
                                    run=rid,
                                    dataset=ds,
                                    reason=problem.get("reason"),
                                )
                    else:
                        event(root, "finished", stage=key[0], target=key[1])
                except Exception as exc:
                    if not isinstance(exc, QuotaPaused):
                        failures[key] += 1
                    problem = dict(
                        at=abra.now(),
                        stage=key[0],
                        target=key[1],
                        error=type(exc).__name__,
                        locations=[
                            [Path(f.filename).name, f.lineno]
                            for f in traceback.extract_tb(exc.__traceback__)[-5:]
                        ],
                        attempts=failures[key],
                        key=list(key),
                    )
                    if key[0] == "grade" and isinstance(exc, InconclusiveVerifier):
                        problem["verifier_failure"] = exc.tag
                    if not isinstance(exc, QuotaPaused):
                        problem["retry_after"] = time.time() + min(
                            120, 10 * 2 ** min(4, failures[key])
                        )
                    if isinstance(exc, RolloutError):
                        problem["http_status"] = exc.http_status
                    freeze(root / "incidents" / (uuid.uuid4().hex + ".json"), problem)
                    if isinstance(exc, QuotaPaused):
                        continue
                    retry[key] = time.monotonic() + min(
                        120, 10 * 2 ** min(4, failures[key])
                    )
                    if key[0] == "archive" and isinstance(
                        exc, (RolloutError, MissingMetadata, SetupError)
                    ):
                        inaccessible.add(key)
                        if failures[key] >= 3 or isinstance(
                            exc, (SetupError, MissingMetadata)
                        ):
                            retry[key] = float("inf")
                        continue
                    if failures[key] >= 3 and key[0] != "activity":
                        retry[key] = float("inf")
                    if key[0] in ("grade", "audit", "archive"):
                        if key[0] in ("audit", "archive"):
                            rid, cid = key[1].split("/")
                            sample = ledger.Sample(**recs[rid]["inputs"][cid]["sample"])
                        else:
                            sample = by_path[key[1]]
                        if (
                            key[0] == "grade"
                            and hasattr(modules[sample.dataset], "judge_payload")
                            and judge_backoff(root, sample, exc)
                        ):
                            backoff_until = time.monotonic() + 90
                        if (
                            failures[key] >= 3
                            or isinstance(exc, ValueError)
                            or type(exc).__name__ == "TransportExhausted"
                        ):
                            if (root / sample.path / "score.json").exists():
                                save(root / "holds" / sample.dataset, problem)
                            elif sample_mode and not isinstance(exc, FileExistsError):
                                isolate(sample, problem)
                            else:
                                save(root / "holds" / sample.dataset, problem)
                            retry[key] = float("inf")
                if key[0] in ("grade",):
                    s = by_path[key[1]]
                    if (root / s.path / "score.json").exists():
                        remove(s)
                        progress.complete(s)
            current = read(root / "schedule.json")
            abra.require(ledger.protocol(root) == frozen)
            config = read(root / "config.json")
            if isolation_mode(config) != isolation_mode(c):
                raise ValueError("pause before changing isolation_mode")
            config["slots"] = current.get("generation_slots", config["slots"])
            limits = capacities(config, limit)
            retained = collections.Counter()
            tool_busy = 0
            archive_wait = []
            reserved_runs = set()
            by_dataset = collections.Counter()
            states = collections.Counter()
            states_by_lane = collections.defaultdict(collections.Counter)
            sessions = {}
            unknown = []
            unobserved = 0
            futures = {
                poll.submit(abra.cli, "status", rid, "--json"): rid
                for rid in progress.active
            }
            for f in as_completed(futures):
                rid = futures[f]
                r = recs[rid]
                folder = root / "runs" / rid
                kind = r["kind"]
                try:
                    status = f.result()
                    abra.require(status["runId"] == rid)
                    items = status.get("result") or (status.get("progress") or {}).get(
                        "cases", []
                    )
                    by_id = {x["id"]: x for x in items}
                    abra.require(
                        len(by_id) == len(items) and by_id.keys() <= r["inputs"].keys()
                    )
                    terminal = status["status"] in TERMINAL
                    if kind == "answer" and not (folder / "quota.json").exists():
                        errors = json.dumps(
                            [
                                status.get("failure"),
                                [(x.get("failure"), x.get("error")) for x in items],
                            ],
                            ensure_ascii=False,
                        )
                        if exhausted(errors) or payment_required(errors):
                            q.stop(
                                rid, "answer" if exhausted(errors) else "http_402_check"
                            )
                            freeze(folder / "quota.json", dict(at=abra.now()))
                    save(
                        folder / "observed.json",
                        dict(
                            at=abra.now(),
                            status=status["status"],
                            cases=[
                                {
                                    k: x.get(k)
                                    for k in (
                                        "id",
                                        "sample",
                                        "state",
                                        "sessionId",
                                        "taskId",
                                        "executionId",
                                    )
                                }
                                | recovery.failure_code(x)
                                for x in items
                            ],
                        ),
                    )
                except Exception as exc:
                    is_404 = type(exc).__name__ == "RolloutError" and "http=404" in str(
                        exc
                    )
                    if isinstance(exc, ValueError) and not is_404:
                        unknown.append(rid)
                    if (
                        is_404
                        and not (folder / "observed.json").exists()
                        and ("submit", rid) not in jobs
                        and ("submit_verify", rid) not in jobs
                    ):
                        hist = abra.submit_history(root, rid)
                        datasets = {
                            m["sample"]["dataset"] for m in r["inputs"].values()
                        }
                        if (
                            hist
                            and not any(h.get("accepted") for h in hist)
                            and not any(
                                (root / "holds" / ds).exists() for ds in datasets
                            )
                        ):
                            payload = submit_payloads.get(rid)
                            if payload is None:
                                try:
                                    grp = [
                                        ledger.Sample(**r["inputs"][cid]["sample"])
                                        for cid in r["ids"]
                                    ]
                                    rebuilt_meta, rebuilt_data = request(
                                        root, rows, grp, kind, c, clear
                                    )
                                    if (
                                        rebuilt_meta == r["inputs"]
                                        and sha(rebuilt_data) == r["payload_sha256"]
                                    ):
                                        payload = rebuilt_data
                                        submit_payloads[rid] = payload
                                except Exception:
                                    payload = None
                            launch(
                                ("submit_verify", rid),
                                workers["submit"],
                                recover_unaccepted,
                                root,
                                c,
                                r,
                                payload,
                                q,
                            )
                    for cid, m in r["inputs"].items():
                        if any(
                            (folder / (cid + suffix)).exists()
                            for suffix in (".released.json", ".validated.json")
                        ):
                            continue
                        retained[kind] += 1
                        reserved_runs.add(rid)
                        tool_busy += kind == "verify" or m["backend"] != "local"
                        by_dataset[m["sample"]["dataset"]] += 1
                        unobserved += 1
                    continue
                settled = terminal
                for cid, m in r["inputs"].items():
                    s = ledger.Sample(**m["sample"])
                    item = by_id.get(cid, {})
                    if (folder / (cid + ".released.json")).exists():
                        continue
                    if (folder / (cid + ".validated.json")).exists():
                        if s in progress.unfinished and not any(
                            s in queue for queue in queues.values()
                        ):
                            dirty[s] = None
                        continue
                    state = item.get("state", "unknown")
                    states[state] += 1
                    states_by_lane[kind][state] += 1
                    if state == "unknown":
                        unobserved += 1
                    done = state in (
                        "completed",
                        "failed",
                        "canceled",
                        "cancelled",
                        "timed_out",
                    ) and (terminal or item.get("stats"))
                    proof = folder / (cid + ".archive.json")
                    if not done:
                        retained[kind] += 1
                        reserved_runs.add(rid)
                        tool_busy += kind == "verify" or m["backend"] != "local"
                        by_dataset[s.dataset] += 1
                    if s in progress.quarantine and done:
                        continue
                    settled = False
                    if not done:
                        if kind == "answer" and item.get("sessionId"):
                            sessions[item["sessionId"]] = rid
                        continue
                    if (
                        item.get("sample") != 1
                        or not item.get("sessionId")
                        or not item.get("taskId")
                    ):
                        save(
                            root / "holds" / s.dataset, dict(run=rid, reason="identity")
                        )
                        continue
                    if s in progress.quarantine:
                        continue
                    key = (rid + "/" + cid, s.dataset)
                    if not proof.exists():
                        archive_wait.append(r.get("prepared"))
                        launch(
                            ("archive", *key),
                            workers["archive"],
                            capture,
                            root,
                            r,
                            item,
                            q,
                        )
                    else:
                        launch(
                            ("audit", *key), poll, validate, root, r, item, read(proof)
                        )
                if settled:
                    freeze(folder / "settled.json", dict(at=abra.now()))
                    del progress.active[rid]
            if time.monotonic() - last_activity >= 60:
                launch(
                    ("activity", "sessions"),
                    poll,
                    activity,
                    root,
                    c,
                    sessions,
                    q,
                    max(0, sum(retained.values()) - len(sessions)),
                )
                last_activity = time.monotonic()
            if sample_mode and not q.paused() and progress.quarantine:
                for recovered in recovery.recover(
                    root, rows, recs, used, progress, recovered_checks, c
                ):
                    key = ("grade", str(recovered.path))
                    failures.pop(key, None)
                    retry.pop(key, None)
                    event(
                        root,
                        "requeue",
                        dataset=recovered.dataset,
                        lane="answer",
                        count=1,
                    )
            scored = progress.scores
            pending = []
            grading_backlog = collections.Counter()
            waiting = progress.waiting
            held = {p.name for p in (root / "holds").glob("*")}
            trace_path = root / "activity.json"
            live = read(trace_path) if trace_path.exists() else {}
            if (
                shared
                and retained["answer"]
                and (live.get("long_headers") or live.get("new_limits"))
            ):
                backoff_until = time.monotonic() + 90
            judge_jobs = sum(
                key[0] == "grade"
                and hasattr(modules[by_path[key[1]].dataset], "judge_payload")
                for key in jobs
            )
            judge_limit = config.get("judge_workers", 8)
            if time.monotonic() < backoff_until:
                judge_limit = min(judge_limit, 1)
            if shared:
                pressure = retained["answer"] or any(waiting.values())
                judge_limit = min(judge_limit, max(0, service_cap - retained["answer"]))
                if pressure:
                    judge_limit = min(
                        judge_limit,
                        c.get("busy_judge_workers", 2),
                        max(0, service_cap - retained["answer"]),
                    )
            for s in dirty:
                if s not in progress.unfinished:
                    continue
                remove(s)
                folder = root / s.path
                if (folder / "answer.json").exists():
                    if (folder / "verify-ready.json").exists() and not (
                        folder / "verification.json"
                    ).exists():
                        lane = "verify"
                    else:
                        lane = (
                            "judge"
                            if hasattr(modules[s.dataset], "judge_payload")
                            else "fast_grade"
                        )
                    queues[lane][s] = None
                    backlog[s.dataset] += 1
            dirty.clear()
            grading_backlog = backlog.copy()
            for lane, cap in (
                ("fast_grade", c.get("grading_workers", 16)),
                ("judge", judge_limit),
            ):
                if lane == "judge" and (not judge_quota or judge_quota.paused()):
                    continue
                busy = sum(
                    k[0] == "grade" and by_path[k[1]] in queues[lane] for k in jobs
                )
                for s in queues[lane]:
                    if busy >= cap:
                        break
                    key = ("grade", str(s.path))
                    if key not in jobs:
                        launch(key, workers[lane], grade, root, s, rows[s])
                        if key in jobs:
                            busy += 1
                            if lane == "judge":
                                judge_jobs += 1
            for s in queues["verify"]:
                if ("verify", s) not in used and s.dataset not in held:
                    pending.append(s)
                if len(pending) >= limits[1] + len(jobs) + len(held) * limits[1]:
                    break
            unknown.extend(inventory.blockers(recs))
            isolation = {b: progress.journal.stats(b) for b in order}
            groups = []
            blocked = set()
            for b in order:
                if isolation[b]["paused"] or b in held or q.paused():
                    blocked.add(b)
                    continue
                ready = progress.take(b, limits[0])
                groups.append((b, ready))
            effective = limits
            if shared:
                effective = (
                    min(limits[0], max(0, service_cap - judge_jobs)),
                    *limits[1:],
                )
            waves, checks = dispatch(
                groups, pending, effective, retained["answer"], retained["verify"]
            )
            batches = []
            for b in order:
                selected = [s for s in checks if s.dataset == b]
                if not selected:
                    continue
                batches.extend(
                    ("verify", g)
                    for g in merge.batches(
                        ("verify", b),
                        selected,
                        not waiting[b] and not by_dataset[b],
                        not retained["verify"],
                    )
                )
            for b, wave in waves:
                if c.get("independent_tool_runs") and b in tools:
                    batches.extend(("answer", [s]) for s in wave)
                    continue
                batches.extend(
                    ("answer", g)
                    for g in merge.batches(
                        ("answer", b),
                        wave,
                        len(wave) == len(waiting[b]),
                        not retained["answer"] or not progress.count[b],
                    )
                )
            paused = (root / "pause-controller").exists()
            if not unknown and not paused and not inaccessible:
                for kind, group in batches:
                    if group[0].dataset in held or (kind == "answer" and q.paused()):
                        continue
                    try:
                        metadata, data = request(root, rows, group, kind, c, clear)
                    except (ValueError, KeyError, OSError) as exc:
                        held.add(group[0].dataset)
                        save(
                            root / "holds" / group[0].dataset,
                            dict(
                                at=abra.now(),
                                stage="prepare",
                                sample=vars(group[0]),
                                error=type(exc).__name__,
                            ),
                        )
                        continue
                    rec = abra.reserve(root, c, kind, metadata, data)
                    submit_payloads[rec["run_id"]] = data
                    reserved_runs.add(rec["run_id"])
                    unobserved += len(group)
                    recs[rec["run_id"]] = rec
                    progress.reserve(rec, used)
                    launch(
                        ("submit", rec["run_id"]),
                        workers["submit"],
                        abra.send,
                        root,
                        rec,
                        data,
                        q,
                    )
                    event(
                        root,
                        "reserve",
                        run=rec["run_id"],
                        dataset=group[0].dataset,
                        lane=kind,
                        count=len(group),
                    )
                    if kind == "verify" or group[0].dataset in tools:
                        tool_busy += len(group)
                    retained[kind] += len(group)
                    by_dataset[group[0].dataset] += len(group)
            trace = None
            if (root / "activity.json").exists():
                trace = {
                    k: v
                    for k, v in read(root / "activity.json").items()
                    if k != "sessions"
                }
            free = max(
                0,
                min(
                    effective[0] - retained["answer"],
                    limits[2] - sum(retained.values()),
                ),
            )
            dispatchable = 0
            if not (unknown or paused or q.paused() or inaccessible):
                more, _ = dispatch(
                    groups, [], effective, retained["answer"], retained["verify"]
                )
                dispatchable = sum(s in waiting[b] for b, group in more for s in group)
            idle_reason = (
                "archive_unavailable"
                if inaccessible
                else "inventory"
                if unknown
                else "paused"
                if paused
                else "quota"
                if q.paused()
                else "audit"
                if held
                else "isolation_threshold"
                if any(v["paused"] and waiting[b] for b, v in isolation.items())
                else "readiness"
                if any(waiting.values())
                else "tail"
            )
            submitted = recovery.counts(recs)
            snapshot = dict(
                unique_samples=len(submitted),
                unique_questions=len({(s.dataset, s.case) for s in submitted}),
                answer_attempts=sum(submitted.values()),
                repeat_attempts=sum(submitted.values()) - len(submitted),
                trace=trace,
                idle_reason=idle_reason,
                at=abra.now(),
                limits=limits,
                reserved=dict(retained),
                reserved_runs=sorted(reserved_runs),
                tool_reserved=tool_busy,
                shared_service=shared,
                service_limit=service_cap,
                judge_reserved=judge_jobs,
                judge_backlog=len(queues["judge"]),
                verify_backlog=len(queues["verify"]),
                states_by_lane=dict(states_by_lane),
                archive_backlog=len(archive_wait),
                oldest_unarchived_prepared=min(
                    filter(None, archive_wait), default=None
                ),
                earliest_expiry=None,
                reserved_by_dataset=dict(by_dataset),
                states=dict(states),
                unknown=unknown,
                unobserved=unobserved,
                holds=sorted(held),
                quota_paused=q.paused(),
                judge_paused=bool(judge_quota and judge_quota.paused()),
                free=free,
                dispatchable=dispatchable,
                idle_slots=dict(
                    shared_limit=max(
                        0, min(limits[0], limits[2]) - retained["answer"] - free
                    ),
                    ready=dispatchable,
                    **{idle_reason: free - dispatchable},
                ),
                stalled=[list(key) for key, t in retry.items() if t == float("inf")],
                grading_backlog=dict(grading_backlog),
                workers=dict(collections.Counter(k[0] for k in jobs)),
                scored=len(scored),
                isolation_mode=isolation_mode(c),
                isolation=isolation,
                quarantined=len(progress.quarantine),
                judge_limit=judge_limit,
                planned=len(rows),
                waiting={k: len(v) for k, v in waiting.items()},
            )
            comparable = {k: v for k, v in snapshot.items() if k != "at"}
            if comparable != previous_snapshot or time.monotonic() - heartbeat >= 60:
                save(root / "status.json", snapshot)
                event(root, "snapshot", snapshot=snapshot)
                previous_snapshot = comparable
                heartbeat = time.monotonic()
            if paused:
                if not any(k[0] in ("submit", "submit_verify") for k in jobs):
                    return
            if (
                inaccessible
                and not sum(retained.values())
                and not jobs
                and all(retry[k] == float("inf") for k in inaccessible)
            ):
                raise SetupError(
                    "Abra 会话原件或文件归属不可读，已停止派发。核对访问权限和 incidents/ 后用 resume 继续原批次"
                )
            complete = len(scored) + len(progress.quarantine) == len(rows)
            if (
                complete
                and not sum(retained.values())
                and not progress.active
                and not held
                and not any(k[0] != "activity" for k in jobs)
            ):
                progress.journal.checkpoint()
                if not sample_mode and progress.quarantine:
                    raise ValueError("strict collection has unresolved quarantine")
                return
            time.sleep(5)
