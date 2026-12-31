"""Persist single-evaluation capacity changes independently of the frozen protocol."""

from general_rollout.abra.abra import now, require
from general_rollout.paths import SetupError

from .files import freeze, read
from .ledger import locked

LANES = ("slots", "judge_slots", "verification_slots")


def updated(previous, changes):
    if not changes or changes.keys() - previous.keys():
        raise SetupError("请至少指定一项要调整的并发")
    for lane, n in changes.items():
        flag = "--" + lane.replace("_", "-")
        if previous[lane] is None:
            raise SetupError(f"本次评测未使用 {flag}")
        if type(n) is not int or n <= 0:
            raise SetupError(f"{flag} 必须是正整数")
    return previous | changes


def current(root, config):
    values = {k: config[k] for k in LANES}
    history = sorted((root / "scaling").glob("*.json"))
    if history:
        manifest = read(root / "manifest.sha256")
        for i, path in enumerate(history, 1):
            row = read(path)
            require(
                path.stem == f"{i:012d}"
                and row["manifest"] == manifest
                and row["before"] == values
            )
            values = updated(values, row["changes"])
            require(values == row["after"])
    return values


def scale(root, **requested):
    changes = {k: v for k, v in requested.items() if v is not None}
    if not (root / "manifest.sha256").is_file():
        raise SetupError("评测尚未完成初始化")
    folder = root / "scaling"
    with locked(folder):
        if any(
            (root / p).exists()
            for p in ("decisions.json", "evaluation.json", "retirement.json")
        ):
            raise SetupError("评测已结束，不能调整并发")
        previous = current(root, read(root / "config.json"))
        target = updated(previous, changes)
        i = len(list(folder.glob("*.json"))) + 1
        record = dict(
            at=now(),
            manifest=read(root / "manifest.sha256"),
            before=previous,
            changes=changes,
            after=target,
        )
        freeze(folder / f"{i:012d}.json", record)
        return dict(name=root.name, **record)
