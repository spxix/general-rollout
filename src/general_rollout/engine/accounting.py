"""Offline reconciliation of submissions, retired attempts and final ownership."""

from collections import Counter, defaultdict
from datetime import datetime

from general_rollout.abra.abra import recorded_repo, require

from . import archive, ledger, recovery
from .files import encoded, read, sha

MANUAL = {
    "congestion_cancel",
    "eviction",
    "oom",
    "image_pull",
    "daemon",
    "unrecoverable_guest",
    "verification_environment",
}


def validate_release(folder, cid, s, kind):
    item = read(folder / (cid + ".released.json"))
    root = folder.parent.parent
    require(
        item["id"] == cid
        and item["run"] == folder.name
        and item["infra_confirmed"] is True
    )
    proof = (root / item["proof"]).resolve()
    require(proof.is_relative_to(root) and recovery.digest(proof) == item["sha256"])
    if kind == "answer":
        require(
            item["no_valid_answer"] is True
            and item["failure"] != "verification_environment"
        )
    auto = folder / (cid + ".infra.json")
    if auto.exists() or "answer" in item:
        require(
            kind == "answer"
            and proof == auto
            and dict(read(proof), proof=item["proof"], sha256=item["sha256"]) == item
        )
        validate_failure(
            folder,
            cid,
            s,
            item,
            folder / (cid + ".superseded.json"),
            folder / (cid + ".quarantine.json"),
        )
    else:
        require(item["failure"] in MANUAL)
        if kind == "answer":
            require(
                not (folder / (cid + ".archive.json")).exists()
                and not (
                    archive.packet(root, s, kind) / folder.name / "archive.json"
                ).exists()
            )
        else:
            require(
                item["archive_sha256"]
                == read(root / s.path / "answer.json")["artifacts"]["archive_sha256"]
            )
    return item


def validate_failure(folder, cid, s, item, answer, incident):
    root = folder.parent.parent
    require(
        item["sample"] == vars(s)
        and item["run"] == folder.name
        and item["id"] == cid
        and item["manifest"] == read(root / "manifest.sha256")
        and recovery.digest(answer) == item["answer"]
        and recovery.digest(incident) == item["incident"]
        and recovery.digest(folder / "receipt.json") == item["receipt"]
        and item["infra_confirmed"] is True
        and item["no_valid_answer"] is True
    )
    doc = read(answer)
    proof = doc["artifacts"]
    require(
        proof == read(folder / (cid + ".validated.json"))
        and doc["sample"] == read(incident)["sample"] == vars(s)
        and doc["identity"] == proof["identity"]
        and doc["identity"]["run"] == folder.name
        and doc["termination"] == proof["stop"] == "error"
        and proof["platform"] == item["case_state"] == "failed"
        and item["archive_sha256"] == proof["archive_sha256"]
    )
    reason = item["failure"]
    require(item["attempt"] in range(1, recovery.MAX_ATTEMPTS + 1))
    require(
        reason
        in {"no_headers", "service_error", "network", "stream_interrupted"}
        | {f"http_{n}" for n in recovery.TRANSIENT}
    )


def end_time(proof):
    return proof.get("observation", {}).get("receipt", {}).get("answer_finished_ms")


def answer_concurrency(records, archives):
    """Count from the durable reservation, keeping unknown completion times charged."""
    events = []
    totals = Counter()
    for rid, rec in records.items():
        if rec["kind"] != "answer":
            continue
        start = datetime.fromisoformat(rec["prepared"]).timestamp()
        for cid in rec["inputs"]:
            events.append((start, 1))
            totals["submitted"] += 1
            proof = archives.get((rid, cid))
            if proof is None:
                totals["unreturned"] += 1
                continue
            end = end_time(proof)
            if not end:
                totals["missing_end"] += 1
                continue
            require(type(end) is int and end / 1000 >= start)
            events.append((end / 1000, -1))
            totals["finished"] += 1
    peak = active = 0
    for _, delta in sorted(events):
        active += delta
        peak = max(peak, active)
    require(active == totals["unreturned"] + totals["missing_end"])
    return {**totals, "peak": peak, "open": active}


def check_archive(root, s, kind, rid, cid, observed):
    folder = root / "runs" / rid
    proof = read(folder / (cid + ".archive.json"))
    ident = proof["identity"]
    require(
        ident["run"] == rid
        and ident["session"] == observed["sessionId"]
        and ident["task"] == observed["taskId"]
        and proof["platform"] == observed["state"]
    )
    dest = archive.packet(root, s, kind) / rid
    raw = dest / "archive.json"
    require(recovery.digest(raw) == proof["archive_sha256"])
    receipt = read(raw)["receipt"]
    require(
        end_time(proof) == receipt.get("answer_finished_ms")
        and proof["stop"] == receipt["stop_reason"]
    )
    require(
        {f.name: recovery.digest(f) for f in (dest / "files").glob("*")}
        == proof["files"]
    )
    validated = folder / (cid + ".validated.json")
    if validated.exists():
        require(read(validated) == proof)
    return proof


