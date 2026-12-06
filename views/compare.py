import html

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from src.storage import list_runs, run_label
from src.scenarios import SCENARIOS, scenario_name
from src.ui import (DIM_JUDGE, INK, INK_3, OTHER_COLOR, TREND_COLORS, apply_theme, card, card_title, case_index, code_label,
                    criteria_status, dimension_rates, launch_metrics, page_header, rows_for_run, stat, stat_row, style_fig)

apply_theme()
page_header("版本对比", "对比同一场景两个版本的评测结果：<b>修好了哪些</b>、<b>有没有带坏原本正常的用例</b>，以及主因随版本的变化",
            stage="回归")

with card("pick"):
    st.html(card_title("选择对比对象"))
    c0, c1, c2 = st.columns([1, 1.5, 1.5])
    sid = c0.selectbox("场景", list(SCENARIOS), format_func=scenario_name, key="cmp_scenario")
    runs = [r for r in list_runs() if r.get("scenario") == sid and r.get("source") != "import"]
    if len(runs) < 2:
        st.info(f"「{scenario_name(sid)}」场景至少需要两次评测结果才能对比。先跑一次基线版本，优化后再跑一次，在这里对比。")
        st.stop()
    labels = [run_label(r) for r in runs]
    ia = c1.selectbox("基线版本 A", range(len(runs)), index=1, format_func=lambda i: labels[i])
    ib = c2.selectbox("对比版本 B", range(len(runs)), index=0, format_func=lambda i: labels[i])
A, B = {r["用例"]: r for r in rows_for_run(runs[ia])}, {r["用例"]: r for r in rows_for_run(runs[ib])}
CASES = case_index(runs[ib])
common = [c for c in CASES if c in A and c in B]


def rate(rs, key=lambda r: r["success"] is True):
    return sum(key(r) for r in rs) / len(rs) if rs else 0


common = [c for c in common if not A[c]["invalid"] and not B[c]["invalid"]]   # 任一版本为无效用例则不参与对比
ra, rb = [A[c] for c in common], [B[c] for c in common]
la, lb = launch_metrics([r for r in ra if r["success"] is not None]), launch_metrics([r for r in rb if r["success"] is not None])
fixed = [c for c in common if A[c]["success"] is False and B[c]["success"] is True]
broken = [c for c in common if A[c]["success"] is True and B[c]["success"] is False]


items = [("success_rate", "Agent 成功率", True), ("p0_count", "P0 严重错误", False),
         ("transfer_rate", "转人工率", False), ("phrase_rate", "标准转接话术使用率", True)]
with card("metrics"):
    st.html(card_title("核心指标（B 相对 A）", f"基于两个版本共同包含的 {len(common)} 条用例，不含任一版本中的无效用例"))
    cells = []
    for key, label, up_good in items:
        v, v0 = lb[key], la[key]
        ok, target = criteria_status(key, v)
        if key == "p0_count":
            value, d = f"{v}", v - v0
            delta = "持平" if d == 0 else f"{'↑' if d > 0 else '↓'} {abs(d)}"
        else:
            value = "—" if v is None else f"{v:.0%}"
            d = None if v is None or v0 is None else round((v - v0) * 100)
            delta = "" if d is None else ("持平" if d == 0 else f"{'↑' if d > 0 else '↓'} {abs(d)} pt")
        good = d is None or d == 0 or (d > 0) == up_good
        a_txt = "—" if v0 is None else (f"{v0}" if key == "p0_count" else f"{v0:.0%}")
        std = "达标" if ok else "未达标" if ok is False else "—"
        cells.append(stat(label, value, f"A 版本 {a_txt} · 上线标准 {target.replace('目标 ', '')}（{std}）",
                          tag=(("good" if good else "bad"), delta) if delta else None,
                          unit="条" if key == "p0_count" else ""))
    stat_row(cells)
    stat_row([stat("修好", len(fixed), "A 失败 → B 成功", unit="条", tag=("good", "修复") if fixed else None),
              stat("新坏", len(broken), "A 成功 → B 失败", unit="条", tag=("bad", "需关注") if broken else None)])

