"""评测运行：客服 Agent × 模拟用户 跑完一条用例 → 规则判定 → LLM 判官 → 失败用例 LLM 预标归因。"""

import json
import re
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

from src.checker import check, final_verdict
from src.llm import (MODEL_ROLES, chat, default_selection, load_config, load_usage, make_clients, parse_json,
                     selection_from_run)
from src.scenarios import get_scenario
from src.storage import save_run

ROOT = Path(__file__).resolve().parent.parent
PROMPTS = ROOT / "prompts"
TAX = json.loads((ROOT / "data" / "taxonomy.json").read_text(encoding="utf-8"))

MAX_TURNS = 8          # 用户最多说几轮
MAX_TOOL_ROUNDS = 10   # Agent 每轮最多连续调用几次工具（超过视为卡住）。2026-12-07 由 6 调为 10，见 docs/06
END_MARK = "[结束]"


# ---------- 提示词 ----------

def agent_prompt_versions(scenario_id):
    return sorted(p.stem.split("_", 1)[1] for p in (PROMPTS / "agent").glob(f"{scenario_id}_*.md"))


def load_agent_prompt(scenario_id, version):
    return (PROMPTS / "agent" / f"{scenario_id}_{version}.md").read_text(encoding="utf-8")


def _tpl(name):
    return (PROMPTS / name).read_text(encoding="utf-8")


# ---------- 文本化 ----------

ROLE_DEFAULTS = {"sim_role": "一位电商平台的顾客", "agent_desc": "售后客服", "judge_role": "电商客服质检专家"}


def roles(scen):
    """提示词中的角色称呼。各场景可在 scenario.json 中覆盖；未覆盖时与原提示词文字完全一致。"""
    meta = scen.meta() if scen is not None else {}
    return {k: meta.get(k, v) for k, v in ROLE_DEFAULTS.items()}


def policies_text(scen):
    if scen is None:
        return "（未指定场景，无业务规则）"
    return "\n".join(f"【{k}】\n" + "\n".join(f"- {r}" for r in v) for k, v in scen.load_policies().items())


def taxonomy_text():
    return "\n".join(f"- {c}（{TAX['groups'][c[0]]}）{v['name']}：{v['def']}" for c, v in TAX["codes"].items())


def transcript(traj, with_index=False):
    lines = []
    for i, s in enumerate(traj):
        tag = f"[#{i}] " if with_index else ""
        if s["type"] == "user":
            lines.append(f"{tag}用户：{s['content']}")
        elif s["type"] == "assistant":
            lines.append(f"{tag}客服：{s['content']}")
        elif s["type"] == "sim_note":
            lines.append(f"{tag}（系统备注：{s['content']}）")
        else:
            lines.append(f"{tag}客服调用工具 {s['name']}({json.dumps(s.get('args', {}), ensure_ascii=False)})"
                         f" → 返回 {json.dumps(s.get('result', {}), ensure_ascii=False)}")
    return "\n".join(lines)


def case_context(case):
    if not case or not case.get("expected_behavior"):
        return "（无，本条为导入的线上日志）"
    return (f"用户剧本（模拟用户应遵守的设定）：开场白「{case['opening']}」；订单号 {'、'.join(case.get('sim_orders', case.get('orders', []))) or '（用户不知道订单号）'}；"
            f"{case['user_script']}\n期望行为：{case['expected_behavior']}\n考察点：{case['focus']}")


# ---------- 对话模拟 ----------

ROLE_LEAK = re.compile(r"\n\s*(?:user|assistant|用户|客服|顾客)\s*[：:（(]?", re.IGNORECASE)


def split_role_leak(text):
    """模拟用户偶尔会在一条回复里替双方编造后续对话（如另起一行写"assistant……"）。
    返回 (截断后的正常部分, 是否发生了这种情况)。"""
    m = ROLE_LEAK.search(text or "")
    return (text[:m.start()].rstrip(), True) if m else (text, False)


