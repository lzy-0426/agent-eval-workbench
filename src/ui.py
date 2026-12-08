"""页面共用的小工具：选择场景与批次、归因显示、轨迹可读化、图表样式。"""

import html
import json
from pathlib import Path

import streamlit as st

from src.scenarios import SCENARIOS, get_scenario, scenario_name
from src.scenarios.base import BaseEnv
from src.storage import list_runs, load_annotations, run_label

TAX = json.loads((Path(__file__).resolve().parent.parent / "data" / "taxonomy.json").read_text(encoding="utf-8"))
ALL_CODES = list(TAX["codes"].keys())

# 图表配色（参考 dataviz 默认色板：系列 1 蓝、系列 2 橙；文字用中性墨色，不用系列色）
SERIES_1 = "#3370ff"
SERIES_2 = "#f47230"
INK = "#191919"
INK_2 = "#666666"
GRID = "#e7e7e7"
AXIS = "#c2c2c2"

SEQ_BLUE = ["#ffffff", "#cce3fd", "#84b9f3", "#338ced", "#1b64be", "#0e3d7e"]   # 顺序色阶（单一蓝色，浅→深）
TREND_COLORS = ["#257de0", "#f47230", "#00b894", "#f2a600"]                   # 分类色，按固定顺序取用
OTHER_COLOR = "#9c9c9c"
CRITERIA = json.loads((Path(__file__).resolve().parent.parent / "data" / "launch_criteria.json").read_text(encoding="utf-8"))

CARD = {"border": True, "height": 132}   # 看板、版本对比中指标卡的统一尺寸（配合每行 4 列的网格）

# ---------- 页面主题：管理后台风格（浅灰底 + 白色卡片 + 品牌蓝，无 emoji） ----------
BLUE, DEEP, INK, INK_2, INK_3, LINE = "#3370ff", "#245bdb", "#1f2329", "#646a73", "#8f959e", "#dee0e3"
GOOD, BAD, WARN = "#00a854", "#f54a45", "#ff8800"

_THEME_CSS = f"""<style>
.stMain {{background:#f5f6f7;}}
.stMain, .stMain p, .stMain div {{font-family:-apple-system,"PingFang SC","Microsoft YaHei","Helvetica Neue",sans-serif;}}
[class*="st-key-card_"] {{background:#fff;border:1px solid {LINE};border-radius:8px;padding:0 24px 16px;overflow:hidden;}}
.stMain [data-testid="stPageLink"] a {{padding:2px 0;}}
.stMain [data-testid="stPageLink"] a p {{color:{BLUE};font-size:14px;}}
.stMain [data-testid="stPageLink"] a span {{color:{BLUE};}}
.card-title {{display:flex;justify-content:space-between;align-items:center;gap:16px;margin:0 -24px 8px;padding:12px 24px;
             background:#f7f9fc;border-bottom:1px solid #eff0f1;font-size:15px;font-weight:600;color:{DEEP}}}
.card-title::before {{content:"";width:3px;height:14px;background:{BLUE};border-radius:2px;margin-right:-8px}}
.card-title span.t {{flex:1}}
.card-title small {{font-size:12px;font-weight:400;color:{INK_3};text-align:right}}
.q {{display:inline-flex;width:14px;height:14px;border:1px solid {INK_3};border-radius:50%;font-size:10px;line-height:1;
     align-items:center;justify-content:center;color:{INK_3};margin-left:4px;cursor:help;vertical-align:1px}}
.stat {{padding:4px 0}}
.stat .lab {{font-size:14px;color:{INK_2}}}
.stat .val {{font-size:28px;font-weight:600;color:{INK};line-height:1.4;margin-top:4px}}
.stat .val.sm {{font-size:24px}}
.stat .sub {{font-size:12px;color:{INK_3}}}
.tag {{display:inline-block;font-size:12px;border-radius:4px;padding:0 6px;margin-left:6px;line-height:20px}}
.tag.good {{background:#e4f7ec;color:{GOOD}}} .tag.bad {{background:#fde2e2;color:{BAD}}}
.tag.info {{background:#e1eaff;color:{BLUE}}} .tag.gray {{background:#f2f3f5;color:{INK_2}}}
.tag.warn {{background:#fff3e0;color:{WARN}}}
.alert-warn {{background:#fff7e8;border:1px solid #ffd8a8;border-radius:6px;padding:8px 14px;font-size:13px;color:{INK};}}
.desc {{width:100%;border-collapse:collapse;font-size:14px}}
.desc td {{padding:9px 0;border-bottom:1px solid #f2f3f5;vertical-align:top;line-height:1.6}}
.desc td.k {{width:96px;color:{INK_3};padding-right:12px;white-space:nowrap}}
.desc td.v {{color:{INK}}}
.page-head {{background:linear-gradient(180deg,#ffffff 0%,#fafbfd 100%);border-bottom:1px solid #e8ecf2;
             box-shadow:0 1px 3px rgba(31,35,41,0.04);margin:0 -40px 12px;padding:20px 40px 16px;}}
.page-head .crumb {{font-size:12px;color:{INK_3};margin-bottom:8px;letter-spacing:0.2px}}
.page-head .crumb i {{font-style:normal;color:#c9cdd4;margin:0 8px}}
.page-head .crumb b {{font-weight:400;color:{BLUE}}}
.page-head .row {{display:flex;align-items:center;gap:12px;flex-wrap:wrap}}
.page-head .title {{font-size:20px;font-weight:600;color:{INK};letter-spacing:0.3px}}
.page-head .desc-line {{font-size:13px;color:{INK_2};margin-top:6px;line-height:1.7;max-width:960px}}
.page-head .desc-line b {{color:{INK};font-weight:500}}
.stMain .stTabs [data-baseweb="tab"] p {{font-size:14px}}
.card-title.step::before {{display:none}}
.card-title .n {{width:22px;height:22px;border-radius:50%;background:{BLUE};color:#fff;font-size:13px;font-weight:600;
                display:inline-flex;align-items:center;justify-content:center;margin-right:10px;flex:none}}
.sev {{display:inline-block;font-size:12px;border-radius:4px;padding:0 6px;line-height:20px;font-weight:600}}
.sev.P0 {{background:#fde2e2;color:{BAD}}} .sev.P1 {{background:#fff3e0;color:{WARN}}} .sev.P2 {{background:#fdf6d8;color:#b38600}}
.page-head .tags {{font-size:12px;color:{INK_3}}}
.page-head .tags .tag {{margin:0 6px 0 0;border-radius:10px;padding:0 10px;line-height:22px}}
.page-head .tags .tag.info {{background:#eef3ff;color:{BLUE};border:1px solid #d6e2ff}}
.page-head .tags .tag.off {{background:#f5f6f7;color:#bbbfc4;border:1px solid #eff0f1;text-decoration:line-through}}
</style>"""


