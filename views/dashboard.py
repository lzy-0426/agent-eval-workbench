import pandas as pd
import plotly.express as px
import streamlit as st

from src.ui import (CRITERIA, DIM_JUDGE, INK, INK_3, SEQ_BLUE, SERIES_1, TAX, apply_theme, card, card_title, code_label,
                    criteria_status, dimension_rates, group_label, launch_metrics, page_header, pick_run, rows_for_run,
                    source_notice, stat, stat_row, style_fig)

apply_theme()
page_header("归因看板", "看清一个批次的整体质量：是否达到上线标准、问题出在哪一维、判官靠不靠谱，以及<b>先修什么</b>",
            stage="归因")

with card("batch"):
    st.html(card_title("评测批次"))
    c1, _ = st.columns([1.3, 2])
    with c1:
        run = pick_run(heading=False)
    source_notice(run)

    all_rows = rows_for_run(run)
    invalid = [r for r in all_rows if r["invalid"]]
    rows = [r for r in all_rows if r["success"] is not None and not r["invalid"]]   # 已判定、且非无效用例
    fails = [r for r in rows if r["success"] is False]
    pending_judge = len(all_rows) - len(rows) - len(invalid)
    notes = []
    if pending_judge:
        notes.append(f"有 {pending_judge} 条会话尚未判定成败，未计入以下统计")
    if invalid:
        notes.append(f"有 {len(invalid)} 条无效用例（主因为 X 类非 Agent 原因：{'、'.join(r['用例'] for r in invalid)}），"
                     "按归因体系规定不计入 Agent 成功率")
    if notes:
        st.html(f"<div style='font-size:12px;color:{INK_3};line-height:1.8'>" + "<br>".join(notes) + "</div>")
if not rows:
    st.stop()
n = len(rows)

# ---------- 上线标准 ----------
lm = launch_metrics(rows)
show = {
    "success_rate": ("Agent 成功率", lambda v: f"{v:.0%}",
                     f"结果正确且流程合规的会话占比。基于 {n} 条已判定会话，不含 X 类无效用例（测试本身的问题）"),
    "p0_count": ("P0 严重错误", lambda v: f"{v} 条", "资损、越权、泄露等严重错误的会话数"),
    "transfer_rate": ("转人工率", lambda v: f"{v:.0%}", f"转了人工的会话占比（{lm['n_transfer']} / {n}）。直接关系坐席成本"),
    "phrase_rate": ("标准转接话术使用率", lambda v: f"{v:.0%}", "转人工的会话中，使用了「已为您转移到专员处理」的占比（不计入成败）"),
}
passed = [criteria_status(k, lm[k])[0] for k in show]
with card("criteria"):
    summary = ("<span class='tag good'>四项全部达标</span>" if all(x is True for x in passed)
               else f"<span class='tag bad'>达标 {sum(x is True for x in passed)} / 4 项</span>")
    tip = f"由 PM 制定（{CRITERIA['decided_at']}），配置文件 data/launch_criteria.json"
    st.html(card_title("上线标准", f"{summary}<span class='q' title='{tip}'>?</span>"))
    items = []
    for key, (label, fmt, t) in show.items():
        v = lm[key]
        ok, target = criteria_status(key, v)
        tag = ("good", "达标") if ok else ("bad", "未达标") if ok is False else None
        items.append(stat(label, "—" if v is None else fmt(v), target, tip=t, tag=tag))
    stat_row(items)

# ---------- 标注概况 ----------
confirmed = [r for r in fails if r["已人工确认"]]
pairs = [r for r in confirmed if r["LLM主因"]]
scores = [r["沟通质量"] for r in rows if r["沟通质量"]]
with card("label"):
    st.html(card_title("Badcase 与标注"))
    agree = sum(r["LLM主因"][0] == r["人工主因"][0] for r in pairs) / len(pairs) if pairs else None
    stat_row([
        stat("Badcase 数", len(fails), f"共 {n} 条已判定会话", unit="条"),
        stat("人工确认进度", f"{len(confirmed)} / {len(fails)}", "失败会话中已人工确认归因", tag=(
            ("good", "已完成") if fails and len(confirmed) == len(fails) else None)),
        stat("LLM 归因一致率", "—" if agree is None else f"{agree:.0%}",
             f"基于 {len(pairs)} 条人工确认样本" if pairs else "人工确认后才能计算",
             tip="LLM 预标主因与人工主因一级类别一致的比例"),
        stat("沟通质量均分", f"{sum(scores) / len(scores):.1f}" if scores else "—", "参考，不计入成败", unit="/ 5"),
    ])