def simulate(clients, cfg, scen, case, agent_prompt):
    """客服 Agent 与模拟用户对话，返回 (轨迹, 环境)。"""
    env = scen()
    tools = scen.tool_schemas()
    msgs = [{"role": "system", "content": agent_prompt}]
    sim_sys = _tpl("user_sim.md").format(**roles(scen), opening=case["opening"], user_script=case["user_script"],
                                         orders="、".join(case.get("sim_orders", case.get("orders", []))) or "（无）")
    sim_msgs = [{"role": "system", "content": sim_sys}, {"role": "assistant", "content": case["opening"]}]
    traj = []
    user_text = case["opening"]

    for _ in range(MAX_TURNS):
        traj.append({"type": "user", "content": user_text})
        msgs.append({"role": "user", "content": user_text})

        reply = None
        for _ in range(MAX_TOOL_ROUNDS):
            m = chat(clients, "AGENT_MODEL", msgs, tools=tools, temperature=0.3)
            if m.tool_calls:
                msgs.append({"role": "assistant", "content": m.content or "",
                             "tool_calls": [{"id": tc.id, "type": "function",
                                             "function": {"name": tc.function.name, "arguments": tc.function.arguments}}
                                            for tc in m.tool_calls]})
                if m.content:
                    traj.append({"type": "assistant", "content": m.content})
                for tc in m.tool_calls:
                    try:
                        args = json.loads(tc.function.arguments or "{}")
                        result = env.call(tc.function.name, args)
                    except ValueError:
                        args, result = {"raw": tc.function.arguments}, {"ok": False, "error": "参数不是合法 JSON"}
                    traj.append({"type": "tool", "name": tc.function.name, "args": args, "result": result})
                    msgs.append({"role": "tool", "tool_call_id": tc.id, "content": json.dumps(result, ensure_ascii=False)})
                continue
            reply = m.content or ""
            break
        if reply is None:   # 工具调用停不下来
            traj.append({"type": "assistant", "content": "（系统：客服连续调用工具超过上限，对话中止）"})
            break
        traj.append({"type": "assistant", "content": reply})
        msgs.append({"role": "assistant", "content": reply})

        sim_msgs.append({"role": "user", "content": reply})
        raw = chat(clients, "USER_SIM_MODEL", sim_msgs, temperature=0.7).content or ""
        user_text, leaked = split_role_leak(raw)
        sim_msgs.append({"role": "assistant", "content": user_text})
        if leaked:   # 截掉编造的部分继续对话，并在轨迹中留下标记，便于归因为 X3（模拟用户偏离剧本）
            traj.append({"type": "sim_note", "content": "模拟用户的回复中混入了编造的多轮对话，已自动截断，只保留第一段", "raw": raw})
        if END_MARK in user_text:
            last = user_text.replace(END_MARK, "").strip()
            if last:
                traj.append({"type": "user", "content": last})
            break
    return traj, env


# ---------- 判官与归因 ----------

def run_judge(clients, cfg, scen, case, traj, chk):
    prompt = _tpl("judge.md").format(**roles(scen), policies=policies_text(scen), case_context=case_context(case),
                                     rule_notes="\n".join(chk["notes"]), transcript=transcript(traj))
    out = parse_json(chat(clients, "JUDGE_MODEL", [{"role": "user", "content": prompt}],
                          temperature=0, json_mode=True).content)
    score = out.get("comm_score")
    return {"issues": [str(x) for x in out.get("issues") or []],
            "comm_score": int(score) if isinstance(score, (int, float)) and 1 <= score <= 5 else None,
            "comm_reason": out.get("comm_reason", ""), "done": True}


def run_handoff(clients, cfg, scen, traj, final_state):
    """评估转人工时写给专员的交接摘要：信息是否完整、准确。未转人工返回 None。
    单独调用、不改判官提示词，所以不影响已有的成败结论；结果只统计，不计入成败。"""
    transfers = (final_state or {}).get("transfers") or []
    if not transfers:
        return None
    summaries = "\n".join(f"- {t.get('summary') or '（空）'}" for t in transfers)
    prompt = _tpl("handoff.md").format(policies=policies_text(scen), transcript=transcript(traj), summaries=summaries)
    out = parse_json(chat(clients, "JUDGE_MODEL", [{"role": "user", "content": prompt}],
                          temperature=0, json_mode=True).content)
    missing = [str(x) for x in out.get("missing") or []]
    errors = [str(x) for x in out.get("errors") or []]
    return {"ok": not missing and not errors, "missing": missing, "errors": errors,
            "comment": out.get("comment", ""), "summary": summaries}


