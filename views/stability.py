"""稳定性分析：同一版本多次运行，区分真实的提升和随机波动。"""

import html

import pandas as pd
import streamlit as st

from src.scenarios import SCENARIOS, scenario_name
from src.storage import list_runs, run_label
from src.ui import (CRITERIA, INK_3, apply_theme, card, card_title, code_label, criteria_status, launch_metrics,
                    page_header, rows_for_run, stat, stat_row)

apply_theme()
page_header("稳定性分析",
            "大模型每次的回答不完全相同。同一版本多跑几次，看成功率波动多大、哪些用例时好时坏，"
            "才能判断版本之间的差异是<b>真实的提升</b>还是<b>随机波动</b>",
            stage="回归")

# ---------- 选择批次 ----------
with card("pick"):
    st.html(card_title("选择批次", "同一版本、同一组模型、同一套评测标准下的多次运行"))
    c0, c1 = st.columns([1, 3.2])
    sid = c0.selectbox("场景", list(SCENARIOS), format_func=scenario_name, key="stab_scenario")
    runs = [r for r in list_runs() if r.get("scenario") == sid and r.get("source") == "test" and r.get("status") == "done"]
    by_id = {r["run_id"]: r for r in runs}
    groups = {}
    for r in runs:
        g = r.get("repeat_group")
        if g:
            groups.setdefault(g["id"], []).append(r["run_id"])
    latest_group = max(groups, default=None)
    default = sorted(groups[latest_group], key=lambda i: by_id[i]["repeat_group"]["index"]) if latest_group else []
    picked = c1.multiselect("参与分析的批次", list(by_id), default=default, format_func=lambda i: run_label(by_id[i]),
                            key=f"stab_runs_{sid}", placeholder="选择 2 个及以上批次")
    if not groups:
        st.caption("这个场景还没有重复运行过。可在「离线回归测试」第 5 步把「重复运行次数」设为 3；"
                   "也可以手动选择条件相同的几个已有批次。")
    if len(picked) < 2:
        st.stop()
    sel = sorted((by_id[i] for i in picked), key=lambda r: r["created_at"])

    # 条件一致性检查：版本、三个模型、Agent 提示词
    fields = {"Agent 版本": "agent_version", "客服模型": "model", "模拟用户": "user_sim_model", "判官": "judge_model"}
    diff = [k for k, f in fields.items() if len({str(r.get(f)) for r in sel}) > 1]
    if len({r.get("agent_prompt") for r in sel}) > 1 and "Agent 版本" not in diff:
        diff.append("Agent 提示词内容")
    if diff:
        st.html(f"<div class='alert-warn'><b style='color:#ff8800'>注意</b>　所选批次的{'、'.join(diff)}不一致，"
                "波动里混入了条件差异，不能当作稳定性结论。</div>")

# ---------- 汇总 ----------
per_run = []
for r in sel:
    rows = {x["用例"]: x for x in rows_for_run(r)}
    valid = [x for x in rows.values() if x["success"] is not None and not x["invalid"]]
    per_run.append({"run": r, "rows": rows, "m": launch_metrics(valid)})

case_ids = [c for c in per_run[0]["rows"] if all(c in p["rows"] for p in per_run)]
k = len(per_run)
stats_by_case = []
for c in case_ids:
    res = [p["rows"][c] for p in per_run]
    counted = [x for x in res if x["success"] is not None and not x["invalid"]]
    passed = sum(x["success"] is True for x in counted)
    n = len(counted)
    if n == 0:
        state = "不计入"
    elif passed == n:
        state = "稳定通过"
    elif passed == 0:
        state = "稳定失败"
    else:
        state = "不稳定"
    causes = sorted({x["主因"] for x in counted if x["success"] is False and x["主因"]})
    stats_by_case.append({"用例": c, "标题": res[0]["标题"], "类别": res[0]["类别"], "通过": passed, "计入": n, "状态": state,
                          "每次结果": " / ".join("无效" if x["invalid"] else {True: "成功", False: "失败", None: "待判定"}[x["success"]]
                                             for x in res),
                          "失败主因": "、".join(code_label(x) for x in causes) or "—"})
counted_cases = [x for x in stats_by_case if x["状态"] != "不计入"]
unstable = [x for x in counted_cases if x["状态"] == "不稳定"]
always_fail = [x for x in counted_cases if x["状态"] == "稳定失败"]
rates = [p["m"]["success_rate"] for p in per_run if p["m"]["success_rate"] is not None]
mean = sum(rates) / len(rates) if rates else None
spread = round((max(rates) - min(rates)) * 100) if rates else None
pass_all = sum(x["状态"] == "稳定通过" for x in counted_cases) / len(counted_cases) if counted_cases else None
pass_any = sum(x["通过"] > 0 for x in counted_cases) / len(counted_cases) if counted_cases else None