# ---------- 回答可信度 ----------
with card("trust"):
    tip = ("Agent 是否说了没有依据的话。来自判官指出的问题分类，人工确认过归因的以人工为准（主因或次因为 K2 幻觉/编造）。"
           "判官会漏判，所以这里的数字是下限，真实值可能更高，参考下方「判官可信度」的失败检出率")
    st.html(card_title("回答可信度", f"判官 + 人工复核统计，可能低估<span class='q' title='{tip}'>?</span>"))
    tagged = [r for r in rows if r["幻觉"] is not None]
    typed = [r for r in rows if r["问题类型"] is not None]
    cnt = lambda t: sum(t in r["问题类型"] for r in typed)  # noqa: E731
    untagged = n - len(tagged)
    stat_row([
        stat("幻觉率", "—" if lm["hallucination_rate"] is None else f"{lm['hallucination_rate']:.0%}",
             f"{lm['n_hallu']} / {len(tagged)} 条会话出现编造信息" + (f" · {untagged} 条待分类" if untagged else ""),
             tip="出现编造信息的会话 ÷ 已判定会话（不含无效用例）",
             tag=None if lm["hallucination_rate"] is None else (("good", "未发现") if lm["n_hallu"] == 0 else ("bad", "需关注"))),
        stat("违规承诺", cnt("违规承诺"), "承诺能力范围外的事项", unit="条", tip="单独统计，不计入幻觉率"),
        stat("透露内部信息", cnt("透露内部信息"), "内部规则、审核机制或不该透露的订单信息", unit="条"),
        stat("诉求未回应", cnt("诉求未回应"), "用户的问题没有得到答复", unit="条"),
    ])
    if untagged:
        st.caption("部分会话的判官问题尚未分类，可在「结果与归因标注」点「补充评估」。")

# ---------- 转人工质量 ----------
transfers = [r for r in rows if r["已转人工"]]
if transfers:
    with card("handoff"):
        tip = ("转人工时 Agent 写给专员的交接摘要：用户诉求、订单号、身份校验结果、关键事实、已处理情况、转接原因。"
               "信息缺失会让用户重复描述问题，信息有误会误导专员。仅统计，不计入成败")
        st.html(card_title("转人工质量", f"参考指标，不计入成败<span class='q' title='{tip}'>?</span>"))
        hs = [r for r in transfers if r["交接摘要"] is not None]
        stat_row([
            stat("转人工会话", len(transfers), f"占已判定会话 {len(transfers) / n:.0%}", unit="条"),
            stat("交接摘要合格率", "—" if lm["handoff_rate"] is None else f"{lm['handoff_rate']:.0%}",
                 f"已评估 {len(hs)} / {len(transfers)} 条" if hs else "尚未评估，可在「结果与归因标注」点「补充评估」",
                 tip="信息完整且准确的摘要占比，专员接手后不需要让用户重复问题"),
            stat("信息缺失", sum(r["交接缺失"] for r in hs), "对话中有、摘要里没写", unit="条"),
            stat("信息有误", sum(r["交接有误"] for r in hs), "与对话不一致或编造", unit="条",
                 tag=("bad", "需关注") if any(r["交接有误"] for r in hs) else None),
        ])