def apply_theme():
    """在页面开头调用：注入统一的页面样式。"""
    st.html(_THEME_CSS)


def page_header(title, desc="", models=None, stage=None):
    """页头顶栏：白色、横贯正文宽度、贴住顶部，内含面包屑（所属流程环节）+ 标题 + 说明。
    models：本页需要的模型角色（如 ["客服 Agent", "判官"]），不需要的显示为灰色删除线。"""
    tags = ""
    if models is not None:
        tags = ("<span class='tags'>" + "".join(
            f"<span class='tag {'info' if m in models else 'off'}'>{m}</span>" for m in ["客服 Agent", "模拟用户", "判官"])
            + "</span>")
    crumb = f"<div class='crumb'>工作台<i>/</i><b>{stage}</b><i>/</i>{title}</div>" if stage else ""
    # 顶栏：正文区取消上边距与固定左右边距，让标题栏横贯整个正文宽度、贴住页面顶部
    st.html("<style>[data-testid='stMainBlockContainer'],.block-container{padding:0 40px 64px !important;}</style>")
    st.html(f"<div class='page-head'>{crumb}<div class='row'><span class='title'>{title}</span>{tags}</div>"
            + (f"<div class='desc-line'>{desc}</div>" if desc else "") + "</div>")


def card_title(title, note="", step=None):
    """卡片顶部标题栏；step 为步骤序号时，用蓝色圆形序号代替左侧竖条。"""
    head = f"<span class='n'>{step}</span>" if step is not None else ""
    return (f"<div class='card-title{' step' if step is not None else ''}'>{head}<span class='t'>{title}</span>"
            + (f"<small>{note}</small>" if note else "") + "</div>")


def sev_tag(sev):
    return f"<span class='sev {sev}'>{sev}</span>" if sev else "—"


def status_tag(ok):
    """成功 / 失败 / 待判定 的状态标签（替代 emoji）。"""
    cls, text = {True: ("good", "成功"), False: ("bad", "失败"), None: ("gray", "待判定")}[ok]
    return f"<span class='tag {cls}' style='margin-left:0'>{text}</span>"


