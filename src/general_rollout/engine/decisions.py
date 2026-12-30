"""Reconcile first grades with original deliveries. Never sample or contact a judge."""

import json
from concurrent.futures import ThreadPoolExecutor

from general_rollout.abra import abra, analysis_host
from general_rollout.abra.audit import audit_wire, check_users, skipped_turns
from general_rollout.grading.judge import JudgeExhausted, TransportExhausted

from . import archive, grade, ledger, replay
from .errors import InconclusiveVerifier
from .files import encoded, freeze, read, sha, write
from .prepare import BASE


def evidence(root, s):
    folder = root / s.path
    files = [
        folder / k
        for k in ("answer.json", "score.json", "adjudication.json", "verification.json")
    ]
    files.append(root / "quarantine" / s.path / "incident.json")
    judge = archive.material(root, s) / s.path.name / "judge"
    files.extend(
        sorted(f for f in judge.glob("*") if f.suffix in (".json", ".request", ".http"))
    )
    return {f.name: sha(f.read_bytes()) for f in files if f.is_file()}


def independent(root, s, meta, proof, measurement):
    raw, files = grade.original(root, s, proof, "answer")
    abra.require(not raw.get("ready_conflict") and not grade.incomplete_reason(raw))
    finishes = [v.get("finish_reason") for k, v in raw["wire"] if k == "abra.response"]
    if proof["stop"] == "error" and not raw["ready_matches"] and not files:
        if finishes[-1:] == ["content_filter"]:
            if len(finishes) == 1:
                abra.require(not raw["calls"] and not raw["tools"])
            else:
                raise ValueError("requires audit")
            abra.require(
                not raw["stops"]
                and proof["platform"] == "failed"
                and measurement["delivery"] == ["run.started", "run.failed"]
            )
            abra.require(
                not list(
                    (archive.material(root, s) / s.path.name / "judge").glob(
                        "*.request"
                    )
                )
            )
            return dict(
                origin="independent_replay", score=0, label="content_filter"
            ), dict(
                fragment_sha256=raw["answer_sha256"], events=measurement["delivery"]
            )
        if not any(finishes[-1:]) and "answer" not in measurement["delivery"]:
            return None, dict(issue="no_delivery")
    raise ValueError("requires audit")


