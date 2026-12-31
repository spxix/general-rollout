"""Render only aggregate metrics. Never include answers, prompts or run identities."""

from html import escape as esc
from pathlib import Path

from general_rollout.benchmarks import describe


def by_ability(order):
    groups = {}
    for name in order:
        groups.setdefault(describe(name).ability, []).append(name)
    return [n for names in groups.values() for n in names]


def title(n):
    return describe(n).title if n else "全部基准"


def dimension(n, g):
    order = getattr(describe(n), "label_order", ())
    if order:
        counts = g["labels"]
        base = " · ".join(f"{k} {counts.get(k, 0)}" for k in order)
        return (
            base + f" · 规则零分 {g['scored'] - sum(counts.get(k, 0) for k in order)}"
        )
    details = []
    for k, label in getattr(describe(n), "secondary", {}).items():
        if g["percent"] and k in g["percent"]:
            details.append(
                f"{label} {g['percent'][k]:.2f}% · {g['totals'][k]:g} / {g['planned']}"
            )
    return " · ".join(details) or "—"


def score(n, g):
    if not g["percent"]:
        return "待定"
    spec = describe(n)
    metric = getattr(spec, "metric", "")
    fmt = "+.2f" if getattr(spec, "signed", False) else ".2f"
    return (metric + " " if metric else "") + format(g["percent"]["score"], fmt) + "%"


def delta(g):
    return f"{g['delta']:+.2f}" if g.get("delta") is not None else "—"


def message(r):
    lines = [
        f"{r['provider']} / {r['model']} · {r['recipe']} · {r['repo']}@{r['commit'][:12]} · {len(r['order'])} 项",
        f"已判 {r['scored']} / {r['planned']} 题，未决 {r['planned'] - r['scored']} 题",
    ]
    for n in r["order"]:
        g = r["groups"][n]
        lines.append(f"{title(n)}  {score(n, g)}  ({g['scored']}/{g['planned']})")
    for n in r["order"]:
        if note := getattr(describe(n), "summary_note", None):
            lines.append(note)
    return "\n".join(lines) + "\n"


def baseline(r):
    ref = r["baseline_target"]
    model = f"{ref['provider']} / {ref['model']} · " if "provider" in ref else ""
    return f"{r['baseline']}（{model}{ref['repo']}@{ref['commit'][:12]}）"


def concurrency(r):
    proof = r["accounting"]["answer"]
    label = "作答并发峰值" if not proof["open"] else "作答并发峰值上界"
    return f"作答提交 {proof['submitted']:,} 次，{label} {proof['peak']:,}，结束时间缺测 {proof['open']:,} 次。"


def analysis(r):
    lines = [
        f"# {r['provider']} / {r['model']} · {r['recipe']} · {r['repo']}@{r['commit'][:12]}",
        "",
        concurrency(r),
        f"共 {r['planned']} 题，已判 {r['scored']} 题。各项分开计分，未决项保留原分母并暂缓公布分数。",
        "",
    ]
    if "baseline" in r:
        lines.extend([f"变化列以 {baseline(r)} 为基线，按百分制分值相减。", ""])
    lines += [
        "| 基准 | 能力分类 | 主指标 | 变化 | 已判 / 计划 | 补充指标 | 未决原因 |",
        "|---|---|---:|---:|---:|---|---|",
    ]
    for n in by_ability(r["order"]):
        g = r["groups"][n]
        issues = "、".join(f"{k} × {v}" for k, v in g["issues"].items()) or "—"
        lines.append(
            f"| {title(n)} | {describe(n).ability} | {score(n, g)} | {delta(g)} | {g['scored']} / {g['planned']} | {dimension(n, g)} | {issues} |"
        )
    lines += ["", "## 裁决分布", ""]
    for n in r["order"]:
        labels = r["groups"][n]["labels"]
        lines.append(
            f"- {title(n)}  " + "、".join(f"{k} × {v}" for k, v in labels.items())
        )
    lines += [
        "",
        "[输出长度与覆盖率](summary.html) · [汇总数据](report.json) · [脱敏明细](report-samples.json)",
        "",
    ]
    return "\n".join(lines)


