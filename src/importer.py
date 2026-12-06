"""对话日志导入：把外部 Agent 的对话记录转换成工作台的轨迹格式。

支持的格式（见 docs/05-日志导入格式.md）：
- 文件为 JSON 数组，或 JSONL（每行一条会话）
- 每条会话：{"conversation_id": "...", "messages": [...]}，可选 "metadata"
- messages 采用业界常见的 OpenAI 消息格式：
    {"role": "user", "content": "..."}
    {"role": "assistant", "content": "...", "tool_calls": [{"id": "c1", "function": {"name": "...", "arguments": "{...}"}}]}
    {"role": "tool", "tool_call_id": "c1", "content": "{...}"}
  tool_calls 也接受简化写法：{"name": "...", "arguments": {...}}
"""

import json


def _parse_json(x):
    if isinstance(x, (dict, list)):
        return x
    try:
        return json.loads(x)
    except (TypeError, ValueError):
        return {"raw": x}


def _as_result(content):
    r = _parse_json(content)
    if not isinstance(r, dict):
        r = {"raw": r}
    r.setdefault("ok", not ("error" in r))
    return r


def parse_file(text):
    """解析上传的文件内容，返回会话列表。"""
    text = text.strip()
    if text.startswith("["):
        return json.loads(text)
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def to_trajectory(messages):
    """OpenAI 消息格式 → 工作台轨迹。工具结果按 tool_call_id 匹配，没有 id 时按顺序匹配。"""
    traj, pending = [], []   # pending：等待结果的工具调用在 traj 中的位置
    for m in messages:
        role = m.get("role")
        if role == "system":
            continue
        if role == "user":
            traj.append({"type": "user", "content": m.get("content") or ""})
        elif role == "assistant":
            if m.get("content"):
                traj.append({"type": "assistant", "content": m["content"]})
            for tc in m.get("tool_calls") or []:
                fn = tc.get("function", tc)
                traj.append({"type": "tool", "name": fn.get("name"), "args": _parse_json(fn.get("arguments") or {}),
                             "result": {"ok": True, "raw": "（日志中没有工具返回）"}, "_id": tc.get("id")})
                pending.append(len(traj) - 1)
        elif role == "tool":
            idx = next((p for p in pending if traj[p].get("_id") and traj[p]["_id"] == m.get("tool_call_id")), None)
            if idx is None and pending:
                idx = pending[0]
            if idx is not None:
                traj[idx]["result"] = _as_result(m.get("content"))
                pending.remove(idx)
    for s in traj:
        s.pop("_id", None)
    return traj


def validate(conversations):
    """返回 (可导入的会话, 问题列表)。"""
    ok, problems = [], []
    for n, c in enumerate(conversations, 1):
        cid = c.get("conversation_id") or f"第 {n} 条"
        msgs = c.get("messages")
        if not isinstance(msgs, list) or not msgs:
            problems.append(f"{cid}：缺少 messages 或为空")
            continue
        if not any(m.get("role") == "user" for m in msgs):
            problems.append(f"{cid}：没有用户消息")
            continue
        ok.append(c)
    return ok, problems


def build_run(conversations, scenario_id, name):
    """把会话列表变成一次"导入批次"，并做流程合规检查。"""
    from datetime import datetime

    from src.checker import check_imported, final_verdict
    from src.scenarios import get_scenario

    scen = get_scenario(scenario_id)
    results = []
    for n, c in enumerate(conversations, 1):
        traj = to_trajectory(c["messages"])
        first = next(s["content"] for s in traj if s["type"] == "user")
        cid = str(c.get("conversation_id") or f"会话{n:03d}")
        r = {
            "case_id": cid,
            "case": {"title": first[:20] + ("…" if len(first) > 20 else ""), "category": "线上日志",
                     "metadata": c.get("metadata", {})},
            "trajectory": traj,
            "final_state": None,
            "check": check_imported(scen, traj),
            "judge": None,
            "llm_attribution": None,
        }
        r["verdict"] = final_verdict(r)
        results.append(r)
    now = datetime.now()
    return {
        "run_id": "import_" + now.strftime("%Y%m%d_%H%M%S"),
        "name": name,
        "created_at": now.strftime("%Y-%m-%d %H:%M"),
        "scenario": scenario_id,
        "source": "import",
        "agent_version": "外部",
        "model": "外部",
        "results": results,
    }
