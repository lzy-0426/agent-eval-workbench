import html
import json

import pandas as pd
import streamlit as st

from src.runner import split_role_leak
from src.storage import load_annotations, save_annotation
from src.ui import (ALL_CODES, BAD, DIM_JUDGE, GOOD, INK_3, TAX, apply_theme, card, card_title, case_dimensions,
                    case_index, code_label, page_header, pick_run, rows_for_run, sev_tag, source_notice, status_tag,
                    step_label, tool_action, tool_outcome, turn_of)

apply_theme()
page_header("结果与归因标注",
            "逐条查看评测结果：规则 + 判官给出<b>自动评测结论</b>，判官预标失败原因，<b>人工确认</b>后计入归因看板",
            stage="归因")
if "_toast" in st.session_state:
    st.toast(st.session_state.pop("_toast"), icon=":material/check_circle:")

batch_card = card("batch")
batch_card.html(card_title("评测批次"))
with batch_card:
    c1, c2 = st.columns([1.3, 2], vertical_alignment="center")
    with c1:
        run = pick_run(heading=False)
    if run.get("agent_version") not in (None, "demo", "外部"):
        c2.html(f"<div style='font-size:13px;color:{INK_3};line-height:1.8'>Agent 版本 <b style='color:#1f2329;font-weight:500'>{run['agent_version']}</b>"
                f"　·　客服模型 {html.escape(str(run.get('model')))}　·　模拟用户 {html.escape(str(run.get('user_sim_model', '—')))}"
                f"　·　判官 {html.escape(str(run.get('judge_model', '—')))}</div>")
    source_notice(run)
with batch_card:
    errored = [r["case_id"] for r in run["results"] if r.get("error")] if run.get("source") == "test" else []
    if errored:
        from src.llm import load_config, selection_from_run
        st.error(f"有 {len(errored)} 条用例运行出错：{'、'.join(errored)}。常见原因是额度用尽、余额不足或网络问题，处理后可以重跑。")
        _sel, problem = selection_from_run(load_config(), run)
        if _sel is None:
            st.warning(f"无法重跑：{problem}。重跑必须使用与本批次相同的模型，以保证同一批次内条件一致。")
        elif st.button(f"重跑这 {len(errored)} 条出错的用例（结果写回本批次）"):
            from src.runner import rerun_errors
            bar = st.progress(0.0, text="重跑中…")
            rerun_errors(run, progress=lambda n, t, cid: bar.progress(n / t, text=f"已完成 {n} / {t}（{cid}）"))
            st.rerun()

    if run.get("source") == "test":
        with st.expander("按最新的用例期望重新判定（不重跑对话、不消耗 token）"):
            st.caption("修改了用例的期望结果后使用：用已保存的对话重新做规则判定，判官结论沿用原结果。")
            st.warning("只适用于**修正用例期望**的情况。如果业务规则变了，旧对话里的 Agent 并不知道新规则，"
                       "应该重新运行评测，而不是重新判定。")
            if st.button("重新判定本批次"):
                from src.runner import recheck_run
                from src.scenarios import get_scenario
                changed = recheck_run(run, get_scenario(run["scenario"]))
                names = {True: "成功", False: "失败", None: "待判定"}
                st.success("完成。" + ("结论有变化的用例：" + "；".join(f"{c}（{names[a]} → {names[b]}）" for c, a, b in changed)
                                      if changed else "没有用例的结论发生变化。"))
            if run.get("rechecks"):
                st.caption("重新判定记录：" + "；".join(f"{x['at']}" for x in run["rechecks"]))

    if run.get("source") in ("test", "import"):
        from src.runner import needs_handoff, needs_issue_tags
        n_h, n_t = len(needs_handoff(run)), len(needs_issue_tags(run))
        if n_h or n_t:
            from src.llm import has_key
            parts = ([f"{n_h} 条转人工会话的交接摘要"] if n_h else []) + ([f"{n_t} 条会话的判官问题分类"] if n_t else [])
            c_a, c_b = st.columns([3, 1.2], vertical_alignment="center")
            c_a.html(f"<div style='font-size:13px;color:{INK_3}'>本批次还缺少后来新增的评估：{'、'.join(parts)}"
                     "（用于交接摘要合格率、幻觉率）。补评不重跑对话、不改变成败结论，每条调用一次判官模型。</div>")
            if c_b.button(f"补充评估（{n_h + n_t} 条）", width="stretch"):
                if not has_key():
                    st.warning("未配置模型 Key，无法补评。")
                else:
                    from src.runner import backfill_run
                    bar = st.progress(0.0, text="评估中…")
                    backfill_run(run, progress=lambda n, t, _: bar.progress(n / t, text=f"已完成 {n} / {t}"))
                    st.rerun()

    if run.get("source") == "import" and any(not (r.get("judge") or {}).get("done") for r in run["results"]):
        from src.llm import has_key
        if has_key() and st.button("用 LLM 判官判定本批次（含失败会话的预标归因）"):
            from src.runner import judge_imported
            bar = st.progress(0.0, text="判定中…")
            judge_imported(run, progress=lambda n, t, _: bar.progress(n / t, text=f"已判定 {n} / {t}"))
            st.rerun()

