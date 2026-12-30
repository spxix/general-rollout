"""Render only aggregate metrics. Never include answers, prompts or run identities."""

from html import escape as esc
from pathlib import Path

NAMES = {
    "aa": "AA-Omniscience",
    "aa_lcr": "AA-LCR",
    "mmmu_pro": "MMMU-Pro",
    "ifbench": "IFBench",
    "office": "OfficeQA Pro",
    "automation": "AutomationBench",
    "deepswe": "DeepSWE",
    "browsecomp": "BrowseComp-Plus",
    "arxivmath": "ArXivMath",
    "apex": "Apex 2025",
    "hle_diamond": "HLE-Diamond",
}


def title(n):
    return NAMES.get(n, n)


def dimension(n, g):
    if n == "aa":
        counts = g["labels"]
        base = " · ".join(f"{k} {counts.get(k, 0)}" for k in "ABCD")
        return (
            base + f" · 规则零分 {g['scored'] - sum(counts.get(k, 0) for k in 'ABCD')}"
        )
    for k, label in [("strict", "严格"), ("exact", "精确")]:
        if g["percent"] and k in g["percent"]:
            return f"{label} {g['percent'][k]:.2f}%"
    return "—"


def score(n, g):
    if not g["percent"]:
        return "待定"
    metric = {"aa": "净分 ", "ifbench": "宽松 ", "office": "容差 1% "}.get(n, "")
    return metric + format(g["percent"]["score"], ".2f") + ("%" if n != "aa" else "")


def delta(g):
    return f"{g['delta']:+.2f}" if g.get("delta") is not None else "—"


def message(r):
    lines = [
        f"{r['model']} · {r['recipe']} · {len(r['order'])} 项",
        f"已判 {r['scored']} / {r['planned']} 题，未决 {r['planned'] - r['scored']} 题",
    ]
    for n in r["order"]:
        g = r["groups"][n]
        lines.append(f"{title(n)}  {score(n, g)}  ({g['scored']}/{g['planned']})")
    if "aa" in r["order"]:
        lines.append("AA 净分为每百题正确数减错误数。")
    return "\n".join(lines) + "\n"


def analysis(r):
    lines = [
        f"# {r['model']} · {r['recipe']}",
        "",
        f"共 {r['planned']} 题，已判 {r['scored']} 题。各项分开计分，未决项保留原分母并暂缓公布分数。",
        "",
    ]
    if "baseline" in r:
        lines.extend([f"变化列以 {r['baseline']} 为基线，按百分制分值相减。", ""])
    lines += [
        "| 基准 | 主指标 | 变化 | 已判 / 计划 | 补充指标 | 未决原因 |",
        "|---|---:|---:|---:|---|---|",
    ]
    for n in r["order"]:
        g = r["groups"][n]
        issues = "、".join(f"{k} × {v}" for k, v in g["issues"].items()) or "—"
        lines.append(
            f"| {title(n)} | {score(n, g)} | {delta(g)} | {g['scored']} / {g['planned']} | {dimension(n, g)} | {issues} |"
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
    for backend, label in [("dind", "工具任务"), ("local", "闭卷任务")]:
        for n in r["order"]:
            g = r["groups"][n]
            if g["backend"] != backend:
                continue
            change = f"<td>{delta(g)}</td>" if comparison else ""
            scores.append(f"""<tr><th>{esc(title(n))}<small>{label}</small></th>
            <td>{g["scored"]} / {g["planned"]}</td><td>{g["pending"]}</td>
            <td><b>{score(n, g)}</b></td>{change}<td class="{"empty" if dimension(n, g) == "—" else "detail"}">{dimension(n, g)}</td></tr>""")
    items = [(title(n), r["groups"][n]["lengths"]) for n in r["order"]]
    items.sort(
        key=lambda v: v[1]["mean"] if v[1]["mean"] is not None else -1, reverse=True
    )
    items.append(("全部样本", r["lengths"]))
    ceiling = max([1] + [v["mean"] or 0 for _, v in items])
    lengths = []
    for name, v in items:
        width = 100 * (v["mean"] or 0) / ceiling
        nums = "".join(
            "<td>" + (f"{v[k] / 1000:.2f}" if v[k] is not None else "—") + "</td>"
            for k in ("mean", "median", "p95")
        )
        lengths.append(f"""<tr><th>{esc(name)}</th><td>{v["count"]} / {v["count"] + v["missing"]}</td>
        <td class="bar"><span style="width:{width:.3f}%"></span></td>{nums}</tr>""")
    note = (
        "对照批次为 " + esc(r["baseline"]) + "，变化按百分制分值计算。"
        if comparison
        else ""
    )
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <title>{esc(r["name"])} · 通用评测</title><style>{css}</style>
    <main><header><small>GENERAL ROLLOUT &nbsp; / &nbsp; {esc(r["recipe"])}</small>
    <h1>{esc(r["model"])}</h1>{esc(r["name"])} · {len(r["order"])} 项 · 已判 {r["scored"]:,} / {r["planned"]:,} 题 · 未决 {r["planned"] - r["scored"]:,} 题</header>
    <h2>分项得分</h2><div><table><thead><tr><th>基准</th><th>已判 / 计划</th><th>未决</th><th>主指标</th>
    {"<th>变化</th>" if comparison else ""}<th>补充指标</th></tr></thead><tbody>{"".join(scores)}</tbody></table></div>
    <p>各项独立计分。未决项保留原分母，结果待定。{"AA 净分为每百题 A 数减 B 数，C、D 与规则零分均计 0。" if "aa" in r["order"] else ""}{note}</p>
    <h2>每题输出长度 <small>千 tokens</small></h2><div><table>
    <thead><tr><th>基准</th><th>有效 / 计划</th><th>均值对比</th><th>均值</th><th>中位数</th><th>P95</th></tr></thead>
    <tbody>{"".join(lengths)}</tbody></table></div>
    <p>每题逐轮累加可用输出量，1 千为 1,000 tokens。缺测 {r["lengths"]["missing"]} 题。全部样本按有效题汇总。</p>
    <footer>AbraNext · {esc(r["commit"][:12])}　 /　题单 · {esc(r["index_sha256"][:12])}</footer></main></html>"""