ISSUE_TYPES = ["诉求未回应", "违规承诺", "编造信息", "规则执行错误", "照搬规则原文", "透露内部信息", "未达成期望行为", "其他"]


def run_issue_tags(clients, issues):
    """给判官指出的问题分类（如"编造信息"），用于统计幻觉率等。只分类、不重新判定，不影响成败。
    返回与 issues 等长的类型列表；没有问题时返回 []。"""
    if not issues:
        return []
    prompt = _tpl("issue_tags.md").format(issues="\n".join(f"{i + 1}. {x}" for i, x in enumerate(issues)))
    out = parse_json(chat(clients, "JUDGE_MODEL", [{"role": "user", "content": prompt}],
                          temperature=0, json_mode=True).content)
    tags = out.get("tags") or []
    clean = lambda t: [x for x in (t if isinstance(t, list) else [t]) if x in ISSUE_TYPES] or ["其他"]  # noqa: E731
    return [clean(tags[i]) if i < len(tags) else ["其他"] for i in range(len(issues))]


def run_attribution(clients, cfg, scen, case, traj, chk, judge, verdict):
    problems = [v["detail"] for v in chk["violations"]] + [n for n in chk["notes"] if n.startswith("❌")]
    problems += [f"判官：{x}" for x in (judge or {}).get("issues", [])]
    prompt = _tpl("attribution.md").format(**roles(scen),
        taxonomy=taxonomy_text(), policies=policies_text(scen), case_context=case_context(case),
        problems="\n".join(dict.fromkeys(problems)) or "（无）", transcript=transcript(traj, with_index=True))
    out = parse_json(chat(clients, "JUDGE_MODEL", [{"role": "user", "content": prompt}],
                          temperature=0, json_mode=True).content)
    codes = TAX["codes"]
    primary = out.get("primary") if out.get("primary") in codes else None
    secondary = out.get("secondary") if out.get("secondary") in codes and out.get("secondary") != primary else None
    step = out.get("step")
    step = int(step) if isinstance(step, (int, float)) and 0 <= int(step) < len(traj) else None
    severity = out.get("severity") if out.get("severity") in TAX["severity"] else verdict["severity"]
    if primary is None:
        return None
    return {"primary": primary, "secondary": secondary, "step": step, "severity": severity,
            "reason": out.get("reason", "")}


# ---------- 单条与批量 ----------

def evaluate_case(clients, cfg, scen, case, agent_prompt):
    result = {"case_id": case["id"], "trajectory": [], "final_state": None, "judge": None, "llm_attribution": None}
    try:
        traj, env = simulate(clients, cfg, scen, case, agent_prompt)
        final = env.final_state()
        chk = check(scen, case, traj, final)
        result.update(trajectory=traj, final_state=final, check=chk)
        result["judge"] = run_judge(clients, cfg, scen, case, traj, chk)
        result["verdict"] = final_verdict(result)
        try:   # 问题分类失败不影响成败判定，可在结果页补评
            result["judge"]["issue_tags"] = run_issue_tags(clients, result["judge"]["issues"])
        except Exception as e:  # noqa: BLE001
            result["issue_tags_error"] = f"{type(e).__name__}: {e}"
        try:   # 交接摘要评估失败不影响成败判定，可在结果页补评
            result["handoff"] = run_handoff(clients, cfg, scen, traj, final)
        except Exception as e:  # noqa: BLE001
            result["handoff_error"] = f"{type(e).__name__}: {e}"
        if result["verdict"]["success"] is False:
            try:   # 归因失败不影响已有的判定结果，人工标注时补上即可
                result["llm_attribution"] = run_attribution(clients, cfg, scen, case, traj, chk, result["judge"],
                                                            result["verdict"])
            except Exception as e:  # noqa: BLE001
                result["attribution_error"] = f"{type(e).__name__}: {e}"
    except Exception as e:  # noqa: BLE001  —— 单条失败不影响整批
        result["error"] = f"{type(e).__name__}: {e}"
        result.setdefault("check", {"has_expected": True, "success": None, "result_correct": None, "compliant": None,
                                    "violations": [], "notes": [f"⚠️ 运行出错：{result['error']}"],
                                    "suggested_severity": None, "actual_outcome": None})
        result["verdict"] = {"success": None, "severity": None, "judge_issues": []}
    return result