def audit(root, rows, final):
    from .controller import owners, receipts

    root = root.resolve()
    config = read(root / "config.json")
    records = receipts(root)
    active = owners(root, records, rows)
    history = defaultdict(list)
    failures, isolated, resolved = Counter(), Counter(), Counter()
    archives = {}
    releases = {}
    for rid, rec in sorted(records.items()):
        kind = rec["kind"]
        folder = root / "runs" / rid
        require(
            all(rec[k] == config[k] for k in ("commit", "image", "revision"))
            and recorded_repo(rec) == recorded_repo(config)
            and (folder / "settled.json").is_file()
        )
        if kind == "answer":
            require(rec["endpoint_sha256"] == read(root / "answer-endpoint.sha256"))
            if "repo" in config:
                require(
                    rec["provider"] == config["service"]
                    and rec["model"] == config["model"]
                )
        observed = {x["id"]: x for x in read(folder / "observed.json")["cases"]}
        for cid, v in rec["inputs"].items():
            s = ledger.Sample(**v["sample"])
            expected = (
                rows[s]["files"]
                if kind == "answer"
                else read(root / s.path / "verify-ready.json")
            )
            require(expected == v["files"])
            history[kind, s].append(
                (datetime.fromisoformat(rec["prepared"]), rid, cid, sha(encoded(v)))
            )
            if (folder / (cid + ".released.json")).exists():
                row = validate_release(folder, cid, s, kind)
                releases[rid, cid] = row
                failures[row["failure"]] += 1
            if (folder / (cid + ".archive.json")).exists():
                archives[rid, cid] = check_archive(
                    root, s, kind, rid, cid, observed[cid]
                )
            else:
                require(
                    ((rid, cid) in releases and "answer" not in releases[rid, cid])
                    or final[s]["result"] is None
                )

    require(rows.keys() == {s for kind, s in history if kind == "answer"})
    for (kind, s), runs in history.items():
        runs.sort()
        require(len(runs) <= recovery.MAX_ATTEMPTS and len({v[-1] for v in runs}) == 1)
        for index, (_, rid, cid, _) in enumerate(runs, 1):
            if index < len(runs):
                release = releases[rid, cid]
                require(release.get("attempt", index) == index)
                if "answer" in release:
                    require(
                        archives[rid, cid]["archive_sha256"]
                        == release["archive_sha256"]
                    )
        _, rid, cid, _ = runs[-1]
        require(active[kind, s] == rid)
        folder = root / "runs" / rid
        proof = archives.get((rid, cid))
        path = (
            root / s.path / ("answer.json" if kind == "answer" else "verification.json")
        )
        if path.exists():
            doc = read(path)
            if kind == "answer":
                require(
                    doc["sample"] == vars(s)
                    and doc["identity"] == proof["identity"]
                    and doc["termination"] == proof["stop"]
                    and doc["artifacts"] == proof
                    and final[s]["archive_sha256"] == proof["archive_sha256"]
                )
            else:
                require(doc == proof)
            require(read(folder / (cid + ".validated.json")) == proof)
        else:
            require(final[s]["result"] is None)
        if kind != "answer":
            continue
        incident = root / "quarantine" / s.path / "incident.json"
        exhausted = folder / (cid + ".exhausted.json")
        pull = folder / (cid + ".pull-timeout.json")
        if exhausted.exists():
            row = read(exhausted)
            require(len(runs) == row["attempt"] == recovery.MAX_ATTEMPTS)
            validate_failure(folder, cid, s, row, path, incident)
            reason = "answer_attempts_exhausted"
        elif pull.exists():
            row = read(pull)
            require(
                row["failure"] == "image_pull_timeout"
                and row["sample"] == vars(s)
                and row["run"] == rid
                and row["incident"] == recovery.digest(incident)
                and row["answer"] == recovery.digest(folder / (cid + ".archive.json"))
                and row["archive_sha256"] == proof["archive_sha256"]
                and not path.exists()
            )
            reason = row["failure"]
        elif incident.exists():
            reason = category(
                read(incident)["incident"], read(path) if path.exists() else None
            )
        else:
            continue
        if final[s]["result"] is None:
            isolated[reason] += 1
        else:
            require(final[s]["replay_verified"] and final[s]["archive_verified"])
            resolved[reason] += 1
    require(
        len(archives)
        <= sum(len(v) for v in history.values())
        == len(history) + len(releases)
    )
    return dict(
        answer=answer_concurrency(records, archives),
        verification_attempts=sum(
            len(v) for (kind, _), v in history.items() if kind == "verify"
        ),
        repeat_attempts=len(releases),
        failures=failures,
        isolated=isolated,
        resolved_by_replay=resolved,
        receipts=sha(
            encoded(sorted((rid, sha(encoded(rec))) for rid, rec in records.items()))
        ),
    )


def category(incident, answer):
    """Report uncertainty separately. Only recovery.classify can authorize release."""
    tag = incident.get("verifier_failure")
    if tag:
        return "review" if tag.endswith("_review") else tag
    if incident["stage"] != "grade":
        return incident["stage"]
    if incident["error"] == "JudgeExhausted":
        return "judge_format"
    if incident["error"] == "TransportExhausted":
        return "judge_transport"
    if not answer or answer["termination"] == "error":
        return "answer_audit"
    return "grading"