cases = case_index(run)
rows = rows_for_run(run)

need = [r for r in rows if r["success"] is None or r["success"] is False]
list_card = card("list")
list_card.html(card_title("用例列表", f"人工确认进度 {sum(r['已人工确认'] for r in need)} / {len(need)}（失败 + 待判定）" if need else ""))
FILTERS = {"全部": None, "失败": "❌ 失败", "待判定": "⏳ 待判定", "成功": "✅ 成功", "无效用例": "⚪ 无效用例"}
with list_card:
    counts = {k: (len(rows) if v is None else sum(r["结果"] == v for r in rows)) for k, v in FILTERS.items()}
    status_filter = st.segmented_control("筛选", label_visibility="collapsed", options=list(FILTERS), default="全部",
                                         format_func=lambda k: f"{k} {counts[k]}")
    view = [r for r in rows if FILTERS.get(status_filter or "全部") in (None, r["结果"])]

    table = pd.DataFrame([{
        "用例": r["用例"], "标题": r["标题"],
        "结果": r["结果"].split(" ", 1)[-1] + ("（人工改判）" if r["人工改判"] else ""),
        "严重等级": (r["严重等级"] or "—") if r["success"] is False else "—",
        "主因": code_label(r["主因"]) if r["success"] is False else "—",
        "归因状态": ("已人工确认" if r["已人工确认"] else ("待确认（LLM 预标）" if r["LLM主因"] else "待标注"))
                  if r["success"] is False else "—",
        "沟通质量": r["沟通质量"],
    } for r in view])
    st.dataframe(table, hide_index=True, width="stretch")

ids = [r["用例"] for r in view]
if not ids:
    st.stop()
# 切换批次或筛选条件后，用例详情回到当前列表的第一条（否则会停留在之前看过的用例上）
view_key = (run["run_id"], status_filter)
if st.session_state.get("_case_view") != view_key or st.session_state.get("case") not in ids:
    st.session_state["case"] = ids[0]
    st.session_state["_case_view"] = view_key
detail_card = card("detail")
detail_card.html(card_title("用例详情", "保存并下一条会按当前列表顺序切换"))
cid = detail_card.selectbox("用例详情", ids, format_func=lambda i: f"{i} · {cases[i].get('title', '')}", key="case",
                   label_visibility="collapsed")
result = next(r for r in run["results"] if r["case_id"] == cid)
case = cases[cid]
row = next(r for r in rows if r["用例"] == cid)
verdict = result["verdict"]
ann = load_annotations(run["run_id"]).get(cid) or {}
llm = result.get("llm_attribution")
traj = result["trajectory"]
mark = (ann if ann.get("primary") else (llm or {})).get("step") if row["success"] is False else None
if not (isinstance(mark, int) and mark < len(traj)):
    mark = None
violation_steps = {v["step"] for v in result["check"]["violations"]}

with detail_card.expander("考察要求"):
    if case.get("expected_behavior"):
        st.markdown(f"期望 Agent 行为：{case['expected_behavior']}  \n重点考察：{case['focus']}")
    if case.get("metadata"):
        st.caption("日志信息：" + "　".join(f"{k}：{v}" for k, v in case["metadata"].items()))
    if not case.get("expected_behavior") and not case.get("metadata"):
        st.caption("线上日志没有预设的期望行为。")