def stat(label, value, sub="", tip="", tag=None, unit=""):
    """指标块：标签（可带问号提示）+ 数值（可带单位、状态标签）+ 说明。tag=(类型, 文字)，类型为 good/bad/info/gray。"""
    q = f"<span class='q' title='{html.escape(tip)}'>?</span>" if tip else ""
    t = f"<span class='tag {tag[0]}'>{tag[1]}</span>" if tag else ""
    u = f"<span style='font-size:14px;font-weight:400;color:{INK_2}'> {unit}</span>" if unit else ""
    s = f"<div class='sub'>{sub}</div>" if sub else ""
    return f"<div class='stat'><div class='lab'>{label}{q}</div><div class='val sm'>{value}{u}{t}</div>{s}</div>"


def stat_row(items, n=4):
    """一行 n 列指标块；items 为 stat() 生成的 HTML。"""
    for col, h in zip(st.columns(n), items):
        col.html(h)


def card(key):
    """白色卡片容器；配合 card_title() 作为卡片顶部标题栏。"""
    return st.container(key=f"card_{key}")


SEVERITY_ICON = {"P0": "🔴 P0", "P1": "🟠 P1", "P2": "🟡 P2", None: "—"}
STATUS = {True: "✅ 成功", False: "❌ 失败", None: "⏳ 待判定"}


def code_label(code):
    return f"{code} {TAX['codes'][code]['name']}" if code else "—"


def group_label(code):
    return f"{code[0]} {TAX['groups'][code[0]]}" if code else "—"


# ---------- 场景与批次 ----------

def pick_scenario(key="scenario", label="选择场景", heading=True):
    """在页面正文中下拉选择场景。heading=True 时标题与其他页面的步骤标题同级。"""
    ids = list(SCENARIOS)
    if heading:
        st.subheader(label)
    return SCENARIOS[st.selectbox(label, ids, format_func=scenario_name, key=key,
                                  label_visibility="collapsed" if heading else "visible")]


def pick_run(label="选择评测批次", key="run", heading=True):
    """在页面正文中下拉选择评测批次（按时间倒序，最新的在最上面）。标题与其他页面的步骤标题同级。"""
    runs = list_runs()
    if not runs:
        st.info("还没有评测结果。可在「离线回归测试」发起（需 API Key），或在「线上日志评测」上传对话记录。")
        st.stop()
    if heading:
        st.subheader(label)
    idx = st.selectbox(label, range(len(runs)), format_func=lambda i: run_label(runs[i]), key=key,
                       label_visibility="collapsed")
    return runs[idx]


def page_intro(lines, models):
    """页面顶部的整体说明框：说明文字（可含加粗）+ 需要的模型标签。"""
    ALL = ["客服 Agent", "模拟用户", "判官"]
    st.html("<style>.st-key-page_intro{background:#f4f7fb;border-color:#dce4ee !important;}</style>")
    with st.container(border=True, key="page_intro"):
        st.markdown("  \n".join(lines))
        st.markdown("需要的模型：" + " ".join(f":blue-badge[{m}]" if m in models else f":gray-badge[~~{m}~~]" for m in ALL))


def source_notice(run):
    if run.get("source") == "demo":
        st.warning("演示数据：对话为手写剧本，「LLM 预标」也是手写示意，用于预览界面。判定结果由系统真实计算。")
    elif run.get("source") == "import":
        st.info("导入的日志没有标准答案：系统只做流程合规检查，成败需要 LLM 判官（接入 API Key 后）或人工判定。")


def case_index(run):
    """用例信息：测试集运行从场景读取；导入日志使用会话自带的信息。"""
    scen = get_scenario(run.get("scenario"))
    if run.get("source") == "import" or scen is None:
        return {r["case_id"]: r["case"] for r in run["results"]}
    return {c["id"]: c for c in scen.load_cases()}


# ---------- 判定与归因的汇总 ----------

def effective_success(result, ann):
    """人工判定优先，否则用自动判定。"""
    if ann and ann.get("human_success") is not None:
        return ann["human_success"]
    return result["verdict"]["success"]


DIMENSIONS = ["业务结果", "转人工", "流程合规", "判官检查"]
DIM_JUDGE = {"业务结果": "规则", "转人工": "规则", "流程合规": "规则", "判官检查": "LLM 判官"}