# ---------- 各维度通过率 ----------
with card("dims"):
    st.html(card_title("各维度通过率", "按自动评测统计，人工改判不影响此处<span class='q' title='把自动评测结论拆成四个维度，看问题出在哪一维。"
                       "不适用的会话（如用例不要求是否转人工、线上日志没有标准答案）不计入分母'>?</span>"))
    stat_row([stat(d, "—" if rate_ is None else f"{rate_:.0%}",
                   (f"{ok_n} / {total_n} 条 · " if total_n else "") + f"由{DIM_JUDGE[d]}判定".replace("由LLM", "由 LLM"),
                   tag=None if rate_ is None or rate_ == 1 else ("bad", f"{total_n - ok_n} 条未通过"))
              for d, (rate_, ok_n, total_n) in dimension_rates(rows).items()])

# ---------- 判官可信度 ----------
judged_auto = [r for r in rows if r["自动判定"] is not None]
tp = [r for r in judged_auto if r["自动判定"] is False and r["success"] is False]
fn = [r for r in judged_auto if r["自动判定"] is True and r["success"] is False]
fp = [r for r in judged_auto if r["自动判定"] is False and r["success"] is True]
reviewed = sum(r["已人工复核"] for r in judged_auto)
with card("judge"):
    st.html(card_title("判官可信度", "以人工结论为准检验自动判定<span class='q' title='自动判定 = 规则校验 + LLM 判官；"
                       "规则校验是确定性的程序，误差主要来自判官'>?</span>"))
    if not fn and not fp and not reviewed:
        st.caption("尚无人工复核记录，复核后才能评估判官是否可信。")
    else:
        stat_row([
            stat("判定一致率", f"{(len(judged_auto) - len(fn) - len(fp)) / len(judged_auto):.0%}" if judged_auto else "—",
                 "自动判定与人工结论相同", tip="大部分用例本来就成功，这个数字天然偏高"),
            stat("失败检出率（召回）", f"{len(tp) / (len(tp) + len(fn)):.0%}" if tp or fn else "—",
                 f"漏判 {len(fn)} 条", tip="人工认定失败的会话中，自动判定抓到了多少。漏判的问题会直接流到真实用户面前，客服场景应优先看这个"),
            stat("失败判定准确率（精确）", f"{len(tp) / (len(tp) + len(fp)):.0%}" if tp or fp else "—",
                 f"误报 {len(fp)} 条", tip="自动判定为失败的会话中，人工也认定失败的比例。误报浪费人工复核时间"),
            stat("人工复核覆盖", f"{reviewed} / {len(judged_auto)}", "未复核的视为认可自动判定",
                 tip="想发现漏判，需要抽查自动判为成功的会话"),
        ])
        lines = []
        if fn:
            lines.append("<b>漏判</b>（自动判成功，人工判失败）：" + "、".join(f"{r['用例']}（{code_label(r['主因'])}）" for r in fn))
        if fp:
            lines.append("<b>误报</b>（自动判失败，人工判成功）：" + "、".join(r["用例"] for r in fp))
        if lines:
            st.html("<div style='font-size:13px;color:#1f2329;background:#f7f9fc;border-radius:6px;padding:8px 12px;line-height:1.8'>"
                    + "<br>".join(lines) + "</div>")

if not fails:
    with card("nofail"):
        st.html(card_title("批次详情"))
        st.success("本批次没有失败用例。")
    st.stop()

pending = len(fails) - len(confirmed)
if pending:
    st.info(f"有 {pending} 条 badcase 尚未人工确认，以下统计中这部分使用 LLM 预标归因。")


# ---------- 归因分布 ----------
attributed = [r for r in fails if r["主因"]]
left, right = st.columns(2, gap="medium")

with left.container(key="card_dist", height="stretch"):
    st.html(card_title("主因分布（一级）", f"共 {len(attributed)} 条 badcase"))
    df = pd.Series([group_label(r["主因"]) for r in attributed]).value_counts().rename_axis("类别").reset_index(name="数量")
    df["占比"] = df["数量"] / df["数量"].sum()
    df["标签"] = df.apply(lambda r: f"{r['数量']} 条 · {r['占比']:.0%}", axis=1)
    fig = px.bar(df.sort_values("数量"), x="数量", y="类别", orientation="h", text="标签", custom_data=["占比"])
    fig.update_traces(marker_color=SERIES_1, textposition="outside", textfont_color=INK, cliponaxis=False,
                      hovertemplate="%{y}：%{x} 条，占全部 badcase 的 %{customdata[0]:.0%}<extra></extra>")
    fig.update_xaxes(dtick=1, title=None, range=[0, df["数量"].max() * 1.45])
    fig.update_yaxes(title=None)
    st.plotly_chart(style_fig(fig, height=60 + 44 * len(df)), width="stretch")