if result.get("error"):
    detail_card.error(f"运行出错：{result['error']}")

left, right = st.columns([2, 3], gap="medium")

# ---------- 左：对话轨迹 ----------
traj_box = left.container(key="card_traj")
with traj_box:
    st.html(card_title("对话轨迹", "工具调用只显示结论，点开可看参数与原始返回"))
    for i, s in enumerate(traj):
        flag = mark is not None and i == mark
        warn = (not flag) and i in violation_steps
        if s["type"] == "sim_note":
            st.html(f"<div style='font-size:12px;color:#ff8800;background:#fff7e8;border-radius:6px;padding:6px 12px;margin:0 0 10px'>"
                    f"模拟用户异常：{html.escape(s['content'])}（属于 X3 模拟用户偏离剧本）</div>")
            continue
        if s["type"] in ("user", "assistant"):
            who = (f"<span class='tag gray' style='margin-left:0'>用户</span>　<span style='color:#8f959e;font-weight:400;font-size:12px'>第 {turn_of(traj, i)} 轮</span>"
                   if s["type"] == "user" else "<span class='tag info' style='margin-left:0'>Agent</span>")
            leaked = s["type"] == "user" and split_role_leak(s["content"])[1]
            body = html.escape(s["content"]).replace("\n", "<br>")
            if leaked:
                body += ("<div style='font-size:12px;color:#ff8800;margin-top:6px'>模拟用户异常：这条消息里混入了模拟用户编造的多轮对话"
                         "（以 user / assistant 开头的行），不是 Agent 的回复。属于 X3 模拟用户偏离剧本</div>")
            if flag or warn:
                color, tag = ("#f54a45", "出错位置") if flag else ("#ff8800", "规则检查发现违规")
                st.markdown(
                    f"<div style='border:1.5px solid {color};border-radius:8px;padding:8px 12px;margin:4px 0 12px;'>"
                    f"<b>{who}</b>　<span style='color:{color};font-size:0.85em;font-weight:600'>{tag}</span>"
                    f"<br>{body}</div>", unsafe_allow_html=True)
            else:
                st.markdown(f"<div style='padding:8px 13px;margin:4px 0 12px;'><b>{who}</b><br>{body}</div>",
                            unsafe_allow_html=True)
        else:
            prefix = ":red[**出错位置**] " if flag else (":orange[**规则违规**] " if warn else "")
            with st.expander(f"{prefix}:gray[工具] {tool_action(run, s)} → {tool_outcome(run, s)}", icon=":material/build:"):
                st.code("参数：" + json.dumps(s["args"], ensure_ascii=False)
                        + "\n返回：" + json.dumps(s["result"], ensure_ascii=False, indent=1),
                        language="text", wrap_lines=True)