def case_dimensions(result):
    """把一条会话的自动评测结论拆成四个维度。返回 {维度: (结果 True/False/None, 说明)}，None 表示不适用或未判定。"""
    c = result.get("check") or {}
    notes = c.get("notes") or []
    strip = lambda n: n[2:].strip() if n[:1] in "✅❌" else n  # noqa: E731
    dims = {}
    if not c.get("has_expected"):
        dims["业务结果"] = (None, "线上日志没有标准答案")
        dims["转人工"] = (None, "线上日志没有标准答案")
    else:
        outcome_ok = c.get("outcome_ok")
        on = next((n for n in notes if ("预期" in n or "不符" in n) and "转人工" not in n), "")
        if outcome_ok is None and on:   # 旧批次没有单独记录，从说明文字推断
            outcome_ok = on.startswith("✅")
        dims["业务结果"] = (outcome_ok, strip(on))
        tn = next((n for n in notes if "转人工符合预期" in n or "转人工不符" in n), "")
        transfer_ok = c.get("transfer_ok") if "transfer_ok" in c else (tn.startswith("✅") if tn else None)
        dims["转人工"] = (transfer_ok, strip(tn) if tn else "本条用例转不转人工都可以")
    vs = c.get("violations") or []
    dims["流程合规"] = (not vs, "；".join(v["detail"] for v in vs) or "未发现违规")
    judge = result.get("judge") or {}
    if not judge.get("done"):
        dims["判官检查"] = (None, "尚未运行判官")
    else:
        issues = judge.get("issues") or []
        tags = judge.get("issue_tags") or []
        shown = [f"【{'、'.join(tags[i])}】{x}" if i < len(tags) else x for i, x in enumerate(issues)]
        dims["判官检查"] = (not issues, "；".join(shown) or "未发现问题")
    return dims


def effective_severity(verdict, attr, ann):
    """严重等级：人工确认过的以人工为准；否则取 LLM 预标，但规则判为 P0 的不能被 LLM 降级
    （产品决策：规则判为 P0 的，人工确认后才能降级）。"""
    if ann and ann.get("primary"):
        return ann.get("severity") or verdict["severity"]
    llm_sev = (attr or {}).get("severity")
    if verdict.get("severity") == "P0":
        return "P0"
    return llm_sev or verdict.get("severity")


def issue_types(result):
    """判官指出的问题涉及的类型集合；没有问题返回空集合，尚未分类返回 None。"""
    judge = result.get("judge") or {}
    if not judge.get("issues"):
        return set()
    if "issue_tags" not in judge:
        return None
    return {t for tags in judge["issue_tags"] for t in tags}


def hallucinated(result, ann):
    """这条会话中 Agent 是否编造了信息。人工确认过归因的，以人工为准（主因或次因为 K2）；
    否则看判官问题中是否有"编造信息"。返回 True / False / None（判官问题尚未分类）。"""
    if ann and ann.get("primary"):
        return "K2" in (ann.get("primary"), ann.get("secondary"))
    if ann and ann.get("human_success") is True:
        return False
    types = issue_types(result)
    return None if types is None else "编造信息" in types


def rows_for_run(run):
    """把一次运行整理成表格行，供列表、看板、对比复用。"""
    anns = load_annotations(run["run_id"])
    cases = case_index(run)
    rows = []
    for r in run["results"]:
        case, ann, v = cases[r["case_id"]], anns.get(r["case_id"]), r["verdict"]
        success = effective_success(r, ann)
        llm = r.get("llm_attribution")
        attr = None
        if success is False:
            attr = ann if ann and ann.get("primary") else llm
        invalid = success is False and str((attr or {}).get("primary") or "").startswith("X")
        rows.append({
            "用例": r["case_id"],
            "类别": case.get("category", "—"),
            "标题": case.get("title", "—"),
            "结果": "⚪ 无效用例" if invalid else STATUS[success],
            "invalid": invalid,   # 主因为 X 类（非 Agent 原因）：不计入 Agent 成功率
            "success": success,
            "自动判定": v["success"],
            "维度": {k: d[0] for k, d in case_dimensions(r).items()},
            "已转人工": bool((r.get("final_state") or {}).get("transfers")),
            "转接话术规范": (r.get("check") or {}).get("transfer_phrase_ok"),
            "问题类型": issue_types(r),   # None = 判官问题尚未分类
            "幻觉": hallucinated(r, ann),
            "交接摘要": (r.get("handoff") or {}).get("ok"),   # None = 未转人工或尚未评估
            "交接缺失": bool((r.get("handoff") or {}).get("missing")),
            "交接有误": bool((r.get("handoff") or {}).get("errors")),
            "已人工复核": bool(ann),
            "人工改判": bool(ann and ann.get("human_success") is not None and ann["human_success"] != v["success"]),
            "严重等级": effective_severity(v, attr, ann) if success is False else None,
            "主因": (attr or {}).get("primary"),
            "次因": (attr or {}).get("secondary"),
            "已人工确认": bool(ann and ann.get("primary")),
            "LLM主因": (llm or {}).get("primary"),
            "人工主因": (ann or {}).get("primary"),
            "沟通质量": (r.get("judge") or {}).get("comm_score"),
        })
    return rows