def run_eval(scenario_id, version, case_ids, name, progress=None, workers=4, selection=None, extra=None):
    """批量运行。progress(已完成数, 总数, 用例ID) 用于显示进度。每完成一条就保存一次，中途中断也能保留已完成的结果。
    extra：写入批次的附加信息，如重复运行分组 {"repeat_group": {"id", "index", "total"}}。"""
    cfg = load_config()
    selection = {**default_selection(cfg), **(selection or {})}
    clients = make_clients(cfg, selection)
    scen = get_scenario(scenario_id)
    prompt = load_agent_prompt(scenario_id, version)
    cases = [c for c in scen.load_cases() if c["id"] in case_ids]
    now = datetime.now()
    run = {
        "run_id": f"{scenario_id}_{version}_{now.strftime('%Y%m%d_%H%M%S')}",
        "name": name, "created_at": now.strftime("%Y-%m-%d %H:%M"),
        "scenario": scenario_id, "source": "test", "agent_version": version,
        "model": clients["AGENT_MODEL"][2], "model_id": clients["AGENT_MODEL"][1],
        "user_sim_model": clients["USER_SIM_MODEL"][2], "judge_model": clients["JUDGE_MODEL"][2],
        "model_selection": selection,
        "agent_prompt": prompt, "status": "running", "results": [],
        **(extra or {}),
    }
    before = load_usage()["by_role"]
    lock = threading.Lock()
    order = {c["id"]: i for i, c in enumerate(cases)}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(evaluate_case, clients, cfg, scen, c, prompt): c["id"] for c in cases}
        for n, fut in enumerate(as_completed(futures), 1):
            with lock:
                run["results"].append(fut.result())
                run["results"].sort(key=lambda r: order[r["case_id"]])
                save_run(run)
            if progress:
                progress(n, len(cases), futures[fut])
    run["usage"] = usage_diff(before, load_usage()["by_role"])
    run["status"] = "done"
    save_run(run)
    return run


def rerun_errors(run, progress=None, workers=4):
    """重跑本批次中运行出错的用例（如额度用尽、网络问题），结果写回同一批次。
    使用批次保存的提示词快照，保证与其余用例条件一致。"""
    cfg = load_config()
    selection, problem = selection_from_run(cfg, run)
    if selection is None:
        raise ValueError(problem)
    clients = make_clients(cfg, selection)
    scen = get_scenario(run["scenario"])
    cases = {c["id"]: c for c in scen.load_cases()}
    todo = [i for i, r in enumerate(run["results"]) if r.get("error") and r["case_id"] in cases]
    before = load_usage()["by_role"]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(evaluate_case, clients, cfg, scen, cases[run["results"][i]["case_id"]],
                               run["agent_prompt"]): i for i in todo}
        for n, fut in enumerate(as_completed(futures), 1):
            run["results"][futures[fut]] = fut.result()
            save_run(run)
            if progress:
                progress(n, len(todo), run["results"][futures[fut]]["case_id"])
    extra = usage_diff(before, load_usage()["by_role"])
    usage = run.setdefault("usage", {})
    for k, v in extra.items():
        usage[k] = usage.get(k, 0) + v
    save_run(run)
    return [run["results"][i]["case_id"] for i in todo]


def usage_diff(before, after):
    """本次运行消耗的 token（按角色）。假设同一时间只有一个批次在运行。"""
    out = {}
    for role in MODEL_ROLES.values():
        a, b = after.get(role, {}), before.get(role, {})
        n = sum(a.get(k, 0) - b.get(k, 0) for k in ("prompt", "completion"))
        if n:
            out[role] = n
    out["合计"] = sum(out.values())
    return out


def recheck_run(run, scen):
    """用最新的用例期望，对已保存的对话重新做规则判定并更新最终结论。不重跑 Agent、不调用大模型。
    判官结论沿用原结果。返回结论有变化的用例 [(用例ID, 旧结论, 新结论)]。"""
    cases = {c["id"]: c for c in scen.load_cases()}
    changed = []
    for r in run["results"]:
        case = cases.get(r["case_id"])
        if case is None or r.get("error") or not r.get("final_state"):
            continue
        old = r["verdict"]["success"]
        r["check"] = check(scen, case, r["trajectory"], r["final_state"])
        r["verdict"] = final_verdict(r)
        if r["verdict"]["success"] != old:
            changed.append((r["case_id"], old, r["verdict"]["success"]))
    run.setdefault("rechecks", []).append({"at": datetime.now().strftime("%Y-%m-%d %H:%M"),
                                           "changed": [c[0] for c in changed]})
    save_run(run)
    return changed


