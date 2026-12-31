"""Render only aggregate metrics. Never include answers, prompts or run identities."""

from html import escape as esc
from pathlib import Path

NAMES = {
    "aa": "AA-Omniscience",
    "aa_lcr": "AA-LCR",
    "mmmu_pro": "MMMU-Pro Vision-only",
    "ifbench": "IFBench",
    "office": "OfficeQA Pro",
    "automation": "AutomationBench",
    "deepswe": "DeepSWE",
    "browsecomp": "BrowseComp-Plus",
    "arxivmath": "ArXivMath",
    "apex": "Apex 2025",
    "hle_diamond": "HLE-Diamond",
}


ABILITIES = {
    "deepswe": "软件工程",
    "office": "检索问答",
    "browsecomp": "检索问答",
    "automation": "通用智能体",
    "apex": "数学推理",
    "arxivmath": "数学推理",
    "hle_diamond": "知识与推理",
    "aa": "知识与推理",
    "mmmu_pro": "多模态理解",
    "ifbench": "指令遵循",
    "aa_lcr": "长上下文",
}


def by_ability(order):
    groups = {}
    for name in order:
        groups.setdefault(ABILITIES.get(name, "其他"), []).append(name)
    return [n for names in groups.values() for n in names]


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
            return (
                f"{label} {g['percent'][k]:.2f}% · {g['totals'][k]:g} / {g['planned']}"
            )
    return "—"


def score(n, g):
    if not g["percent"]:
        return "待定"
    metric = {"aa": "净分 ", "ifbench": "宽松 ", "office": "容差 1% "}.get(n, "")
    fmt = "+.2f" if n == "aa" else ".2f"
    return metric + format(g["percent"]["score"], fmt) + "%"


def delta(g):
    return f"{g['delta']:+.2f}" if g.get("delta") is not None else "—"


def message(r):
    lines = [
        f"{r['model']} · {r['recipe']} · {r['repo']}@{r['commit'][:12]} · {len(r['order'])} 项",
        f"已判 {r['scored']} / {r['planned']} 题，未决 {r['planned'] - r['scored']} 题",
    ]
    for n in r["order"]:
        g = r["groups"][n]
        lines.append(f"{title(n)}  {score(n, g)}  ({g['scored']}/{g['planned']})")
    if "aa" in r["order"]:
        lines.append("AA 净分为每百题正确数减错误数。")
    return "\n".join(lines) + "\n"


def baseline(r):
    ref = r["baseline_target"]
    return f"{r['baseline']}（{ref['repo']}@{ref['commit'][:12]}）"


def analysis(r):
    lines = [
        f"# {r['model']} · {r['recipe']} · {r['repo']}@{r['commit'][:12]}",
        "",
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
            f"| {title(n)} | {ABILITIES.get(n, '其他')} | {score(n, g)} | {delta(g)} | {g['scored']} / {g['planned']} | {dimension(n, g)} | {issues} |"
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
                if n == "aa"
                else f"{net:g} / {g['planned']}"
            )
        ability = ABILITIES.get(n, "其他")
        mode = "工具" if g["backend"] == "dind" else "闭卷"
        scores.append(f"""<tr><th scope="row">{esc(title(n))}<small>{ability} · {mode}</small></th>
        <td>{g["scored"]} / {g["planned"]}</td><td>{g["pending"]}</td>
        <td><b>{score(n, g)}</b><span class="ratio">{count}</span><small>{average}</small></td>{change}<td class="{"empty" if dimension(n, g) == "—" else "detail"}">{dimension(n, g)}</td></tr>""")
    items = [(n, r["groups"][n]["lengths"]) for n in r["order"]]
    items.sort(
        key=lambda v: v[1]["mean"] if v[1]["mean"] is not None else -1, reverse=True
    )
    items.append(("全部基准", r["lengths"]))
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
        lengths.append(f"""<tr><th scope="row">{esc(title(n))}<small>{ABILITIES.get(n, "—")}</small></th><td>{v["count"]} / {v["count"] + v["missing"]}</td>
        <td class="bar"><span style="width:{width:.3f}%"></span></td>{nums}</tr>""")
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
    <h1>{esc(r["model"])}</h1>{esc(r["name"])} · {len(r["order"])} 项 · 已判 {r["scored"]:,} / {r["planned"]:,} 题 · 未决 {r["planned"] - r["scored"]:,} 题{stamp}</header>
    <h2>分项得分</h2><div><table><thead><tr><th>基准</th><th>已判 / 计划</th><th>未决</th><th>主指标</th>
    {"<th>变化</th>" if comparison else ""}<th>补充指标</th></tr></thead><tbody>{"".join(scores)}</tbody></table></div>
    <p>各项独立计分。未决项保留原分母，结果待定。{"AA 净分率为（答对 A − 答错 B）/ 计划题数。部分正确 C、未尝试 D 和规则零分均计 0。" if "aa" in r["order"] else ""}{note}</p>
    <h2>每题输出长度 <small>1K = 1,000 tokens</small></h2><div><table>
    <thead><tr><th>基准</th><th>有效 / 计划</th><th>均值对比</th><th>均值</th><th>中位数</th><th>P95</th></tr></thead>
    <tbody>{"".join(lengths)}</tbody></table></div>
    <p>按 {esc(r["model"])} 逐轮返回的用量统计，{usage}。只计已判分作答，含思考和工具调用，不含工具返回与裁判。未纳入 {r["lengths"]["missing"]} 题。</p>
    <footer>{esc(r["repo"])} · {esc(r["commit"][:12])}　 /　题单 · {esc(r["index_sha256"][:12])}</footer></main></html>"""