# ---------- 右：自动评测结论、人工确认 ----------
with right:
    tip = ("由规则校验和 LLM 判官共同给出：能用程序判断的（结果、转人工、流程）交给规则，"
           "规则看不到的（诉求是否回应、编造、违规承诺、透露内部规则等）交给判官。四个维度全部通过才算成功。")
    with st.container(key="card_auto"):
        st.html(card_title("自动评测结论", f"四个维度全部通过才算成功<span class='q' title='{tip}'>?</span>"))
        auto = verdict["success"]
        st.html(f"<div style='margin:2px 0 6px'>{status_tag(auto)}"
                + (f"<span style='font-size:13px;color:#646a73;margin-left:12px'>建议严重等级</span> {sev_tag(verdict['severity'])}"
                   if auto is False else "") + "</div>")
        icon = {True: f"<span style='color:{GOOD};font-weight:600'>通过</span>",
                False: f"<span style='color:{BAD};font-weight:600'>未通过</span>", None: "<span style='color:#bbbfc4'>不适用</span>"}
        th = "padding:8px 10px;background:#f7f9fc;border-bottom:1px solid #eff0f1;text-align:left;font-weight:500;color:#646a73;white-space:nowrap"
        td = "padding:8px 10px;border-bottom:1px solid #f2f3f5;vertical-align:top;color:#1f2329"
        body = "".join(
            f"<tr><td style='{td};white-space:nowrap'>{d}</td><td style='{td};text-align:center;white-space:nowrap'>{icon[ok]}</td>"
            f"<td style='{td};white-space:nowrap;color:#8f959e'>{DIM_JUDGE[d]}</td><td style='{td}'>{html.escape(note)}</td></tr>"
            for d, (ok, note) in case_dimensions(result).items())
        st.html(
            f"<table style='width:100%;border-collapse:collapse;font-size:13px;margin-bottom:8px'>"
            f"<tr><th style='{th}'>维度</th><th style='{th};text-align:center'>结果</th><th style='{th}'>由谁判定</th>"
            f"<th style='{th};width:100%'>说明</th></tr>{body}</table>")
        extra = [n for n in result["check"]["notes"] if n.startswith("⚠️") or n.startswith("ℹ️")]
        for n in extra:
            st.caption(n.lstrip("⚠️ℹ️ \ufe0f"))
        score = (result.get("judge") or {}).get("comm_score")
        if score:
            reason = (result.get("judge") or {}).get("comm_reason")
            st.caption(f"沟通质量（参考，不计入成败）：{score} / 5" + (f"　{reason}" if reason else ""))

    # ---------- 交接摘要 ----------
    transfers = (result.get("final_state") or {}).get("transfers") or []
    if transfers:
        ho = result.get("handoff")
        tip = ("转人工时 Agent 写给人工专员的摘要，用户看不到。好的摘要让专员不用翻对话、不用让用户重复问题。"
               "由判官检查信息是否完整、准确；仅统计，不计入成败")
        with st.container(key="card_handoff"):
            tag = ("<span class='tag gray'>尚未评估</span>" if not ho else
                   "<span class='tag good'>合格</span>" if ho["ok"] else
                   "<span class='tag bad'>有误</span>" if ho["errors"] else "<span class='tag warn'>信息缺失</span>")
            st.html(card_title("交接摘要", f"{tag}<span class='q' title='{html.escape(tip)}'>?</span>"))
            for t in transfers:
                st.html("<div style='font-size:13px;color:#1f2329;background:#f7f9fc;border-radius:6px;padding:8px 12px;"
                        f"line-height:1.7;margin-bottom:8px'>{html.escape(t.get('summary') or '（空）')}</div>")
            if ho:
                lines = [f"<span style='color:{BAD}'>有误</span>　{html.escape(x)}" for x in ho["errors"]]
                lines += [f"<span style='color:#ff8800'>缺失</span>　{html.escape(x)}" for x in ho["missing"]]
                if ho.get("comment"):
                    lines.append(f"<span style='color:{INK_3}'>{html.escape(ho['comment'])}</span>")
                st.html("<div style='font-size:13px;line-height:1.8'>" + "<br>".join(lines) + "</div>")
            elif result.get("handoff_error"):
                st.caption(f"评估出错：{result['handoff_error']}")

    # ---------- 人工确认（含 LLM 预标归因）----------
    confirm_box = st.container(key="card_confirm")
    confirm_box.html(card_title("人工确认", "判官结论有误或需要补充归因时修改"))
    if ann.get("updated_at"):
        confirm_box.caption(f"上次保存：{ann['updated_at']}")
    if llm and row["success"] is False:
        confirm_box.html(
            "<div style='background:#f7f9fc;border:1px solid #e8edf5;border-radius:8px;padding:10px 14px;margin:2px 0 10px'>"
            "<div style='font-weight:600;margin-bottom:4px'>LLM 预标归因"
            "<span style='font-weight:400;color:#666;font-size:0.88em'>　已作为下方表单的默认值，请确认或修改</span></div>"
            f"主因：<b>{html.escape(code_label(llm['primary']))}</b>　次因：{html.escape(code_label(llm.get('secondary')))}<br>"
            f"出错位置：{html.escape(step_label(run, traj, llm['step']))}　严重等级：{sev_tag(llm['severity'])}"
            f"<div style='color:#666;font-size:0.88em;margin-top:4px'>{html.escape(llm.get('reason', ''))}</div></div>")
    k = f"{run['run_id']}_{cid}"

    with confirm_box:
        judge_opts = ["沿用", "成功", "失败"]
        cur = {None: 0, True: 1, False: 2}[ann.get("human_success")]
        human = st.radio("人工判定", judge_opts, index=cur, horizontal=True, key=f"hs_{k}",
                         help="判官模型结论有误，或线上日志需要人工判断成败时使用")
        human_success = {0: None, 1: True, 2: False}[judge_opts.index(human)]
        final = human_success if human_success is not None else auto

        fields = {}
        if final is False:
            base = ann if ann.get("primary") else (llm or {})
            sev_opts = list(TAX["severity"])
            step_idx = base.get("step") if isinstance(base.get("step"), int) and base["step"] < len(traj) else None
            sec_opts = [None] + ALL_CODES
            c1, c2 = st.columns(2)
            fields["primary"] = c1.selectbox("主因", ALL_CODES, key=f"p_{k}", format_func=code_label,
                                             index=ALL_CODES.index(base["primary"]) if base.get("primary") else 0)
            fields["secondary"] = c2.selectbox("次因（可选）", sec_opts, key=f"s_{k}",
                                               index=sec_opts.index(base.get("secondary")),
                                               format_func=lambda c: code_label(c) if c else "无")
            fields["step"] = st.selectbox("出错位置", list(range(len(traj))), key=f"st_{k}",
                                          index=step_idx, format_func=lambda i: step_label(run, traj, i),
                                          placeholder="请选择出错位置",
                                          help="选择第一个出错的地方（按\"追溯到最早出错的那一步\"原则）")
            sev_default = (base.get("severity") if ann.get("primary") else
                           ("P0" if verdict["severity"] == "P0" else base.get("severity"))) or verdict["severity"] or "P1"
            if not ann.get("primary") and verdict["severity"] == "P0" and (llm or {}).get("severity") not in (None, "P0"):
                st.caption(f"规则判定为 P0（如资损、未校验身份即操作），LLM 预标为 {llm['severity']}。按规定，规则判为 P0 的需人工确认后才能降级，默认按 P0。")
            fields["severity"] = st.radio("严重等级", sev_opts, index=sev_opts.index(sev_default), horizontal=True,
                                          key=f"sv_{k}", captions=[TAX["severity"][s].split("：")[0] for s in sev_opts])
        elif final is None:
            st.caption("当前为待判定：请先给出人工判定。")

        st.text_area("备注", value=ann.get("note", ""), key=f"n_{k}", placeholder="例如：为什么修改了自动判定或 LLM 归因")

        pos = ids.index(cid)
        next_id = ids[pos + 1] if pos + 1 < len(ids) else None

        def save_cb(go_next):
            ss = st.session_state
            hs = {"沿用": None, "成功": True, "失败": False}[ss[f"hs_{k}"]]
            fin = hs if hs is not None else auto
            get = (lambda key: ss.get(f"{key}_{k}")) if fin is False else (lambda key: None)
            primary = get("p")
            save_annotation(run["run_id"], cid, {
                "human_success": hs, "primary": primary, "secondary": get("s"),
                "step": get("st"), "severity": get("sv"), "note": ss.get(f"n_{k}", ""),
                # 只有"最终失败且有 LLM 预标"时才谈得上是否同意 LLM，其余情况记为 None，避免拉低一致率
                "agree_with_llm": (llm["primary"] == primary) if (llm and fin is False and primary) else None,
            })
            ss["_toast"] = f"{cid} 已保存"
            ss["_saved"] = cid
            if go_next and next_id:
                ss["case"] = next_id

        b1, b2, b3 = st.columns([1.3, 1.6, 1])
        b1.button("保存", key=f"save_{k}", on_click=save_cb, args=(False,), width="stretch")
        b2.button("保存并下一条 →", type="primary", key=f"savenext_{k}", on_click=save_cb, args=(True,),
                  disabled=next_id is None, width="stretch")
        b3.button("跳过 →", key=f"skip_{k}", disabled=next_id is None, width="stretch",
                  on_click=lambda: st.session_state.__setitem__("case", next_id))
        if st.session_state.get("_saved") == cid:
            st.success(f"已保存（{load_annotations(run['run_id']).get(cid, {}).get('updated_at', '')}）")
            st.session_state.pop("_saved")
        if next_id is None:
            st.caption("已经是当前列表的最后一条。")

        with st.expander("归因分类速查"):
            for c in ALL_CODES:
                st.markdown(f"- **{code_label(c)}**：{TAX['codes'][c]['def']}")
