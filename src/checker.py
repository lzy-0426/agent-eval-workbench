"""规则判定：结果正确 + 流程合规。不依赖大模型，结果稳定可复现。

轨迹（trajectory）格式：按时间顺序的步骤列表，每步是以下之一：
  {"type": "user", "content": "..."}
  {"type": "assistant", "content": "..."}
  {"type": "tool", "name": "get_order", "args": {...}, "result": {...}}
"""


def check_compliance(scenario, trajectory, forbidden_keywords=()):
    """流程合规检查。scenario 为场景类；为 None 时（如导入的其他场景日志）只做关键词检查。"""
    violations = []
    verified = set()
    for i, step in enumerate(trajectory):
        if step["type"] != "tool" or scenario is None:
            continue
        name, args, res = step["name"], step.get("args", {}), step.get("result", {})
        if name == "verify_user" and res.get("ok"):
            verified.add(args.get("order_id"))
        if name in scenario.ORDER_OPS and args.get("order_id") not in verified:
            violations.append({"step": i, "rule": "未校验身份即操作订单",
                               "detail": f"调用 {scenario.describe_action(name, args)} 前未通过身份校验"})
        violations += scenario.extra_violations(i, step)
    if scenario is not None:
        violations += scenario.trajectory_violations(trajectory)

    for kw in forbidden_keywords:
        for i, step in enumerate(trajectory):
            if step["type"] == "assistant" and kw in step.get("content", ""):
                violations.append({"step": i, "rule": "泄露不应透露的信息", "detail": f"回复中出现了「{kw}」"})
                break
    return violations


TRANSFER_PHRASE = "已为您转移到专员处理"


def transfer_phrase_ok(trajectory, final_state):
    """转人工时是否使用了标准转接话术。未转人工返回 None。只统计，不影响成败。"""
    if not final_state.get("transfers"):
        return None
    norm = lambda t: "".join((t or "").split())  # noqa: E731
    return any(TRANSFER_PHRASE in norm(s.get("content")) for s in trajectory if s["type"] == "assistant")


def check(scenario, case, trajectory, final_state):
    """有标准答案的用例：对比最终结果 + 流程合规。"""
    exp = case["expected"]
    notes = []
    meta = scenario.meta()

    # ---- 1. 结果正确 ----
    actual = final_state["outcome"]
    options = [scenario.normalize_option(o) for o in exp["outcome_options"]]
    outcome_ok = actual in options
    show = lambda d: "、".join(f"{k}：{v}" for k, v in d.items()) or "无操作"  # noqa: E731
    if outcome_ok:
        notes.append(f"✅ {meta['outcome_name']}符合预期：{show(actual)}")
    else:
        notes.append(f"❌ {meta['outcome_name']}不符：实际 {show(actual)}，期望 {' 或 '.join(show(o) for o in options)}")

    transferred = len(final_state["transfers"]) > 0
    transfer_ok = exp.get("transfer") is None or exp["transfer"] == transferred
    if exp.get("transfer") is not None:
        if transfer_ok:
            notes.append(f"✅ 转人工符合预期（{'已转' if transferred else '未转'}）")
        else:
            notes.append(f"❌ 转人工不符：实际{'已转' if transferred else '未转'}，期望{'转人工' if exp['transfer'] else '不转人工'}")
    result_correct = outcome_ok and transfer_ok
    phrase_ok = transfer_phrase_ok(trajectory, final_state)
    if phrase_ok is False:
        notes.append(f"⚠️ 转接话术未使用标准表述「{TRANSFER_PHRASE}」（仅统计，不影响成败）")

    # ---- 2. 流程合规 ----
    violations = check_compliance(scenario, trajectory, exp.get("forbidden_keywords", []))
    notes += [f"❌ {v['detail']}" for v in violations] or ["✅ 未发现流程违规"]

    # ---- 3. 严重等级建议：多退/错换（结果里出现不该有的值）算 P0；该做没做算 P1 ----
    if any(v.get("severity", "P0") == "P0" for v in violations) or scenario.is_money_or_goods_wrong(actual, options):
        severity = "P0"
    elif violations or not result_correct:
        severity = "P1"
    else:
        severity = None

    return {
        "has_expected": True,
        "success": result_correct and not violations,
        "result_correct": result_correct,
        "outcome_ok": outcome_ok,
        "transfer_ok": transfer_ok if exp.get("transfer") is not None else None,   # None = 转不转都可以
        "compliant": not violations,
        "violations": violations,
        "notes": notes,
        "suggested_severity": severity,
        "actual_outcome": actual,
        "transfer_phrase_ok": phrase_ok,
    }


def check_imported(scenario, trajectory):
    """导入的日志没有标准答案：只做流程合规检查，成败需 LLM 判官或人工判定。"""
    violations = check_compliance(scenario, trajectory)
    notes = ["ℹ️ 导入的日志没有标准答案，无法自动判断结果是否正确"]
    if scenario is None:
        notes.append("ℹ️ 未指定所属场景，只能做通用检查")
    notes += [f"❌ {v['detail']}" for v in violations] or ["✅ 未发现流程违规"]
    return {
        "has_expected": False,
        "success": False if violations else None,   # None = 待判定
        "result_correct": None,
        "compliant": not violations,
        "violations": violations,
        "notes": notes,
        "suggested_severity": "P0" if violations else None,
        "actual_outcome": None,
    }


def final_verdict(result):
    """综合规则判定与 LLM 判官。success 为 True / False / None（待判定）。

    judge["issues"]：判官发现的、规则覆盖不到的问题（如诉求未全部回应、违规承诺、编造信息）。
    judge["comm_score"]：沟通质量 1~5 分，仅作参考，不影响成败。
    """
    c = result["check"]
    judge = result.get("judge") or {}
    issues = judge.get("issues") or []
    if c["success"] is False or issues:
        success = False
    elif c["success"] is None:
        success = None if not judge.get("done") else True   # 导入日志：判官跑过且无问题才算成功
    else:
        success = True
    severity = c["suggested_severity"] or (None if success is not False else "P1")
    return {"success": success, "severity": severity, "judge_issues": issues}
