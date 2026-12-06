import random
from datetime import datetime

import pandas as pd
import streamlit as st

from src.llm import (MODEL_ROLES, check_connection, default_selection, has_key, load_config, model_options, total_usage,
                     usage_alert)
from src.storage import list_runs, run_label
from src.runner import agent_prompt_versions, load_agent_prompt, run_eval
from src.scenarios import SCENARIOS, scenario_name
from src.ui import INK_3, apply_theme, card, card_title, page_header, rows_for_run

apply_theme()
page_header("离线回归测试",
            "使用模拟用户按照测试用例与 Agent 对话，在正式上线前验证 Agent 改动的效果："
            "<b>Badcase 是否修复</b>，<b>Goodcase 是否保持稳定</b>",
            models=["客服 Agent", "模拟用户", "判官"], stage="评测")

with card("s1"):
    st.html(card_title("选择场景", step=1))
    c1, c2 = st.columns([1, 2.6], vertical_alignment="center")
    sid = c1.selectbox("场景", list(SCENARIOS), format_func=scenario_name, key="run_scenario", label_visibility="collapsed")
    scen = SCENARIOS[sid]
    meta = scen.meta()
    c2.html(f"<div style='font-size:13px;color:{INK_3}'>{meta['description']}</div>")

s2 = card("s2")
s2.html(card_title("选择模型", "Key 只保存在本机 .env，不在页面上填写", step=2))

with s2:
    cfg = load_config()
    if not has_key(cfg):
        st.warning("尚未配置 API Key：用 VS Code 打开项目根目录的 `.env` 文件，把第一行的「在这里填你的Key」替换成你的 Key，保存后刷新本页。")
        st.stop()

    opts = model_options(cfg)
    labels = {o["id"]: o["label"] for o in opts}
    defaults = default_selection(cfg)
    ROLE_HELP = {
        "AGENT_MODEL": "被评测的产品本身。换客服模型属于产品迭代，可以和之前的批次对比",
        "USER_SIM_MODEL": "扮演用户的测试工具。属于评测标准，更换后不能和之前的批次直接对比",
        "JUDGE_MODEL": "负责判定与归因预标。属于评测标准，更换后不能和之前的批次直接对比",
    }
    ROLE_TAG = {"AGENT_MODEL": "被评测的产品", "USER_SIM_MODEL": "测试工具", "JUDGE_MODEL": "评测标准"}
    selection = {}
    for col, (role, name) in zip(st.columns(3), MODEL_ROLES.items()):
        ids = list(labels)
        selection[role] = col.selectbox(f"{name}（{ROLE_TAG[role]}）", ids, format_func=labels.get, key=f"model_{role}",
                                        index=ids.index(defaults[role]) if defaults[role] in ids else 0, help=ROLE_HELP[role])
    st.caption("下拉框列出 `.env` 中已配置的模型，新增模型的方法见 `.env.example`。")

    # 评测标准一致性提醒：与本场景最近一个正式批次比较
    prev = next((r for r in list_runs() if r.get("scenario") == scen.scenario_id and r.get("source") == "test"
                 and r.get("status") == "done"), None)
    if prev:
        changed = [MODEL_ROLES[r] for r, f in (("USER_SIM_MODEL", "user_sim_model"), ("JUDGE_MODEL", "judge_model"))
                   if prev.get(f) and prev[f] != labels[selection[r]]]
        if changed:
            st.warning(f"你更换了{'、'.join(changed)}（最近批次「{prev['name']}」用的是"
                       f"{'、'.join(prev[f] for r, f in (('USER_SIM_MODEL', 'user_sim_model'), ('JUDGE_MODEL', 'judge_model')) if MODEL_ROLES[r] in changed)}）。"
                       "这属于评测标准变更，本次结果不能直接与之前的批次对比。")


    @st.cache_data(ttl=3600, show_spinner=False)
    def _ready(conns, selection_items):
        return check_connection(load_config(), dict(selection_items))


    sel_key = tuple(sorted(selection.items()))
    conns = tuple((o["key"], o["url"], o["model"]) for o in opts if o["id"] in selection.values())
    res = st.session_state.get("ready_result")
    # 检测结果只对同一组模型有效，且 30 分钟后失效（期间可能出现余额用尽等情况）
    fresh = bool(res and res[0] == sel_key and len(res) > 2 and (datetime.now() - res[2]).total_seconds() < 1800)
    if st.button("重新检测" if fresh else "检测是否就绪"):
        _ready.clear()
        with st.spinner("正在检测三个模型…"):
            st.session_state["ready_result"] = (sel_key, _ready(conns, sel_key), datetime.now())
        res = st.session_state["ready_result"]
        fresh = True
    if not fresh:
        st.info("选好模型后，点击「检测是否就绪」。检测通过后显示下面的步骤。"
                + ("（上次检测已超过 30 分钟，请重新检测）" if res and res[0] == sel_key else ""))
        st.stop()
    ok, err = res[1]
    if not ok:
        st.error(f"连接失败：{err}")
        st.caption("常见原因：Key 填错、账户余额不足、额度用尽、网络问题、模型名称有误（在 `.env` 中修改）。处理后再次点击检测。")
        st.stop()
    st.success(f"三个模型均已就绪（{res[2]:%H:%M} 检测；检测的是模型连接，与场景无关，切换场景无需重新检测，30 分钟内有效）")
    if alert := usage_alert(cfg):
        st.warning(alert)
    st.caption(f"大模型累计用量：约 {total_usage() / 1e4:,.1f} 万 tokens")