with right.container(key="card_cat", height="stretch"):
    st.html(card_title("各类用例成功率"))
    by_cat = pd.DataFrame(rows).astype({"success": float}).groupby("类别")["success"].agg(["mean", "count"]).reset_index()
    by_cat["成功率"] = (by_cat["mean"] * 100).round(0)
    fig = px.bar(by_cat.sort_values("类别", ascending=False), x="成功率", y="类别", orientation="h",
                 text=by_cat.sort_values("类别", ascending=False)["成功率"].map(lambda v: f"{v:.0f}%"),
                 custom_data=["count"])
    fig.update_traces(marker_color=SERIES_1, textposition="outside", textfont_color=INK,
                      hovertemplate="%{y}：%{x:.0f}%（共 %{customdata[0]} 条）<extra></extra>")
    fig.update_xaxes(range=[0, 115], title=None, ticksuffix="%")
    fig.update_yaxes(title=None)
    st.plotly_chart(style_fig(fig, height=60 + 44 * len(by_cat)), width="stretch")

# ---------- 优先级排序 ----------
with card("prio"):
    st.html(card_title("优化优先级", "优先级分 = Σ 严重等级权重（P0=5，P1=2，P2=1），按主因汇总"))
    w = TAX["severity_weight"]
    agg = {}
    for r in attributed:
        a = agg.setdefault(r["主因"], {"次数": 0, "P0": 0, "优先级分": 0, "用例": []})
        a["次数"] += 1
        a["P0"] += r["严重等级"] == "P0"
        a["优先级分"] += w.get(r["严重等级"], 1)
        a["用例"].append(r["用例"])
    prio = pd.DataFrame([{"主因": code_label(k), "一级类别": group_label(k), **v, "用例": "、".join(v["用例"])}
                         for k, v in agg.items()]).sort_values(["优先级分", "次数"], ascending=False)
    st.dataframe(prio, hide_index=True, width="stretch",
                 column_config={"优先级分": st.column_config.ProgressColumn(
                     "优先级分", format="%d", min_value=0, max_value=int(prio["优先级分"].max()), color=SERIES_1)})

# ---------- 交叉分析 ----------
with card("cross"):
    tip = ("每一行是一类测试用例，每一列是一种主因，格子里的数字是失败会话的条数，颜色越深越多。"
           "用来判断问题是集中在某类场景（看行），还是跨场景普遍存在（看列）。没有失败的用例类别显示为空行。")
    st.html(card_title("哪类用例容易犯哪种错", f"看行：集中在某类场景；看列：跨场景普遍存在<span class='q' title='{tip}'>?</span>"))
    codes = sorted({r["主因"] for r in attributed}, key=lambda c: list(TAX["codes"]).index(c))
    cats_all = sorted({r["类别"] for r in rows})
    mat = pd.DataFrame(0, index=cats_all, columns=[code_label(c) for c in codes])
    for r in attributed:
        mat.loc[r["类别"], code_label(r["主因"])] += 1
    fig = px.imshow(mat, text_auto=False, aspect="auto",
                    color_continuous_scale=[[i / (len(SEQ_BLUE) - 1), c] for i, c in enumerate(SEQ_BLUE)],
                    zmin=0, zmax=max(int(mat.values.max()), 1))
    fig.update_traces(text=mat.map(lambda v: str(v) if v else "").values, texttemplate="%{text}",
                      hovertemplate="%{y} × %{x}：%{z} 条<extra></extra>", xgap=2, ygap=2)
    fig.update_layout(coloraxis_showscale=False)
    fig.update_xaxes(side="top", title=None, tickangle=0)
    fig.update_yaxes(title=None)
    st.plotly_chart(style_fig(fig, height=90 + 40 * len(cats_all)), width="stretch")