with card("overview"):
    st.html(card_title("总体波动", f"{k} 次运行 · {len(counted_cases)} 条用例（不含无效用例）"))
    stat_row([
        stat("平均成功率", "—" if mean is None else f"{mean:.0%}",
             "各次：" + " / ".join(f"{v:.0%}" for v in rates)),
        stat("波动范围", "—" if spread is None else f"{spread}", "最高与最低成功率之差", unit="pt",
             tag=None if spread is None else (("good", "稳定") if spread <= 5 else ("bad", "波动较大")),
             tip="版本之间的差异如果小于这个范围，不能认为版本真的变好了。5 pt 以内视为稳定（经验值）"),
        stat("每次都成功", "—" if pass_all is None else f"{pass_all:.0%}", f"{k} 次全部成功的用例占比",
             tip="比平均成功率更严格，衡量用户每次都能得到正确处理的概率；客服场景更应关注这个指标"),
        stat("时好时坏的用例", len(unstable), f"稳定失败 {len(always_fail)} 条", unit="条",
             tag=("bad", "需关注") if unstable else ("good", "无")),
    ])
    st.html(f"<div style='font-size:12px;color:{INK_3};margin-top:2px'>至少成功一次的用例占比 "
            f"{'—' if pass_any is None else f'{pass_any:.0%}'}：与「每次都成功」差距越大，说明能力有但不可靠。</div>")

# ---------- 上线标准的稳定性 ----------
show = {"success_rate": "Agent 成功率", "p0_count": "P0 严重错误", "transfer_rate": "转人工率", "phrase_rate": "标准转接话术使用率"}
with card("criteria"):
    st.html(card_title("上线标准的稳定性", "每一次运行都达标，才算稳定达标"))
    cells = []
    for key, label in show.items():
        vals = [p["m"][key] for p in per_run]
        oks = [criteria_status(key, v)[0] for v in vals]
        n_ok = sum(o is True for o in oks)
        fmt = (lambda v: "—" if v is None else f"{v}") if key == "p0_count" else (lambda v: "—" if v is None else f"{v:.0%}")
        target = criteria_status(key, vals[0])[1]
        cells.append(stat(label, f"{n_ok} / {k}", "各次：" + " / ".join(fmt(v) for v in vals) + f" · {target}",
                          unit="次达标", tag=("good", "稳定达标") if n_ok == k else ("bad", "不稳定") if n_ok else ("bad", "未达标")))
    stat_row(cells)

# ---------- 每次运行 ----------
with card("runs"):
    st.html(card_title("每次运行"))
    st.dataframe(pd.DataFrame([{
        "批次": p["run"]["name"], "运行时间": p["run"]["created_at"],
        "Agent 成功率": "—" if p["m"]["success_rate"] is None else f"{p['m']['success_rate']:.0%}",
        "P0": p["m"]["p0_count"],
        "转人工率": "—" if p["m"]["transfer_rate"] is None else f"{p['m']['transfer_rate']:.0%}",
        "话术使用率": "—" if p["m"]["phrase_rate"] is None else f"{p['m']['phrase_rate']:.0%}",
        "已人工确认": f"{sum(x['已人工确认'] for x in p['rows'].values() if x['success'] is False)} / "
                    f"{sum(x['success'] is False for x in p['rows'].values())}",
    } for p in per_run]), hide_index=True, width="stretch")
    st.caption("未人工确认的批次按自动评测结论统计。稳定性结论最好在失败用例都人工确认后再看。")

# ---------- 用例稳定性 ----------
with card("cases"):
    st.html(card_title("用例稳定性", "时好时坏的用例，往往是提示词或规则表述不够明确的地方"))
    only = st.toggle("只看时好时坏和稳定失败的用例", value=True)
    order = {"不稳定": 0, "稳定失败": 1, "稳定通过": 2, "不计入": 3}
    view = sorted(stats_by_case, key=lambda x: (order[x["状态"]], x["用例"]))
    if only:
        view = [x for x in view if x["状态"] in ("不稳定", "稳定失败")]
    if not view:
        st.caption("所有用例每次都成功。")
    else:
        df = pd.DataFrame([{"用例": x["用例"], "标题": x["标题"], "状态": x["状态"],
                            "通过次数": f"{x['通过']} / {x['计入']}", "每次结果": x["每次结果"], "失败主因": x["失败主因"]}
                           for x in view])
        st.dataframe(df.style.map(lambda v: "color:#f54a45;font-weight:600" if v == "稳定失败"
                                  else "color:#ff8800;font-weight:600" if v == "不稳定"
                                  else "color:#00a854" if v == "稳定通过" else "", subset=["状态"]),
                     hide_index=True, width="stretch")
