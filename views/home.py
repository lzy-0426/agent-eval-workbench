import html

import streamlit as st

from src.llm import load_usage, total_usage, usage_alert
from src.scenarios import SCENARIOS
from src.storage import list_runs, run_label
from src.ui import BAD, BLUE, DEEP, GOOD, INK, INK_2, INK_3, LINE, TAX, apply_theme, card_title, launch_metrics, rows_for_run

apply_theme()
st.html(f"""<style>
[class*="st-key-tile_"] {{background:#f7f9fc;border:1px solid #e8edf5;border-radius:8px;padding:16px 16px 16px;gap:10px;min-height:292px}}
[class*="st-key-tile_"]:hover {{border-color:#c9d8ff}}
.tile-head {{display:flex;align-items:center;gap:12px}}
.tile-num {{width:36px;height:36px;border-radius:50%;background:{BLUE};color:#fff;font-size:17px;font-weight:600;
           display:flex;align-items:center;justify-content:center;flex:none}}
.tile-num.hollow {{background:#fff;color:{BLUE};border:1.5px dashed {BLUE}}}
.tile-step {{font-size:11px;color:{INK_3};letter-spacing:1px}}
.tile-name {{font-size:16px;font-weight:600;color:{INK};line-height:1.2}}
.tile-desc {{font-size:13px;color:{INK_2};line-height:20px;height:40px;overflow:hidden}}
.flow-arrow {{text-align:center;color:#c2c8d0;font-size:22px;padding-top:120px}}
[class*="st-key-tile_"] .stElementContainer:has([data-testid="stPageLink"]) {{width:100% !important;margin:0 0 4px}}
[class*="st-key-tile_"] [data-testid="stPageLink"] {{width:100%;display:flex;justify-content:center}}
[class*="st-key-tile_"] [data-testid="stPageLink"] a {{width:84%;box-sizing:border-box;height:34px;background:#e8eef8;
    border:1px solid #d5e0f2;border-radius:6px;padding:0 12px;margin:0 auto;display:flex;align-items:center;justify-content:center}}
[class*="st-key-tile_"] [data-testid="stPageLink"] a p {{color:{DEEP} !important}}
[class*="st-key-tile_"] [data-testid="stPageLink"] a:hover {{background:#dce6f7;border-color:#b8cbed}}
.tile-top {{height:98px}}
.tile-offline {{width:84%;margin:0 auto 14px;height:34px;box-sizing:border-box;display:flex;align-items:center;justify-content:center;font-size:13px;
    color:{INK_2};background:#fff;border:1px dashed #a9c1ff;border-radius:6px}}
</style>""")

runs = list_runs()

# ---------- 页头 ----------
SEP = f"<span style='margin:0 12px;color:{LINE}'>|</span>"
st.html("<style>[data-testid='stMainBlockContainer'],.block-container{padding:0 40px 64px !important;}</style>")
st.html(f"""
<div class="page-head" style="background:linear-gradient(90deg,#eaf1ff 0%,#f5f8ff 55%,#ffffff 100%);padding:26px 40px 20px">
  <div class="crumb">工作台<i>/</i><b>首页</b></div>
  <div class="row"><span class="title" style="font-size:24px;color:{DEEP}">Agent 评测与 Badcase 归因工作台</span></div>
  <div class="desc-line" style="font-size:14px">
    把"人工逐条翻 case 迭代 Agent"升级为"LLM 预标 + 人工复核，按问题分布定位优化方向"，
    让团队快速拿到优化优先级，并用回归测试验证优化效果。</div>
  <div style="font-size:13px;color:{INK_3};margin-top:10px">
    支持多业务场景（当前 <b style="color:{INK};font-weight:500">{len(SCENARIOS)}</b> 个）{SEP}
    归因分类 <b style="color:{INK};font-weight:500">{len(TAX['groups'])}</b> 大类 · <b style="color:{INK};font-weight:500">{len(TAX['codes'])}</b> 小类，可按业务扩展{SEP}
    三层判定：<b style="color:{INK};font-weight:500">规则校验 + LLM 判官 + 人工复核</b></div>
</div>""")