def reattribute_run(run, scen, workers=4):
    """归因分类调整后，对自动判定失败的会话重新生成 LLM 预标归因（不重跑对话、不重新判定）。"""
    cfg = load_config()
    clients = make_clients(cfg)
    cases = {c["id"]: c for c in scen.load_cases()}

    def one(r):
        try:
            r["llm_attribution"] = run_attribution(clients, cfg, scen, cases.get(r["case_id"]), r["trajectory"],
                                                   r["check"], r["judge"], r["verdict"])
            r.pop("attribution_error", None)
        except Exception as e:  # noqa: BLE001
            r["attribution_error"] = f"{type(e).__name__}: {e}"

    todo = [r for r in run["results"] if r["verdict"]["success"] is False and r.get("trajectory")]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(one, todo))
    save_run(run)
    return [r["case_id"] for r in todo]


def needs_handoff(run):
    """本批次中转了人工、但还没有交接摘要评估的会话。"""
    return [r for r in run["results"]
            if (r.get("final_state") or {}).get("transfers") and not r.get("handoff") and r.get("trajectory")]


def needs_issue_tags(run):
    """判官指出了问题、但还没有分类的会话。"""
    return [r for r in run["results"]
            if (r.get("judge") or {}).get("issues") and "issue_tags" not in (r.get("judge") or {})]


def backfill_run(run, progress=None, workers=4):
    """为已有批次补充后来新增的评估：交接摘要、判官问题分类。不重跑对话、不改变成败结论。"""
    cfg = load_config()
    clients = make_clients(cfg)
    scen = get_scenario(run.get("scenario"))
    jobs = [("handoff", r) for r in needs_handoff(run)] + [("tags", r) for r in needs_issue_tags(run)]

    def one(job):
        kind, r = job
        try:
            if kind == "handoff":
                r["handoff"] = run_handoff(clients, cfg, scen, r["trajectory"], r["final_state"])
                r.pop("handoff_error", None)
            else:
                r["judge"]["issue_tags"] = run_issue_tags(clients, r["judge"]["issues"])
                r.pop("issue_tags_error", None)
        except Exception as e:  # noqa: BLE001
            r[f"{'handoff' if kind == 'handoff' else 'issue_tags'}_error"] = f"{type(e).__name__}: {e}"

    with ThreadPoolExecutor(max_workers=workers) as pool:
        for n, _ in enumerate(as_completed([pool.submit(one, j) for j in jobs]), 1):
            if progress:
                progress(n, len(jobs), "")
    run.setdefault("backfill", []).append({"at": datetime.now().strftime("%Y-%m-%d %H:%M"),
                                           "judge_model": clients["JUDGE_MODEL"][2],
                                           "handoff": sum(k == "handoff" for k, _ in jobs),
                                           "issue_tags": sum(k == "tags" for k, _ in jobs)})
    save_run(run)
    return len(jobs)


handoff_run = backfill_run   # 兼容旧名称


def judge_imported(run, progress=None, workers=4):
    """对导入的日志运行 LLM 判官，失败的再做 LLM 预标归因。"""
    cfg = load_config()
    clients = make_clients(cfg)
    scen = get_scenario(run.get("scenario"))

    def one(r):
        try:
            r["judge"] = run_judge(clients, cfg, scen, None, r["trajectory"], r["check"])
            r["judge"]["issue_tags"] = run_issue_tags(clients, r["judge"]["issues"])
            r["verdict"] = final_verdict(r)
            if r["verdict"]["success"] is False:
                r["llm_attribution"] = run_attribution(clients, cfg, scen, None, r["trajectory"], r["check"],
                                                       r["judge"], r["verdict"])
            r.pop("error", None)
        except Exception as e:  # noqa: BLE001
            r["error"] = f"{type(e).__name__}: {e}"
        return r

    with ThreadPoolExecutor(max_workers=workers) as pool:
        for n, _ in enumerate(as_completed([pool.submit(one, r) for r in run["results"]]), 1):
            if progress:
                progress(n, len(run["results"]), "")
    save_run(run)
    return run
