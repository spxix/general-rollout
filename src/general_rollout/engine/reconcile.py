"""Explicit recovery keeps the original receipt and binds each exception to evidence."""

import json

from general_rollout.abra import abra
from general_rollout.paths import BASE

from . import ledger
from .controller import activate_mode, owners, receipts, request
from .dispatch import TERMINAL, external_runs
from .files import encoded, freeze, read, sha
from .grade import quota
from .inventory import strict

require = abra.require


def resume(root, rid):
    c = read(root / "config.json")
    activate_mode(root, c)
    r = abra.reconcile_absent(root, c, rid)
    rows = ledger.manifest(root, BASE)
    group = [ledger.Sample(**r["inputs"][k]["sample"]) for k in r["ids"]]
    active = owners(root, receipts(root), rows)
    require(all(active[r["kind"], s] == rid for s in group))
    meta, data = request(root, rows, group, r["kind"], c, abra.preflight(c))
    require(meta == r["inputs"] and sha(data) == r["payload_sha256"])
    require(abra.send(root, r, data, quota(c)))


def validate_cancellation(e, receipt, status, proof):
    cid = e["id"]
    require(
        receipt["kind"] == "answer"
        and receipt["run_id"] == status["runId"] == e["run"]
        and proof["receipt"] == sha(encoded(receipt))
        and status["status"] in ("CANCELED", "CANCELLED")
        and status["cleanup"]["state"] == "completed"
        and proof["run"] == e["run"]
        and proof["id"] == cid
        and proof["intent"]
        and proof["stalled"] is True
        and proof["all_unfinished_stalled"] is True
    )
    cases = status.get("result") or status["progress"]["cases"]
    (item,) = (x for x in cases if x["id"] == cid)
    require(
        item["state"] in ("canceled", "cancelled", "failed")
        and all(
            item[k] and proof["before"][k] == proof["after"][k] == item[k]
            for k in ("sessionId", "taskId")
        )
        and all(proof[phase]["delivery"] is False for phase in ("before", "after"))
        and proof["after"]["cancelled"] is True
    )


def release(root, evidence):
    e = read(evidence)
    rows = ledger.manifest(root, BASE)
    recs = receipts(root)
    rid = e["run"]
    cid = e["id"]
    r = recs[rid]
    kind = r["kind"]
    s = ledger.Sample(**r["inputs"][cid]["sample"])
    released = root / "runs" / rid / (cid + ".released.json")
    owner = owners(root, recs, rows).get((kind, s))
    require(
        owner == rid or (owner is None and released.exists() and read(released) == e)
    )
    require(
        e["infra_confirmed"] is True
        and e["failure"]
        in (
            "congestion_cancel",
            "eviction",
            "oom",
            "image_pull",
            "daemon",
            "unrecoverable_guest",
            "verification_environment",
        )
    )
    proof = (root / e["proof"]).resolve()
    require(
        proof.is_relative_to(root)
        and proof.is_file()
        and sha(proof.read_bytes()) == e["sha256"]
    )
    status = abra.cli("status", rid, "--json")
    require(status["runId"] == rid and status["status"] in TERMINAL)
    if e["failure"] == "congestion_cancel":
        validate_cancellation(e, r, status, read(proof))
    folder = root / "runs" / rid
    require(not (root / s.path / "score.json").exists())
    if kind == "answer":
        require(
            e["no_valid_answer"] is True and e["failure"] != "verification_environment"
        )
        require(
            not (root / s.path / "answer.json").exists()
            and not (folder / (cid + ".archive.json")).exists()
        )
        from .archive import packet

        require(not (packet(root, s, kind) / rid / "archive.json").exists())
    else:
        from .grade import original

        answer = read(root / s.path / "answer.json")["artifacts"]
        original(root, s, answer, "answer")
        require(e["archive_sha256"] == answer["archive_sha256"])
        archived = folder / (cid + ".archive.json")
        if archived.exists():
            _, files = original(root, s, read(archived), "verify")
            require(
                int(files.get("exit-code", b"-1")) != 124 and "reward.json" not in files
            )
        verified = root / s.path / "verification.json"
        if verified.exists():
            require(archived.exists() and read(verified) == read(archived))

    attempts = sum(
        m["sample"] == vars(s)
        for x in recs.values()
        if x["kind"] == kind
        for m in x["inputs"].values()
    )
    require(attempts <= 2)
    rejected = root / "quarantine" / s.path / "incident.json"
    prior = folder / (cid + ".quarantine.json")
    if rejected.exists() or prior.exists():
        incident = read(rejected if rejected.exists() else prior)
        key = incident["incident"]["key"]
        require(
            incident["sample"] == vars(s)
            and (
                key
                in (
                    [stage, rid + "/" + cid, s.dataset]
                    for stage in ("archive", "audit")
                )
                or (kind == "verify" and key == ["grade", str(s.path)])
            )
            and not (root / "decisions.json").exists()
            and not (root / "retirement.json").exists()
        )
        # A live circuit breaker would restore this incident on restart.
        hold = root / "answer-holds" / s.dataset
        require(not hold.exists() or read(hold)["sample"] != vars(s))
        freeze(prior, incident)
    if kind == "verify" and verified.exists():
        verified.rename(folder / (cid + ".superseded.json"))
    freeze(released, e)
    if prior.exists():
        rejected.unlink(missing_ok=True)