versions = agent_prompt_versions(scen.scenario_id)
if not versions:
    st.error(f"没有找到提示词文件：prompts/agent/{scen.scenario_id}_v1.md")
    st.stop()

with card("s3"):
    st.html(card_title("选择 Agent 版本", f"对应文件 prompts/agent/{scen.scenario_id}_&lt;版本&gt;.md，新建文件即新增版本", step=3))
    c1, _ = st.columns([1, 2.6])
    version = c1.selectbox("提示词版本", versions, index=len(versions) - 1, label_visibility="collapsed")
    with st.expander("查看提示词内容"):
        st.code(load_agent_prompt(scen.scenario_id, version), language="markdown", wrap_lines=True)

with card("s4"):
    st.html(card_title("选择用例", "用例较多时可按类别、上次失败或抽样选择", step=4))
    cases = scen.load_cases()
    all_ids = [c["id"] for c in cases]
    by_id = {c["id"]: c for c in cases}
    sid = scen.scenario_id
    hist = [r for r in list_runs() if r.get("scenario") == sid and r.get("source") == "test" and r.get("status") == "done"]
    last_status = {r["用例"]: r["结果"] for r in rows_for_run(hist[0])} if hist else {}

    MODES = ["全部", "按类别", "上次失败的", "随机抽样", "手动挑选"]
    mode = st.segmented_control("选择方式", MODES, default="全部", key=f"mode_{sid}", label_visibility="collapsed") or "全部"
    if mode == "全部":
        picked = all_ids
    elif mode == "按类别":
        cats = sorted({c["category"] for c in cases})
        sel = st.pills("用例类别", cats, selection_mode="multi", default=cats, key=f"cats_{sid}")
        picked = [c["id"] for c in cases if c["category"] in sel]
    elif mode == "上次失败的":
        if not hist:
            st.info("这个场景还没有跑过评测。")
            picked = []
        else:
            bi = st.selectbox("参照批次", range(len(hist)), format_func=lambda i: run_label(hist[i]), key=f"ref_{sid}")
            picked = [r["用例"] for r in rows_for_run(hist[bi]) if r["success"] is False and not r["invalid"] and r["用例"] in by_id]
            if not picked:
                st.info("参照批次没有失败的用例。")
            st.caption("适合改完提示词后快速验证失败用例修好没有。按人工确认后的结论统计，不含无效用例。")
    elif mode == "随机抽样":
        c1, c2 = st.columns(2)
        n = c1.number_input("抽取条数", 1, len(cases), min(10, len(cases)), key=f"n_{sid}")
        seed = c2.number_input("随机种子", 0, 9999, 1, key=f"seed_{sid}", help="种子相同，抽到的用例就相同，便于复现和对比")
        groups = {}
        for c in cases:
            groups.setdefault(c["category"], []).append(c["id"])
        # 按类别等比例分配名额（最大余数法），保证每类用例都有代表
        quota = {g: n * len(v) / len(cases) for g, v in groups.items()}
        alloc = {g: int(q) for g, q in quota.items()}
        for g in sorted(quota, key=lambda g: quota[g] - alloc[g], reverse=True)[: n - sum(alloc.values())]:
            alloc[g] += 1
        rng = random.Random(seed)
        chosen = {x for g, v in groups.items() for x in rng.sample(v, min(alloc[g], len(v)))}
        picked = [x for x in all_ids if x in chosen]
        st.caption("按用例类别等比例抽样，每类用例都会有代表。")
    else:   # 手动挑选
        q = st.text_input("搜索", placeholder="输入编号、标题或类别筛选，例如：转人工", key=f"q_{sid}")
        table = pd.DataFrame([{"编号": c["id"], "类别": c["category"], "标题": c["title"],
                               "上次结果": last_status.get(c["id"], "—")} for c in cases])
        if q:
            table = table[table.apply(lambda r: q in f"{r['编号']} {r['类别']} {r['标题']}", axis=1)]
        event = st.dataframe(table, hide_index=True, width="stretch", height=min(38 * len(table) + 40, 380),
                             on_select="rerun", selection_mode="multi-row", key=f"pick_{sid}_{q}")
        picked = table.iloc[event.selection.rows]["编号"].tolist() if len(table) else []
        st.caption("勾选表格左侧的方框选择用例。「上次结果」来自本场景最近一个批次。")