def page(r):
    css = Path(__file__).with_name("style.css").read_text()
    comparison = "baseline" in r
    scores = []
    for n in by_ability(r["order"]):
        g = r["groups"][n]
        change = f"<td>{delta(g)}</td>" if comparison else ""
        mean = g["lengths"]["mean"]
        average = f"平均 {mean / 1000:.1f}K" if mean is not None else "长度缺测"
        count = ""
        if g["percent"]:
            net = g["totals"]["score"]
            count = (
                f"{net:+g} / {g['planned']}"
                if getattr(describe(n), "signed", False)
                else f"{net:g} / {g['planned']}"
            )
        ability = esc(describe(n).ability)
        mode = "工具" if g["backend"] == "dind" else "闭卷"
        scores.append(f"""<tr><th scope="row">{esc(title(n))}<small>{ability} · {mode}</small></th>
        <td>{g["scored"]} / {g["planned"]}</td><td>{g["pending"]}</td>
        <td><b>{esc(score(n, g))}</b><span class="ratio">{count}</span><small>{average}</small></td>{change}<td class="{"empty" if dimension(n, g) == "—" else "detail"}">{esc(dimension(n, g))}</td></tr>""")
    items = [(n, r["groups"][n]["lengths"]) for n in r["order"]]
    items.sort(
        key=lambda v: v[1]["mean"] if v[1]["mean"] is not None else -1, reverse=True
    )
    items.append((None, r["lengths"]))
    total = r["lengths"]["total"]
    usage = f"共 {total:,} 个输出 token" if total is not None else "输出用量缺测"
    ceiling = max([1] + [v["mean"] or 0 for _, v in items])
    lengths = []
    for n, v in items:
        width = 100 * (v["mean"] or 0) / ceiling
        nums = "".join(
            "<td>" + (f"{v[k] / 1000:.1f}K" if v[k] is not None else "—") + "</td>"
            for k in ("mean", "median", "p95")
        )
        lengths.append(f"""<tr><th scope="row">{esc(title(n))}<small>{esc(describe(n).ability) if n else "—"}</small></th><td>{v["count"]} / {v["count"] + v["missing"]}</td>
        <td class="bar"><span style="width:{width:.3f}%"></span></td>{nums}</tr>""")
    score_notes = "".join(
        esc(getattr(describe(n), "score_note", "")) for n in r["order"]
    )
    date = (r.get("observed_at") or "")[:10]
    stamp = f" <time>{esc(date)} UTC</time>" if date else ""
    note = (
        "对照批次为 " + esc(baseline(r)) + "，变化按百分制分值计算。"
        if comparison
        else ""
    )
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <title>{esc(r["name"])} · 通用评测</title><style>{css}</style>
    <main><header><small>GENERAL ROLLOUT &nbsp; / &nbsp; {esc(r["recipe"])}</small>
    <h1>{esc(r["provider"])} / {esc(r["model"])}</h1>{esc(r["name"])} · {len(r["order"])} 项 · 已判 {r["scored"]:,} / {r["planned"]:,} 题 · 未决 {r["planned"] - r["scored"]:,} 题{stamp}<br>{esc(concurrency(r))}</header>
    <h2>分项得分</h2><div><table><thead><tr><th>基准</th><th>已判 / 计划</th><th>未决</th><th>主指标</th>
    {"<th>变化</th>" if comparison else ""}<th>补充指标</th></tr></thead><tbody>{"".join(scores)}</tbody></table></div>
    <p>各项独立计分。未决项保留原分母，结果待定。{score_notes}{note}</p>
    <h2>每题输出长度 <small>1K = 1,000 tokens</small></h2><div><table>
    <thead><tr><th>基准</th><th>有效 / 计划</th><th>均值对比</th><th>均值</th><th>中位数</th><th>P95</th></tr></thead>
    <tbody>{"".join(lengths)}</tbody></table></div>
    <p>按 {esc(r["model"])} 逐轮返回的用量统计，{usage}。只计已判分作答，含思考和工具调用，不含工具返回与裁判。未纳入 {r["lengths"]["missing"]} 题。</p>
    <footer>{esc(r["repo"])} · {esc(r["commit"][:12])}　 /　题单 · {esc(r["index_sha256"][:12])}</footer></main></html>"""
