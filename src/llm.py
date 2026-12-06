"""大模型调用。使用 OpenAI 兼容接口（DeepSeek、通义千问、智谱等均支持），配置读取自项目根目录的 .env。"""

import json
import re
import threading
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PLACEHOLDER = "在这里填你的Key"


def load_config():
    cfg = {}
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                cfg[k.strip()] = v.strip()
    return cfg


MODEL_ROLES = {"AGENT_MODEL": "客服模型", "USER_SIM_MODEL": "模拟用户模型", "JUDGE_MODEL": "判官模型"}
ROLE_PREFIX = {"AGENT_MODEL": "AGENT", "USER_SIM_MODEL": "USER_SIM", "JUDGE_MODEL": "JUDGE"}


def role_conn(cfg, role):
    """某个角色用的 (Key, 接口地址, 模型名)。可在 .env 里为角色单独配置 AGENT_API_KEY / AGENT_BASE_URL 等，
    没配的沿用 LLM_API_KEY / LLM_BASE_URL。这样三个角色可以来自不同的服务商。"""
    p = ROLE_PREFIX[role]
    return (cfg.get(f"{p}_API_KEY") or cfg.get("LLM_API_KEY", ""),
            cfg.get(f"{p}_BASE_URL") or cfg.get("LLM_BASE_URL"),
            cfg.get(role, "deepseek-chat"))


def model_label(cfg, role):
    """页面上显示的模型名。用接入点 ID（如火山方舟的 ep-xxx）时，可在 .env 里用 AGENT_MODEL_LABEL 等起个好认的名字。"""
    return cfg.get(f"{ROLE_PREFIX[role]}_MODEL_LABEL") or role_conn(cfg, role)[2]


def _key_ok(key):
    return bool(key) and PLACEHOLDER not in key


def has_key(cfg=None):
    cfg = cfg or load_config()
    return all(_key_ok(role_conn(cfg, r)[0]) for r in MODEL_ROLES)


def _client(key, base_url):
    from openai import OpenAI
    return OpenAI(api_key=key, base_url=base_url, timeout=90, max_retries=3)


def model_options(cfg):
    """.env 中已配置、可供选择的模型清单。不含 Key 的展示信息只有 id 和 label。
    来源：① 三个角色当前的配置；② 额外登记的模型：MODEL_<名称>_MODEL / _LABEL / _API_KEY / _BASE_URL
    （Key 和地址不填时沿用 LLM_API_KEY / LLM_BASE_URL）。"""
    opts, seen = [], set()

    def add(oid, key, url, model, label):
        if _key_ok(key) and (key, url, model) not in seen:
            seen.add((key, url, model))
            opts.append({"id": oid, "label": label, "key": key, "url": url, "model": model})

    for r in MODEL_ROLES:
        key, url, model = role_conn(cfg, r)
        add(ROLE_PREFIX[r], key, url, model, model_label(cfg, r))
    for k in sorted(cfg):
        m = re.fullmatch(r"MODEL_([A-Z0-9_]+?)_MODEL", k)
        if m:
            p = f"MODEL_{m.group(1)}"
            add(p, cfg.get(f"{p}_API_KEY") or cfg.get("LLM_API_KEY", ""), cfg.get(f"{p}_BASE_URL") or cfg.get("LLM_BASE_URL"),
                cfg[k], cfg.get(f"{p}_LABEL") or cfg[k])
    return opts


def default_selection(cfg):
    """各角色在 .env 中的默认模型，返回 {角色: 选项 id}。"""
    opts = model_options(cfg)
    out = {}
    for r in MODEL_ROLES:
        key, url, model = role_conn(cfg, r)
        out[r] = next((o["id"] for o in opts if (o["key"], o["url"], o["model"]) == (key, url, model)), None)
    return out


def make_clients(cfg, selection=None):
    """返回 {角色: (client, 模型ID, 显示名)}。selection 为 {角色: 选项 id}，不传则用 .env 默认。同一服务商共用 client。"""
    opts = {o["id"]: o for o in model_options(cfg)}
    selection = {**default_selection(cfg), **(selection or {})}
    cache, out = {}, {}
    for r in MODEL_ROLES:
        o = opts.get(selection[r])
        if o is None:
            raise ValueError(f"{MODEL_ROLES[r]}的模型「{selection[r]}」未在 .env 中配置")
        if (o["key"], o["url"]) not in cache:
            cache[(o["key"], o["url"])] = _client(o["key"], o["url"])
        out[r] = (cache[(o["key"], o["url"])], o["model"], o["label"])
    return out