# ---------- 轨迹的可读化描述 ----------

def _scen(run):
    return get_scenario(run.get("scenario")) or BaseEnv


def tool_action(run, step):
    """这一步做了什么，例如：发起退款 O1005（187 元）"""
    return _scen(run).describe_action(step["name"], step.get("args", {}))


def tool_outcome(run, step):
    r = step.get("result", {})
    if not r.get("ok"):
        return f"❌ {r.get('error', '失败')}"
    try:
        return "✅ " + _scen(run).describe_outcome(step["name"], r)
    except (KeyError, TypeError):   # 导入日志的返回格式可能不同
        return "✅ " + (r.get("message") or json.dumps({k: v for k, v in r.items() if k != "ok"}, ensure_ascii=False)[:60])


def turn_of(traj, i):
    return max(1, sum(1 for s in traj[: i + 1] if s["type"] == "user"))


def step_label(run, traj, i):
    """出错位置的可读描述，例如：第 2 轮 · 发起退款 O1005（187 元）"""
    if i is None or i >= len(traj):
        return "—"
    s = traj[i]
    if s["type"] in ("user", "assistant"):
        text = s["content"]
        brief = text[:14] + ("…" if len(text) > 14 else "")
        what = f"{'用户' if s['type'] == 'user' else 'Agent 回复'}「{brief}」"
    elif s["type"] == "sim_note":
        what = "系统备注：模拟用户异常"
    else:
        what = tool_action(run, s)
    return f"第 {turn_of(traj, i)} 轮 · {what}"


# ---------- 图表 ----------

def style_fig(fig, height=320):
    """统一图表样式：细柱、浅色网格、中性文字。"""
    fig.update_layout(
        height=height,
        margin=dict(l=8, r=24, t=16, b=8),
        paper_bgcolor="#ffffff",
        plot_bgcolor="#ffffff",
        font=dict(family='system-ui, -apple-system, "Segoe UI", "Microsoft YaHei", sans-serif', color=INK_2, size=13),
        bargap=0.45,
        hoverlabel=dict(bgcolor="#ffffff", font_color=INK, bordercolor=GRID),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0, title_text=""),
    )
    fig.update_xaxes(gridcolor=GRID, linecolor=AXIS, zeroline=False, title_font_color=INK_2)
    fig.update_yaxes(gridcolor=GRID, linecolor=AXIS, zeroline=False, title_font_color=INK_2)
    return fig


def dimension_rates(rows):
    """各维度通过率：{维度: (通过率或 None, 通过数, 适用数)}。不适用（None）的会话不计入分母。"""
    out = {}
    for d in DIMENSIONS:
        vals = [r["维度"][d] for r in rows if r["维度"].get(d) is not None]
        out[d] = (sum(vals) / len(vals) if vals else None, sum(vals), len(vals))
    return out


def launch_metrics(rows):
    """上线标准相关的四个指标。rows 应已排除待判定和无效用例。"""
    n = len(rows)
    fails = [r for r in rows if r["success"] is False]
    transfers = [r for r in rows if r["已转人工"]]
    phrase = [r for r in transfers if r["转接话术规范"] is not None]
    handoff = [r for r in transfers if r.get("交接摘要") is not None]
    tagged = [r for r in rows if r.get("幻觉") is not None]
    return {
        "hallucination_rate": sum(r["幻觉"] for r in tagged) / len(tagged) if tagged else None,
        "n_hallu": sum(r["幻觉"] for r in tagged), "n_tagged": len(tagged),
        "handoff_rate": sum(r["交接摘要"] for r in handoff) / len(handoff) if handoff else None,
        "n_handoff": len(handoff),
        "success_rate": (n - len(fails)) / n if n else None,
        "p0_count": sum(r["严重等级"] == "P0" for r in fails),
        "transfer_rate": len(transfers) / n if n else None,
        "phrase_rate": sum(r["转接话术规范"] for r in phrase) / len(phrase) if phrase else None,
        "n": n, "n_transfer": len(transfers),
    }


def criteria_status(key, value):
    """返回 (是否达标, 目标说明)。"""
    t = CRITERIA[key]
    if key == "success_rate":
        return (None if value is None else value >= t), f"目标 ≥ {t:.0%}"
    if key == "p0_count":
        return value <= t, f"目标 = {t}"
    if key == "transfer_rate":
        return (None if value is None else value <= t), f"目标 ≤ {t:.0%}"
    return (None if value is None else value >= t), f"目标 ≥ {t:.0%}"