def resolve(root, s, meta, measurement, unit, c, schedule):
    folder = root / s.path
    answer = read(folder / "answer.json")
    identity = answer["identity"]
    proof = answer["artifacts"]
    abra.require(
        answer["sample"] == vars(s)
        and identity == proof["identity"]
        and proof["stop"] == answer["termination"]
    )
    run = root / "runs" / identity["run"]
    rec = read(run / "receipt.json")
    (cid,) = [cid for cid, i in rec["inputs"].items() if i["sample"] == vars(s)]
    abra.require(
        rec["inputs"][cid]["files"] == meta["files"]
        and read(run / (cid + ".validated.json")) == proof
        and all(rec[k] == c[k] for k in ("commit", "image", "owner", "tenant"))
    )
    raw = (
        archive.packet(root, s, "answer") / identity["run"] / "archive.json"
    ).read_bytes()
    a = json.loads(raw)
    source = archive.verified_source(root, s, proof)
    abra.require(
        sha(raw) == proof["archive_sha256"]
        and a["source"] == proof["source"]
        and source["verified"]
        and measurement["source_sha256"] == sha(encoded(source))
    )
    inputs = archive.inputs(root, s, "answer", meta["backend"])
    spec = read(inputs / "task_spec.json")
    abra.require(
        all(sha((inputs / n).read_bytes()) == v for n, v in meta["files"].items())
    )
    abra.require(
        sha((archive.material(root, s) / "reference.json").read_bytes())
        == meta["reference"]
    )
    abra.require(
        check_users(a, spec)
        and a["images"] == [x["sha256"] for x in spec.get("images", [])]
    )
    tools = spec["tools"]
    if spec.get("guest", {}).get("custom_tools"):
        tools = [
            x["name"] for x in read(inputs / spec["guest"]["custom_tools"]["file"])
        ]
    abra.require(
        set(a["receipt"]["active_tools"]) == set(tools)
        and a["receipt"]["stop_reason"] == proof["stop"]
    )
    entry = abra.entry(c, schedule, s.dataset, tools=abra.agentic(spec))
    if abra.harness(c) == "abralite":
        # Lite multi-turn profiles inherit the built-in limits. Apply the same
        # defaults and runtime checks used by archive.validate before wire replay.
        expected = c["lite_defaults"] | abra.lite_settings(c, abra.agentic(spec))
        for key in ("contextWindow", "maxTokens"):
            abra.require(a["receipt"]["runtime"][key] == expected[key])
            entry[key] = expected[key]
    archive.supplement(root, s, proof, a)
    audit_wire(
        a["wire"],
        entry,
        tools,
        skipped_turns(a),
        a.get("context_estimates"),
    )
    links = evidence(root, s)
    http = {}
    if "recipe" in c:
        service = c["service"]
        http["answer"] = [
            dict(service=service, **attempt) for attempt in a["http_attempts"]
        ]
        aliases = {k: identity[k] for k in ("run", "session", "task")}
        judge = archive.material(root, s) / s.path.name / "judge"
        attempts = sorted(
            (read(p) for p in judge.glob("*.http")), key=lambda v: v["started_ms"]
        )
        abra.require(
            all(
                v["service"] == schedule["judge"]["service"]
                and all(v[k] == x for k, x in aliases.items())
                for v in attempts
            )
        )
        http["judge"] = attempts
    original = None
    for key in ("score.json", "adjudication.json"):
        if key in links:
            record = read(folder / key)
            abra.require(
                original is None
                and record["sample"] == vars(s)
                and record["answer_sha256"] == links["answer.json"]
            )
            original = record["result"]
            if key == "adjudication.json":
                abra.require(
                    record["identity"] == identity
                    and record["archive_sha256"] == proof["archive_sha256"]
                    and record["incident_sha256"] == links["incident.json"]
                    and record["reference"] == meta["reference"]
                    and record["manifest"] == read(root / "manifest.sha256")
                    and record["additional_generation"] == 0
                )
    detail = {}
    try:
        if "incident.json" in links:
            incident = read(root / "quarantine" / s.path / "incident.json")
            abra.require(incident["sample"] == vars(s) and "score.json" not in links)
            info = incident["incident"]
            if info["stage"] != "grade":
                raise ValueError("unresolved collection incident")
            elif proof["stop"] == "error":
                result, detail = independent(root, s, meta, proof, measurement)
            else:
                result = replay.recorded_score(root, s, meta)
        else:
            abra.require(original is not None)
            result = replay.recorded_score(root, s, meta)
        abra.require(
            (original is None or original == result)
            and (result is not None or detail.get("issue"))
        )
    except InconclusiveVerifier as exc:
        result = None
        detail = dict(issue=exc.tag)
    except (JudgeExhausted, TransportExhausted) as exc:
        # Only accept the exact exhaustion reproduced by the recorded requests.
        abra.require(
            "incident.json" in links
            and original is None
            and incident["incident"]["error"] == type(exc).__name__
        )
        result = None
        detail = dict(
            issue="judge_exhausted"
            if isinstance(exc, JudgeExhausted)
            else "judge_transport_exhausted"
        )
    complete = bool(
        proof["stop"] in ("stop", "end_turn")
        and a["ready_matches"]
        and not a.get("ready_conflict")
        and not grade.incomplete_reason(a)
    )
    transport = [data for kind, data in a["wire"] if kind == "abra.transport"]
    returned = {}
    if schedule.get("require_thinking"):
        returned["reasoning_responses"] = sum(
            any(
                key in ("reasoning", "reasoning_text", "reasoning_content")
                and isinstance(h, str)
                and len(h) == 64
                and h != sha(b"")
                for key, h in (data.get("reasoning") or {}).items()
            )
            for kind, data in a["wire"]
            if kind == "abra.response"
        )
    return dict(
        **returned,
        **({"harness": c["harness"]} if "harness" in c else {}),
        **({"transport": transport} if transport else {}),
        sample_sha256=sha(encoded(vars(s))),
        case_sha256=sha(s.case.encode()),
        sample=s.index,
        batch=root.name,
        item=unit,
        identity=identity,
        termination=proof["stop"],
        complete=complete,
        teacher=dict(service=c["service"], model=c["model"]),
        protocol=read(root / "manifest.sha256"),
        evidence=links,
        archive_sha256=proof["archive_sha256"],
        archive_verified=True,
        source_reverified=not proof["source"]["verified"],
        replay_verified=result is not None and "ambiguous_paragraph" not in detail,
        recorded_score=original and original["score"],
        result=result,
        score=result and result["score"],
        raw=result and result.get("raw_score"),
        state="scored" if result else "audited_pending",
        review=detail,
        usage=proof.get("usage"),
        timing=proof.get("timing"),
        **({"http": http} if http else {}),
        **measurement,
    )


def _pending_row(root, s, unit, c, review_detail, *, answer=None):
    return dict(
        sample_sha256=sha(encoded(vars(s))),
        case_sha256=sha(s.case.encode()),
        sample=s.index,
        batch=root.name,
        item=unit,
        identity=answer.get("identity") if answer else None,
        termination=answer.get("termination") if answer else None,
        complete=False,
        teacher=dict(service=c["service"], model=c["model"]),
        protocol=read(root / "manifest.sha256"),
        evidence=evidence(root, s),
        archive_sha256=answer.get("artifacts", {}).get("archive_sha256")
        if answer
        else None,
        archive_verified=False,
        replay_verified=False,
        recorded_score=None,
        result=None,
        score=None,
        raw=None,
        state="audited_pending",
        review=review_detail,
        usage=answer.get("artifacts", {}).get("usage") if answer else None,
        timing=answer.get("artifacts", {}).get("timing") if answer else None,
        trace={},
        k3={},
    )