def failed_container(root, sample, receipt, cid):
    """Prove a quarantined guest is gone without granting a score or a retry."""
    from .archive import packet

    rid, kind = receipt["run_id"], receipt["kind"]
    folder = root / "runs" / rid
    incident = read(root / "quarantine" / sample.path / "incident.json")
    detail = incident["incident"]
    require(
        receipt["inputs"][cid]["sample"] == incident["sample"] == vars(sample)
        and detail["stage"] in ("archive", "audit")
        and detail["key"] == [detail["stage"], rid + "/" + cid, sample.dataset]
    )
    (item,) = [v for v in read(folder / "observed.json")["cases"] if v["id"] == cid]
    require(
        item["state"] == "failed"
        and item["finished"] is True
        and item["sample"] == sample.index
        and item["sessionId"]
        and item["taskId"]
    )
    raw = (packet(root, sample, kind) / rid / "archive.json").read_bytes()
    archive = json.loads(raw)
    r = archive["receipt"]
    require(
        r["instance_id"] == sample.case
        and r["execution_env"] == "dind"
        and r["status"] == "finished"
        and r["kill_ok"] is True
        and not any(
            archive[k]
            for k in ("wire", "calls", "assistants", "http_attempts", "tools")
        )
    )
    identity = dict(
        run=rid,
        session=item["sessionId"],
        task=item["taskId"],
        execution=item.get("executionId"),
    )
    if kind == "answer":
        require(
            read(folder / (cid + ".origin.json")) == identity
            and archive["source"]["session"] == identity["session"]
            and archive["source"]["task"] == identity["task"]
            and not r["export_ok"]
            and not archive["ready_matches"]
            and not archive["ready_conflict"]
        )
    else:
        require(kind == "verify" and r["model_requests"] == 0)
    proof = folder / (cid + ".archive.json")
    if kind == "verify" or detail["stage"] == "audit" or proof.exists():
        data = read(proof)
        require(
            data["archive_sha256"] == sha(raw)
            and all(data["identity"][key] == value for key, value in identity.items())
        )
    return sha(raw)


def retire(root, metrics):
    from concurrent.futures import ThreadPoolExecutor

    from .grade import original

    c = read(root / "config.json")
    activate_mode(root, c)
    from .decisions import effective

    rows = ledger.manifest(root, BASE, archived=True)
    final = effective(root, rows)
    if final is None:
        require(not any((root / "quarantine").glob("*/*/*/incident.json")))
        ledger.require_scored(root, BASE, metrics)
    else:
        ledger.summary(root, BASE, metrics, rows=rows)
        require(all(v["result"] or v["review"].get("issue") for v in final.values()))
    recs = receipts(root)
    active = owners(root, recs, rows)
    require(not list((root / "holds").glob("*")))
    abra.preflight(c)
    if strict(c) or c.get("monitor_inventory"):
        runs = abra.cli("list", "--all")
    else:
        runs = []
        for rid in recs:
            status = abra.cli("status", rid, "--json")
            require(status["runId"] == rid)
            runs.append(dict(runId=rid, status=status["status"]))
    states = {r["runId"]: r["status"] for r in runs}
    require(len(states) == len(runs))
    peers, unknown = external_runs(root, recs, runs)
    observed_at = abra.now()

    failed = {}

    def pending(s):
        path = root / "quarantine" / s.path / "incident.json"
        require(
            final is not None
            and final[s]["state"] == "audited_pending"
            and path.exists()
        )

    for rid, r in recs.items():
        folder = root / "runs" / rid
        require(states.get(rid) in TERMINAL and (folder / "settled.json").exists())
        for cid in r["ids"]:
            if not (
                (folder / (cid + ".validated.json")).exists()
                or (folder / (cid + ".released.json")).exists()
            ):
                s = ledger.Sample(**r["inputs"][cid]["sample"])
                pending(s)
                kind = r["kind"]
                require(active[kind, s] == rid)
                if kind == "verify" or rows[s]["backend"] == "dind":
                    failed[kind, s] = failed_container(root, s, r, cid)

    def verify_settlement(s):
        ans_path = root / s.path / "answer.json"
        if not ans_path.exists():
            pending(s)
            require(rows[s]["backend"] == "local" or ("answer", s) in failed)
            require(("verify", s) not in active)
            return
        answer = read(ans_path)
        require(active["answer", s] == answer["identity"]["run"])

        def settled(proof, kind):
            archive, _ = original(root, s, proof, kind)
            receipt = archive["receipt"]
            if receipt.get("execution_env") == "dind":
                require(receipt.get("kill_ok") is True)

        settled(answer["artifacts"], "answer")
        verified = root / s.path / "verification.json"
        if ("verify", s) in active and ("verify", s) not in failed:
            proof = read(verified)
            require(proof["identity"]["run"] == active["verify", s])
            settled(proof, "verify")
        else:
            require(not verified.exists())

    with ThreadPoolExecutor(6) as pool:
        list(pool.map(verify_settlement, rows))
    require(not list(root.glob("resources/*/templates.json")))
    if not (root / "retirement.json").exists():
        freeze(
            root / "retirement.json",
            dict(
                at=abra.now(),
                readback=True,
                readback_at=observed_at,
                outside_active=len(unknown)
                if strict(c) or c.get("monitor_inventory")
                else None,
                cloud_delete_calls=0,
                failed_container_archives=sorted(failed.values()),
            ),
        )