# ---------- 工作流程：评测 → 归因 → 优化 → 回归 ----------
STAGES = [
    ("评测", "测试用例或真实日志，由判官模型自动判定效果", [
        ("views/cases.py", "场景与用例", ":material/description:"),
        ("views/run.py", "离线回归测试", ":material/play_circle:"),
        ("views/import_logs.py", "线上日志评测", ":material/upload_file:"),
    ]),
    ("归因", "判官模型预标归因，人工确认后汇总到看板", [
        ("views/results.py", "结果与归因标注", ":material/rule:"),
        ("views/dashboard.py", "归因看板", ":material/bar_chart:"),
    ]),
    ("优化", "按归因分类与优先级，交给对应团队调整", []),
    ("回归", "对比修复效果，评估版本稳定性", [
        ("views/compare.py", "版本对比", ":material/compare_arrows:"),
        ("views/stability.py", "稳定性分析", ":material/stacked_line_chart:"),
    ]),
]
with st.container(key="card_flow"):
    st.html(card_title("工作流程", "回归后进入下一轮，形成闭环"))
    cols = st.columns([1, 0.1, 1, 0.1, 1, 0.1, 1], gap="small", vertical_alignment="top")
    for i, (name, desc, links) in enumerate(STAGES):
        if i:
            cols[2 * i - 1].html("<div class='flow-arrow'>›</div>")
        with cols[2 * i].container(key=f"tile_{i}"):
            st.html(f"<div class='tile-top'><div class='tile-head'><div class='tile-num{' hollow' if not links else ''}'>{i + 1}</div>"
                    f"<div class='tile-name'>{name}</div></div>"
                    f"<div class='tile-desc' style='margin-top:10px'>{desc}</div></div>")
            for path, title, icon in links:
                st.page_link(path, label=title, icon=icon)
            if not links:
                tips = {"提示词调优": "新建 prompts/agent/<场景>_v2.md 即新增一个 Agent 版本",
                        "业务规则补齐": "规则写清楚、补齐边界情况；属于评测标准变更，需与业务方达成共识",
                        "工程 / Harness 完善": "工具能力、上下文与流程编排等工程侧改进"}
                st.html("".join(f"<div class='tile-offline'>{k}<span class='q' title='{html.escape(v)}'>?</span></div>"
                                for k, v in tips.items()))


# ---------- 最近一次迭代效果：每个场景的最新版本 vs 上一个版本 ----------
def _ver(r):
    v = str(r.get("agent_version", ""))
    return int(v[1:]) if v[1:].isdigit() else -1


def _metrics(run):
    rows = [x for x in rows_for_run(run) if x["success"] is not None and not x["invalid"]]
    m = launch_metrics(rows)
    m["p5"] = sum(x["success"] is False and x["主因"] == "P5" for x in rows)
    return m


def _cell(label, value, before, delta, good):
    tag = f"<span class='tag {'good' if good else 'bad'}'>{delta}</span>" if delta else ""
    return (f"<div class='stat'><div class='lab'>{label}</div><div class='val sm'>{value}{tag}</div>"
            f"<div class='sub'>上一版本 {before}</div></div>")


pairs = []
for sid, sc in SCENARIOS.items():
    done = [r for r in runs if r.get("scenario") == sid and r.get("source") == "test" and r.get("status") == "done"
            and _ver(r) > 0]
    if not done:
        continue
    new = max(done, key=_ver)   # runs 按时间倒序，max 取到最新版本中最近的一次
    old = next((r for r in done if _ver(r) < _ver(new) and r.get("model") == new.get("model")), None)
    if old:
        pairs.append((sc.meta()["name"], old, new))