def assess(root, cache, *, historical=False):
    from general_rollout.grading.measure import measure

    c = read(root / "config.json")
    analysis_host.configure(c)
    rows = ledger.manifest(root, BASE, historical=historical, archived=True)
    schedule = read(root / "schedule.json")
    units = {
        (v["dataset"], cid): u for u, v in schedule["units"].items() for cid in v["ids"]
    }
    sources = {}
    unverified_answers = {}
    quarantined_missing = {}
    for s in rows:
        ap = root / s.path / "answer.json"
        if ap.is_file():
            ans = read(ap)
            src = archive.verified_source(root, s, ans["artifacts"])
            if src.get("verified"):
                sources[s] = src
            else:
                unverified_answers[s] = ans
        else:
            qpath = root / "quarantine" / s.path / "incident.json"
            abra.require(qpath.is_file())
            quarantined_missing[s] = read(qpath)
    stamps = {}
    remaining = {s: src for s, src in sources.items() if s not in stamps}
    if remaining:
        stamps.update(measure(remaining, cache / "counts"))

    def review(s):
        import traceback

        key = sha(encoded(vars(s)))
        path = cache / "decisions" / root.name / (key + ".json")
        try:
            unit = units[s.dataset, s.case]
            if s in unverified_answers:
                row = _pending_row(
                    root,
                    s,
                    unit,
                    c,
                    dict(issue="unverified_source"),
                    answer=unverified_answers[s],
                )
            elif s in quarantined_missing:
                detail = quarantined_missing[s].get("incident", {})
                reason = dict(
                    issue=f"quarantined_{detail.get('stage', 'unknown')}",
                    error=detail.get("error"),
                    verifier_failure=detail.get("verifier_failure"),
                )
                row = _pending_row(
                    root,
                    s,
                    unit,
                    c,
                    reason,
                )
            elif path.exists():
                row = read(path)
                abra.require(
                    row["protocol"] == read(root / "manifest.sha256")
                    and row["sample_sha256"] == key
                    and row["evidence"] == evidence(root, s)
                    and all(row[k] == v for k, v in stamps[s].items())
                )
            else:
                row = resolve(root, s, rows[s], stamps[s], unit, c, schedule)
                freeze(path, row)
            return row
        except Exception as exc:
            qpath = root / "quarantine" / s.path / "incident.json"
            if (
                s not in unverified_answers
                and s not in quarantined_missing
                and qpath.is_file()
                and not (root / s.path / "score.json").exists()
            ):
                detail = read(qpath).get("incident", {})
                row = _pending_row(
                    root,
                    s,
                    units[s.dataset, s.case],
                    c,
                    dict(
                        issue=f"quarantined_{detail.get('stage', 'unknown')}",
                        error=detail.get("error"),
                        verifier_failure=detail.get("verifier_failure"),
                    ),
                )
                return row
            return dict(
                error=type(exc).__name__,
                sample_sha256=key,
                item=s.dataset,
                lines=[
                    (f.filename.rsplit("/", 1)[-1], f.lineno)
                    for f in traceback.extract_tb(exc.__traceback__)[-5:]
                ],
            )

    with ThreadPoolExecutor(6) as pool:
        values = list(pool.map(review, rows))
    errors = [v for v in values if "error" in v]
    if errors:
        write(cache / (root.name + "-errors.json"), encoded(errors), replace=True)
        raise ValueError("audit incomplete", len(errors))
    if not historical:
        freeze(root / "decisions.json", values)
        freeze(root / "decisions.sha256", sha(encoded(values)))
    return dict(zip(rows, values, strict=True))


def effective(root, rows):
    """Validate the publication and its immutable inputs before consuming any grade."""
    path = root / "decisions.json"
    seal = root / "decisions.sha256"
    if not path.exists() and not seal.exists():
        return None
    raw = path.read_bytes()
    abra.require(sha(raw) == read(seal))
    protocol = read(root / "manifest.sha256")
    result = dict(zip(rows, json.loads(raw), strict=True))
    for s, row in result.items():
        abra.require(
            row["protocol"] == protocol
            and row["sample_sha256"] == sha(encoded(vars(s)))
            and row["evidence"] == evidence(root, s)
            and row["state"] == ("scored" if row["result"] else "audited_pending")
            and row["score"] == (row["result"] and row["result"]["score"])
        )
    return result