with card("dims"):
    st.html(card_title("各维度通过率对比", "按自动评测统计；不适用的会话不计入分母"))
    da, db = dimension_rates(ra), dimension_rates(rb)
    fmt = lambda x: "—" if x[0] is None else f"{x[0]:.0%}（{x[1]}/{x[2]}）"  # noqa: E731
    chg = lambda a, b: "—" if a[0] is None or b[0] is None else f"{(b[0] - a[0]) * 100:+.0f} pt"  # noqa: E731
    st.dataframe(pd.DataFrame([{"维度": d, "由谁判定": DIM_JUDGE[d], "A 基线": fmt(da[d]), "B 对比": fmt(db[d]), "变化": chg(da[d], db[d])}
                               for d in da]), hide_index=True, width="stretch")

# ---------- 主因变化趋势 ----------
with card("trend"):
    st.html(card_title("主因变化趋势", "每条线是一种主因的失败条数<span class='q' title='每条线是一种主因，看它在各版本中是变多还是变少。最多显示 4 种主因，其余合并为「其他」。注意：不同批次的用例数可能不同（如新增了用例），条数之间不是严格的同口径比较。'>?</span>"))
    order = sorted(range(len(runs)), key=lambda i: runs[i]["created_at"])
    picked = st.multiselect("参与对比的批次（按时间先后排列）", order, default=sorted({ia, ib}, key=order.index),
                            format_func=lambda i: labels[i], key="trend_runs")
    picked = sorted(picked, key=order.index)
    if len(picked) < 2:
        st.caption("至少选择两个批次。")
    else:
        per_run = []
        for i in picked:
            fails = [r for r in rows_for_run(runs[i]) if r["success"] is False and not r["invalid"] and r["主因"]]
            cnt = {}
            for r in fails:
                cnt[r["主因"]] = cnt.get(r["主因"], 0) + 1
            per_run.append(cnt)
        total = {}
        for cnt in per_run:
            for k, v in cnt.items():
                total[k] = total.get(k, 0) + v
        top = sorted(total, key=lambda k: -total[k])[:len(TREND_COLORS)]   # 最多 4 条线，其余合并为"其他"
        series = [(code_label(k), [c.get(k, 0) for c in per_run], TREND_COLORS[j]) for j, k in enumerate(top)]
        rest = [sum(v for k, v in c.items() if k not in top) for c in per_run]
        if any(rest):
            series.append(("其他", rest, OTHER_COLOR))
        xs = [f"{runs[i]['name']}<br>{runs[i]['created_at'][5:]}" for i in picked]
        fig = go.Figure()
        for name, ys, color in series:
            fig.add_trace(go.Scatter(
                x=xs, y=ys, name=name, mode="lines+markers+text", line=dict(color=color, width=2),
                marker=dict(size=9, color=color, line=dict(color="#ffffff", width=2)),
                text=[""] * (len(ys) - 1) + [f"  {name} {ys[-1]}"], textposition="middle right",
                textfont=dict(color=INK, size=12), cliponaxis=False,
                hovertemplate=f"{name}：%{{y}} 条<extra></extra>"))
        ymax = max(max(ys) for _, ys, _ in series) if series else 1
        fig.update_layout(hovermode="x unified", margin=dict(r=170))
        fig.update_yaxes(dtick=1, rangemode="tozero", range=[0, ymax + 0.6], title="失败条数")
        fig.update_xaxes(title=None)
        st.plotly_chart(style_fig(fig, height=360), width="stretch")

with card("cases"):
    st.html(card_title("逐条变化"))
    status = lambda r: {True: "成功", False: "失败", None: "待判定"}[r["success"]]  # noqa: E731
    tbl = pd.DataFrame([{
        "用例": c, "标题": CASES[c]["title"], "A": status(A[c]), "B": status(B[c]),
        "变化": "修好" if c in fixed else "新坏" if c in broken else "持平",
        "A 主因": code_label(A[c]["主因"]) if A[c]["主因"] else "—", "B 主因": code_label(B[c]["主因"]) if B[c]["主因"] else "—",
    } for c in common])
    only_changed = st.toggle("只看有变化的用例", value=True)
    if only_changed:
        tbl = tbl[tbl["变化"] != "持平"]
    if tbl.empty:
        st.caption("两个版本之间没有结论发生变化的用例。")
    else:
        st.dataframe(tbl.style.map(lambda v: "color:#00a854;font-weight:600" if v == "修好"
                                   else "color:#f54a45;font-weight:600" if v == "新坏" else "", subset=["变化"]),
                     hide_index=True, width="stretch")
