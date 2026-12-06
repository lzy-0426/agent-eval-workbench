from pathlib import Path

import pandas as pd
import streamlit as st

from src.importer import build_run, parse_file, to_trajectory, validate
from src.scenarios import SCENARIOS, scenario_name
from src.storage import save_run
from src.ui import INK_3, apply_theme, card, card_title, page_header

ROOT = Path(__file__).resolve().parent.parent
SAMPLE = ROOT / "data" / "samples" / "import_example.json"

apply_theme()
page_header("线上日志评测",
            "离线分析线上的真实对话：将已上线 Agent 产生的对话日志导出后上传，用同一套流程完成<b>效果判定与归因分析</b>。"
            "导入的日志<b>没有标准答案</b>，系统自动做流程合规检查，成败由判官或人工判定",
            models=["判官"], stage="评测")

# ---------- 1. 上传 ----------
with card("u1"):
    st.html(card_title("上传日志文件", "支持 JSON 数组或 JSONL（每行一条会话）", step=1))
    up = st.file_uploader("上传日志文件", type=["json", "jsonl"], label_visibility="collapsed")
    use_sample = st.checkbox("没有文件？先用示例文件试试", value=up is None)
    with st.expander("文件格式说明"):
        st.markdown(
            """
- 支持 **JSON 数组**或 **JSONL**（每行一条会话）
- 每条会话包含 `conversation_id`、`messages`，可选 `metadata`（如渠道、Agent 版本）
- `messages` 采用业界常见的 OpenAI 消息格式：`user` / `assistant`（可带 `tool_calls`）/ `tool`
- 详细说明见 `docs/05-日志导入格式.md`
"""
        )
        st.download_button("下载示例文件（4 条换货会话）", SAMPLE.read_bytes(), file_name="import_example.json",
                           mime="application/json")

text = up.getvalue().decode("utf-8") if up else (SAMPLE.read_text(encoding="utf-8") if use_sample else None)
if not text:
    st.stop()

try:
    convs, problems = validate(parse_file(text))
except ValueError as e:
    st.error(f"文件解析失败，请检查是否为合法的 JSON / JSONL：{e}")
    st.stop()

# ---------- 2. 预览 ----------
with card("u2"):
    st.html(card_title("预览", "示例文件" if not up else up.name, step=2))
    if problems:
        st.html("<div class='alert-warn'><b style='color:#ff8800'>注意</b>　以下会话格式有问题，将被跳过：<br>"
                + "<br>".join(f"· {p}" for p in problems) + "</div>")
    if not convs:
        st.error("没有可导入的会话。")
        st.stop()
    preview = []
    for c in convs:
        traj = to_trajectory(c["messages"])
        preview.append({
            "会话 ID": c.get("conversation_id", "—"),
            "首句": next(s["content"] for s in traj if s["type"] == "user")[:30],
            "轮次": sum(s["type"] == "user" for s in traj),
            "工具调用": sum(s["type"] == "tool" for s in traj),
            "工具": "、".join(dict.fromkeys(s["name"] for s in traj if s["type"] == "tool")) or "—",
        })
    df = pd.DataFrame(preview)
    stats = [("可导入会话", f"{len(convs)}<span class='unit'> 条</span>"),
             ("格式问题", f"{len(problems)}<span class='unit'> 条</span>"),
             ("平均轮次", f"{df['轮次'].mean():.1f}"),
             ("含工具调用", f"{(df['工具调用'] > 0).sum()}<span class='unit'> 条</span>")]
    for col, (lab, val) in zip(st.columns(4), stats):
        col.html(f"<div class='stat'><div class='lab'>{lab}</div><div class='val sm'>{val}</div></div>"
                 "<style>.stat .unit{font-size:14px;font-weight:400;color:#646a73}</style>")
    st.dataframe(df, hide_index=True, width="stretch")

# ---------- 3. 导入 ----------
with card("u3"):
    st.html(card_title("导入设置", step=3))
    opts = list(SCENARIOS) + [None]
    c1, c2 = st.columns(2)
    scen = c1.selectbox("所属场景", opts, format_func=scenario_name, index=0 if up else opts.index("exchange"),
                        help="选择场景后会按该场景的规则做流程合规检查（如身份校验前置）；选\"其他\"则只做通用检查")
    name = c2.text_input("批次名称", value=(up.name if up else "示例日志") + " 导入")
    if st.button("导入", type="primary"):
        run = build_run(convs, scen, name)
        save_run(run)
        n_fail = sum(r["verdict"]["success"] is False for r in run["results"])
        st.success(f"已导入 {len(run['results'])} 条会话，规则检查发现 {n_fail} 条违规。"
                   f"请到「结果与归因标注」选择批次「{name}」进行判定和归因。")
    st.html(f"<div style='font-size:12px;color:{INK_3}'>导入后在「结果与归因标注」中用判官模型判定成败并预标归因，再人工确认。</div>")
