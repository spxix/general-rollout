"""Rebuild all output formats from the same sealed decisions, without network calls."""

import json
from collections import Counter
from math import ceil
from statistics import mean, median

from general_rollout.abra.abra import recorded_repo
from general_rollout.engine import archive, decisions, ledger, timing
from general_rollout.engine.files import encoded, read, sha, write
from general_rollout.engine.run import metrics
from general_rollout.paths import BASE, RECIPES, SetupError

from . import render


def output_tokens(root, sample, row):
    """Use the evaluated model's output usage, once per response."""
    if not row["archive_verified"]:
        return None
    path = (
        archive.packet(root, sample, "answer") / row["identity"]["run"] / "archive.json"
    )
    raw = path.read_bytes()
    if sha(raw) != row["archive_sha256"]:
        raise SetupError("归档摘要与裁决不符")
    trace = json.loads(raw)
    replies = (d for kind, d in trace["wire"] if kind == "abra.response")
    counted = []
    for turn, wire in zip(trace["assistants"], replies):
        if turn["model"] != row["teacher"]["model"] or turn["thinkingLevel"] != "max":
            raise SetupError("归档模型或思考设置不符")
        usage = turn.get("usage") or {}
        prompt = wire.get("prompt_tokens")
        parts = [usage.get(k) for k in ("input", "cacheRead", "cacheWrite")]
        if prompt is None and all(type(n) is int and n >= 0 for n in parts):
            prompt = sum(parts)
        tokens = wire.get("completion_tokens")
        if tokens is None:
            tokens = usage.get("output")
        if type(tokens) is not int or tokens < 0:
            continue
        # Failed requests can carry an all-zero placeholder. A positive output
        # count is usable even when a provider omits its input count.
        if tokens > 0 or (type(prompt) is int and prompt > 0):
            counted.append(tokens)
    return sum(counted) if counted else None


def lengths(values):
    valid = sorted(v for v in values if v is not None)
    return dict(
        count=len(valid),
        total=sum(valid) if valid else None,
        missing=len(values) - len(valid),
        mean=mean(valid) if valid else None,
        median=median(valid) if valid else None,
        p95=valid[ceil(0.95 * len(valid)) - 1] if valid else None,
    )


def compare(report, previous):
    if any(
        report[k] != previous.get(k)
        for k in ("recipe", "protocol", "index_sha256", "order", "alignment")
    ):
        raise SetupError("对照报告的协议、题序或材料不一致")
    for name, group in report["groups"].items():
        other = previous["groups"][name]
        if group["planned"] != other["planned"]:
            raise SetupError("对照报告的计分分母不一致")
        group["delta"] = None
        if group["percent"] and other["percent"]:
            group["delta"] = group["percent"]["score"] - other["percent"]["score"]
    report["baseline"] = previous["name"]
    report["baseline_target"] = {
        k: previous[k]
        for k in ("repo", "commit", "image", "provider", "model")
        if k in previous
    }


def report_packages(recipe, order, rows):
    """Resolve archived IDs by verified material content only for rendering and metrics."""
    if not recipe.isidentifier():
        raise SetupError("配方名称无效")
    names = {name: name for name in order}
    missing = [
        name
        for name in order
        if not (BASE / "benchmarks" / name / "source.lock.json").is_file()
    ]
    if not missing:
        return names
    inventory = read(RECIPES / recipe / "inventory.json")["datasets"]
    for name in missing:
        records = [
            meta
            for sample, meta in rows.items()
            if sample.dataset == name and sample.index == 1
        ]
        digest = sha(encoded(records))
        matches = [
            key for key, info in inventory.items() if info["materials_sha256"] == digest
        ]
        if len(matches) != 1:
            raise SetupError("封存材料无法唯一匹配基准，请用原批次的代码版本生成报告")
        names[name] = matches[0]
    if len(set(names.values())) != len(order):
        raise SetupError("多个封存基准指向同一份材料")
    return names


def generate(root, baseline=None):
    rows = ledger.manifest(root, BASE, archived=True)
    final = decisions.effective(root, rows)
    if final is None:
        raise SetupError("复核完成后才能生成报告")
    from general_rollout.engine import accounting

    verified = accounting.audit(root, rows, final)
    if (root / "accounting.sha256").is_file() and sha(encoded(verified)) != read(
        root / "accounting.sha256"
    ):
        raise SetupError("提交与重试记录在复核后发生变化")
    c = read(root / "config.json")
    schedule = read(root / "schedule.json")
    order = schedule["order"]
    packages = report_packages(c["recipe"], order, rows)
    declared = metrics(packages.values())
    result = ledger.summary(
        root,
        BASE,
        {key: declared[name] for key, name in packages.items()},
        rows=rows,
        packages=packages,
    )
    groups = result["groups"]
    samples = []
    for s, row in final.items():
        score = row["result"]
        samples.append(
            dict(
                dataset=s.dataset,
                sample_sha256=row["sample_sha256"],
                state=row["state"],
                score=row["score"],
                label=score["label"] if score else None,
                issue=None if score else row["review"]["issue"],
                output_tokens=output_tokens(root, s, row) if score else None,
            )
        )
    for n, g in groups.items():
        selected = [x for x in samples if x["dataset"] == n]
        g["lengths"] = lengths([x["output_tokens"] for x in selected])
        g["issues"] = Counter(x["issue"] for x in selected if x["issue"])
    last = root / "status.json"
    report = dict(
        observed_at=read(last).get("at") if last.exists() else None,
        name=root.name,
        recipe=c["recipe"],
        provider=c["service"],
        model=c["model"],
        order=order,
        protocol=c["protocol_sha256"],
        index_sha256=c["index_sha256"],
        alignment=read(root / "alignment.json"),
        repo=recorded_repo(c),
        commit=c["commit"],
        image=c["image"],
        decisions=read(root / "decisions.sha256"),
        planned=len(rows),
        scored=sum(g["scored"] for g in groups.values()),
        groups=groups,
        capacity=timing.timeline(root),
        accounting=verified,
        lengths=lengths([x["output_tokens"] for x in samples]),
    )
    if "judge" in schedule:
        judge = schedule["judge"]
        report["judge"] = dict(provider=judge["service"], model=judge["model"])
    if baseline:
        compare(report, read(baseline))
    display = dict(
        report,
        order=[packages[n] for n in order],
        groups={packages[n]: groups[n] for n in order},
    )
    files = {
        "report.json": encoded(report),
        "report-samples.json": encoded(samples),
        "summary.html": render.page(display).encode(),
        "analysis.md": render.analysis(display).encode(),
        "feishu.md": render.message(display).encode(),
    }
    for name, data in files.items():
        write(root / name, data, replace=True)
    return dict(
        name=root.name,
        provider=c["service"],
        model=c["model"],
        planned=len(rows),
        scored=report["scored"],
        summary=str(root / "summary.html"),
    )
