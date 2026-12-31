"""Choose ready samples up to full available capacity in caller order."""

import json

TERMINAL = {"COMPLETED", "FAILED", "CANCELED", "CANCELLED", "TIMED_OUT", "TERMINATED"}


def external_runs(out, config, own, runs):
    """Recognize only uniquely receipted sibling Runs returned by the platform."""
    peers, unknown = {}, []
    for run in runs:
        rid = run["runId"]
        if rid in own or run["status"] in TERMINAL:
            continue
        try:
            roots = [out.parent]
            for relative in config.get("verification_peer_dirs", []):
                base = (out.parent / relative).resolve()
                if not base.is_relative_to(out.parent.resolve()):
                    raise ValueError("invalid verification directory")
                roots.append(base)
            (path,) = (
                p for base in roots for p in base.glob(f"*/runs/{rid}/receipt.json")
            )
            sibling = path.parents[2]
            receipt = json.loads(path.read_bytes())
            other = json.loads((sibling / "config.json").read_bytes())
            if (
                sibling != out
                and (sibling.parent == out.parent or receipt["kind"] == "verify")
                and path.resolve() == path
                and receipt["run_id"] == rid
                and receipt["experiment"] == sibling.name
                and all(other[k] == receipt[k] for k in ("repo", "commit", "image"))
                and len(receipt["ids"]) == len(receipt["inputs"])
                and set(receipt["ids"]) == receipt["inputs"].keys()
                and receipt["ids"]
            ):
                peers[rid] = receipt
                continue
        except (OSError, ValueError, KeyError, TypeError):
            pass
        unknown.append(rid)
    return peers, unknown


def allocate(groups, free):
    chosen = []
    for name, pending in groups:
        if free <= 0:
            break
        take = pending[:free]
        if take:
            chosen.append((name, take))
            free -= len(take)
    return chosen


def capacities(config):
    """Only independent verification consumes additional sandboxes."""
    answers = config["slots"]
    verification = config["verification_slots"]
    checks = 0 if verification is None else verification
    return answers, checks, answers + checks


def service_capacity(config, judge):
    shared = judge is not None and judge["service"] == config["service"]
    return shared, config["slots"] + (config["judge_slots"] if shared else 0)


def dispatch(groups, pending, limits, busy, held):
    """Queued and uncertain receipts retain capacity in their own lane."""
    answers, checks, _ = limits
    return allocate(groups, max(0, answers - busy)), pending[: max(0, checks - held)]