if pairs:
    with st.container(key="card_result"):
        models = {n.get("model") for _, _, n in pairs}
        tip = ("每个 Agent 的最新版本与上一版本对比，" + (f"客服模型相同（{models.pop()}），" if len(models) == 1 else "")
               + "只有提示词不同；不含无效用例。"
               "每次迭代改了什么见 docs/06 版本迭代记录")
        st.html(card_title("最近一次迭代效果", f"最新版本 vs 上一版本<span class='q' title='{html.escape(tip)}'>?</span>"))
        for idx, (name, old, new) in enumerate(pairs):
            a, b = _metrics(old), _metrics(new)
            pp = lambda key: round((b[key] - a[key]) * 100) if a[key] is not None and b[key] is not None else None
            pct = lambda v: "—" if v is None else f"{v:.0%}"
            arrow = lambda d, up_good: (f"{'↑' if d > 0 else '↓'} {abs(d)} pt" if d else "持平",
                                        (d >= 0) if up_good else (d <= 0)) if d is not None else ("", True)
            sr, tr, ph = arrow(pp("success_rate"), True), arrow(pp("transfer_rate"), False), arrow(pp("phrase_rate"), True)
            d5 = b["p5"] - a["p5"]
            cols = st.columns([1.1, 1, 1, 1, 1], gap="medium", vertical_alignment="center")
            border = "border-top:1px solid #eff0f1;padding-top:12px;" if idx else ""
            cols[0].html(f"<div style='{border}'><div style='font-size:15px;font-weight:600;color:{INK}'>{name} Agent</div>"
                         f"<div style='margin-top:6px'><span class='tag info' style='margin-left:0'>"
                         f"{old['agent_version']} → {new['agent_version']}</span></div></div>")
            cells = [
                _cell("Agent 成功率", pct(b["success_rate"]), pct(a["success_rate"]), *sr),
                _cell("转人工率", pct(b["transfer_rate"]), pct(a["transfer_rate"]), *tr),
                _cell("转接话术规范率", pct(b["phrase_rate"]), pct(a["phrase_rate"]), *ph),
                _cell("不必要的转人工", f"{b['p5']} 条", f"{a['p5']} 条",
                      ("持平" if not d5 else f"{'↑' if d5 > 0 else '↓'} {abs(d5)}"), d5 <= 0),
            ]
            for col, c in zip(cols[1:], cells):
                col.html(f"<div style='{border}'>{c}</div>")

# ---------- 最近一次评测 + 评测成本 ----------
left, right = st.columns(2, gap="medium")
with left.container(key="card_latest", height="stretch"):
    if not runs:
        st.html(card_title("最近一次评测"))
        st.caption("还没有评测结果。")
    else:
        run = runs[0]
        rows = rows_for_run(run)
        fails = [r for r in rows if r["success"] is False and not r["invalid"]]
        judged = [r for r in rows if r["success"] is not None and not r["invalid"]]
        todo = sum(r["success"] is None or (r["success"] is False and not r["已人工确认"]) for r in rows)
        p0 = sum(r["严重等级"] == "P0" for r in fails)
        rate_v = (len(judged) - len(fails)) / len(judged) if judged else None
        st.html(card_title("最近一次评测", html.escape(run_label(run))))
        if run.get("source") == "demo":
            st.caption("演示数据：对话为手写剧本，用于预览界面。")
        cells = [("Agent 成功率", "—" if rate_v is None else f"{rate_v:.0%}", ""),
                 ("会话数", len(rows), ""), ("P0 严重错误", p0, ""),
                 ("待处理", f"{todo}<span class='q' title='待判定 + 待人工确认归因' style='margin-left:6px'>?</span>", "")]
        for col, (lab, val, bar) in zip(st.columns(4), cells):
            col.html(f"<div class='stat'><div class='lab'>{lab}</div><div class='val'>{val}</div>{bar}</div>")

with right.container(key="card_cost", height="stretch"):
    u = load_usage()
    role_tokens = {k: v["prompt"] + v["completion"] for k, v in u["by_role"].items()}
    tip = "用量提醒按全部用量计算（含模拟用户）。提醒线在 .env 的 USAGE_ALERT_TOKENS 中设置，默认 500 万 tokens"
    st.html(card_title("评测成本", f"累计约 {total_usage(u) / 1e4:,.1f} 万 tokens<span class='q' title='{tip}'>?</span>"))
    if alert := usage_alert():
        st.warning(alert)
    cells = [("评测成本（判官）", role_tokens.get("判官模型", 0),
              "工作台自身的成本：判官的判定与归因预标。线上日志评测只产生这部分"),
             ("被测 Agent 消耗", role_tokens.get("客服模型", 0), "属于业务方的线上成本，不计入评测成本")]
    for col, (lab, val, tip) in zip(st.columns(2), cells):
        col.html(f"<div class='stat'><div class='lab'>{lab}<span class='q' title='{tip}'>?</span></div>"
                 f"<div class='val'>{val / 1e4:,.1f}<span style='font-size:14px;color:{INK_2};font-weight:400'> 万 tokens</span></div></div>")