# 已选汇总：条数、预计消耗与耗时
tok = [r["usage"]["合计"] / len(r["results"]) for r in hist if r.get("usage", {}).get("合计") and r["results"]]
est_tok = f"{len(picked) * sum(tok) / len(tok) / 1e4:,.0f}" if tok and picked else "—"
mins = -(-len(picked) // 4) * 40 / 60
s5 = card("s5")
s5.html(card_title("开始评测", step=5))
with s5:
    c1, c2, _ = st.columns([1.4, 1, 1.6])
    name = c1.text_input("批次名称", value=f"{version} 基线" if version == "v1" else f"{version}")
    repeats = c2.number_input("重复运行次数", 1, 5, 1, key=f"repeat_{sid}",
                              help="同一版本连续运行多次，用于稳定性分析：大模型每次的回答不完全相同，"
                                   "多跑几次才能区分真实的提升和随机波动。建议 3 次")
    total_tok = f"{float(est_tok.replace(',', '')) * repeats:,.0f}" if est_tok != "—" else "—"
    stats = [("已选用例", f"{len(picked)}<span class='unit'> / {len(cases)} 条</span>", ""),
             ("运行次数", f"{repeats}<span class='unit'> 次</span>", ""),
             ("预计消耗", f"{total_tok}<span class='unit'> 万 tokens</span>", "按本场景历史批次的平均每条消耗估算"),
             ("预计耗时", f"{max(mins, 1) * repeats:.0f}<span class='unit'> 分钟</span>" if picked else "—",
              "按 4 条并行、每条约 40 秒估算；多次运行依次进行")]
    for col, (lab, val, tip) in zip(st.columns(4), stats):
        q = f"<span class='q' title='{tip}'>?</span>" if tip else ""
        col.html(f"<div class='stat'><div class='lab'>{lab}{q}</div><div class='val sm'>{val}</div></div>"
                 "<style>.stat .unit{font-size:14px;font-weight:400;color:#646a73}</style>")
    if picked and len(picked) < len(cases):
        st.html("<div class='alert-warn'><b style='color:#ff8800'>注意</b>　正式基线和版本对比请选择「全部」："
                "只跑部分用例，看不到其余用例有没有被带坏。</div>")
    if repeats > 1:
        st.caption(f"将生成 {repeats} 个批次（名称后加「第 n/{repeats} 次」），运行结束后可在「稳定性分析」页查看波动。")
    if picked:
        with st.expander(f"查看已选用例（{len(picked)} 条）"):
            st.dataframe(pd.DataFrame([{"编号": x, "类别": by_id[x]["category"], "标题": by_id[x]["title"]} for x in picked]),
                         hide_index=True, width="stretch")
    start = st.button("开始运行", type="primary", disabled=not picked)
if start:
    with s5:
        bar = st.progress(0.0, text="准备中…")
        log = st.empty()
        log.info("运行中，请不要关闭或刷新页面。每条用例约需 20~60 秒，多条会同时进行。")
        group_id = datetime.now().strftime("rep_%Y%m%d_%H%M%S")
        done_runs = []
        for k in range(repeats):
            tag = f"第 {k + 1}/{repeats} 次：" if repeats > 1 else ""

            def progress(n, total, cid, tag=tag):
                bar.progress(n / total, text=f"{tag}已完成 {n} / {total}（刚完成：{cid}）")

            extra = {"repeat_group": {"id": group_id, "index": k + 1, "total": repeats}} if repeats > 1 else None
            done_runs.append(run_eval(scen.scenario_id, version, picked,
                                      f"{name} · 第 {k + 1}/{repeats} 次" if repeats > 1 else name,
                                      progress=progress, selection=selection, extra=extra))
        log.empty()
        for run in done_runs:
            res = run["results"]
            errors = [r for r in res if r.get("error")]
            ok = sum(r["verdict"]["success"] is True for r in res)
            used = run.get("usage", {})
            st.success(f"「{run['name']}」完成：{len(res)} 条，成功 {ok} 条，失败 {sum(r['verdict']['success'] is False for r in res)} 条。"
                       f"本次消耗约 {used.get('合计', 0) / 1e4:,.1f} 万 tokens。")
            if errors:
                st.error("以下用例运行出错（如网络问题、余额不足），可在「结果与归因标注」中重跑：\n\n"
                         + "\n".join(f"- {r['case_id']}：{r['error']}" for r in errors))
        st.caption("到「结果与归因标注」或「归因看板」查看各批次" + ("，到「稳定性分析」查看多次运行的波动。" if repeats > 1 else "。"))