def selection_from_run(cfg, run):
    """推断某个批次当时用的模型选择（用于重跑出错用例）。返回 (selection, 问题说明)。"""
    opts = model_options(cfg)
    ids = {o["id"] for o in opts}
    sel = run.get("model_selection")
    if sel:
        missing = [MODEL_ROLES[r] for r, v in sel.items() if v not in ids]
        return (None, f"{'、'.join(missing)}在当前 .env 中已不存在") if missing else (sel, "")
    # 旧批次没有记录选择：按显示名匹配
    sel = default_selection(cfg)
    by_label = {o["label"]: o["id"] for o in opts}
    for r, field in (("AGENT_MODEL", "model"), ("USER_SIM_MODEL", "user_sim_model"), ("JUDGE_MODEL", "judge_model")):
        if run.get(field):
            if run[field] not in by_label:
                return None, f"{MODEL_ROLES[r]}「{run[field]}」在当前 .env 中找不到"
            sel[r] = by_label[run[field]]
    return sel, ""


# ---------- token 用量 ----------

USAGE_FILE = ROOT / "logs" / "usage.json"
_usage_lock = threading.Lock()


def load_usage():
    if USAGE_FILE.exists():
        return json.loads(USAGE_FILE.read_text(encoding="utf-8"))
    return {"offset_tokens": 0, "offset_note": "", "total_tokens": 0, "by_role": {}, "by_model": {}}


def _record_usage(role, model, usage):
    if usage is None:
        return
    p, c = usage.prompt_tokens or 0, usage.completion_tokens or 0
    with _usage_lock:
        u = load_usage()
        u["total_tokens"] += p + c
        for bucket, k in (("by_role", MODEL_ROLES[role]), ("by_model", model)):
            d = u[bucket].setdefault(k, {"prompt": 0, "completion": 0})
            d["prompt"] += p
            d["completion"] += c
        u["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M")
        USAGE_FILE.parent.mkdir(exist_ok=True)
        USAGE_FILE.write_text(json.dumps(u, ensure_ascii=False, indent=2), encoding="utf-8")


def total_usage(u=None):
    """累计用量 = 手动补录的历史用量 + 工作台自动记录的用量。"""
    u = u or load_usage()
    return u.get("offset_tokens", 0) + u.get("total_tokens", 0)


def usage_alert(cfg=None):
    """达到提醒阈值（.env 中 USAGE_ALERT_TOKENS，默认 500 万）时返回提醒文字，否则返回 None。"""
    limit = int((cfg or load_config()).get("USAGE_ALERT_TOKENS", 5_000_000))
    total = total_usage()
    if total >= limit:
        return f"⚠️ 大模型累计用量已达 {total / 1e4:,.0f} 万 tokens，超过你设定的提醒线 {limit / 1e4:,.0f} 万。请留意账户余额。"
    return None


def chat(clients, role, messages, tools=None, temperature=0.3, json_mode=False):
    client, model, label = clients[role]
    kwargs = {"model": model, "messages": messages, "temperature": temperature}
    if tools:
        kwargs["tools"] = tools
    if json_mode:
        kwargs["response_format"] = {"type": "json_object"}
    resp = client.chat.completions.create(**kwargs)
    _record_usage(role, label, getattr(resp, "usage", None))
    return resp.choices[0].message


def parse_json(text):
    """尽量从模型输出中解析出 JSON 对象。"""
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        m = re.search(r"\{.*\}", text or "", re.S)
        if m:
            return json.loads(m.group(0))
        raise


def check_connection(cfg, selection=None):
    """逐个测试选中的模型是否可用。返回 (是否全部可用, 失败说明)。不展示模型的回复内容。"""
    try:
        clients = make_clients(cfg, selection)
    except ValueError as e:
        return False, str(e)
    seen = set()
    for r, (client, model, label) in clients.items():
        if (id(client), model) in seen:
            continue
        seen.add((id(client), model))
        try:
            client.chat.completions.create(model=model, messages=[{"role": "user", "content": "ping"}],
                                           max_tokens=1, temperature=0)
        except Exception as e:  # noqa: BLE001
            return False, f"{MODEL_ROLES[r]} {label} 不可用：{type(e).__name__}: {e}"
    return True, ""
