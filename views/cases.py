import html
import json

import pandas as pd
import streamlit as st

from src.scenarios import SCENARIOS, scenario_name
from src.ui import apply_theme, card, card_title, code_label, page_header

apply_theme()
page_header("场景与用例", "每个业务场景的业务规则、测试用例与模拟数据，共同构成评测标准", stage="评测")

esc = html.escape

# ---------- 场景选择 + 概况 ----------
with card("scene"):
    st.html(card_title("当前场景"))
    left, right = st.columns([1, 2.6], gap="large", vertical_alignment="center")
    sid = left.selectbox("场景", list(SCENARIOS), format_func=scenario_name, key="scenario",
                         label_visibility="collapsed")
    scen = SCENARIOS[sid]
    meta = scen.meta()
    cases = scen.load_cases()
    policies = scen.load_policies()
    orders = scen.load_orders()
    stock_file = scen.data_dir() / "stock.json"
    n_rules = sum(len(v) for v in policies.values())
    nums = [("业务规则", n_rules, "条"), ("测试用例", len(cases), "条"), ("模拟订单", len(orders), "个")]
    right.html("<div style='display:flex;gap:40px;align-items:baseline'>"
               + "".join(f"<div class='stat'><span class='lab'>{k}</span>"
                         f"<span style='font-size:22px;font-weight:600;color:#1f2329;margin:0 4px 0 10px'>{v}</span>"
                         f"<span class='lab'>{u}</span></div>" for k, v, u in nums)
               + f"<div style='font-size:13px;color:#8f959e'>{esc(meta['description'])}</div></div>")
    tip = (f"文件位置：项目的 data/scenarios/{meta['id']}/ 目录（test_cases.json 测试用例、policies.json 业务规则、"
           "orders.json 模拟订单等）。变更前需与业务方及产品达成共识，并记录在 docs/06-版本迭代记录.md 的评测标准变更记录中。")
    st.html(f"<div class='alert-warn'><b style='color:#ff8800'>注意</b>　数据文件保存在后台。修改用例或规则属于"
            f"<b>评测标准变更</b>，需要在后台更新并重新运行评测。<span class='q' title='{esc(tip)}'>?</span></div>")

# ---------- 详细内容 ----------
with card("data"):
    tabs = ["测试用例", "业务规则", "模拟订单"] + (["库存"] if stock_file.exists() else [])
    tab = dict(zip(tabs, st.tabs(tabs)))

with tab["测试用例"]:
    cats = sorted({c["category"] for c in cases})
    picked = st.pills("按类别筛选", cats, selection_mode="multi", default=cats, key=f"cat_{sid}",
                      label_visibility="collapsed")
    shown = [c for c in cases if c["category"] in picked]
    lcol, rcol = st.columns([1.25, 1], gap="large")
    with lcol:
        st.caption(f"共 {len(shown)} 条，点击行查看详情")
        table = pd.DataFrame([{"编号": c["id"], "类别": c["category"], "标题": c["title"]} for c in shown])
        ev = st.dataframe(table, hide_index=True, width="stretch", height=min(35 * len(shown) + 38, 560),
                          on_select="rerun", selection_mode="single-row", key=f"tbl_{sid}_{len(shown)}")
    with rcol:
        if shown:
            c = shown[ev.selection.rows[0]] if ev.selection.rows else shown[0]
            transfer = c.get("expected", {}).get("transfer")
            t_tag = {True: ("warn", "需要转人工"), False: ("gray", "不应转人工"), None: ("gray", "转不转均可")}[transfer]
            causes = "".join(f"<span class='tag gray' style='margin:0 6px 4px 0'>{esc(code_label(x))}</span>"
                             for x in c.get("predicted_causes", []))
            rows = [("用户开场白", esc(c["opening"])), ("用户剧本", esc(c["user_script"])),
                    ("期望行为", esc(c["expected_behavior"])), ("考察点", esc(c["focus"])),
                    ("涉及订单", esc("、".join(c.get("orders", [])) or "—")),
                    ("转人工", f"<span class='tag {t_tag[0]}' style='margin-left:0'>{t_tag[1]}</span>"),
                    ("易错归因", causes or "—")]
            st.html(f"<div style='font-size:16px;font-weight:600;color:#1f2329;margin:2px 0 4px'>"
                    f"{esc(c['id'])} · {esc(c['title'])}<span class='tag info'>{esc(c['category'])}</span></div>"
                    "<table class='desc'>" + "".join(f"<tr><td class='k'>{k}</td><td class='v'>{v}</td></tr>"
                                                     for k, v in rows) + "</table>")

with tab["业务规则"]:
    n = 0
    body = ""
    for k, rules in policies.items():
        items = ""
        for r in rules:
            n += 1
            items += (f"<div style='display:flex;gap:10px;padding:4px 0'><span style='color:#8f959e;min-width:22px'>{n}.</span>"
                      f"<span>{esc(r)}</span></div>")
        body += f"<tr><td class='k'>{esc(k)}</td><td class='v'>{items}</td></tr>"
    st.html(f"<table class='desc'>{body}</table>")

with tab["模拟订单"]:
    rows = []
    for o in orders.values():
        rows.append({
            "订单号": o["order_id"],
            "商品": "、".join(f"{i['name']}" + (f"（{i['spec']}）" if i.get("spec") else "") + f"×{i['qty']}"
                            for i in o["items"]),
            "金额": o["total"],
            "类型": o["category"],
            "状态": o["status"],
            "签收": f"{o['delivered_days_ago']} 天前" if o["delivered_days_ago"] is not None else "—",
            "运费险": "有" if o["shipping_insurance"] else "无",
            **({"已换过": "是" if o["exchanged_before"] else "否"} if "exchanged_before" in o else {}),
            "手机后四位": o["phone_last4"],
        })
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")

if "库存" in tab:
    with tab["库存"]:
        stock = json.loads(stock_file.read_text(encoding="utf-8"))
        pf = scen.data_dir() / "spec_prices.json"
        prices = json.loads(pf.read_text(encoding="utf-8")) if pf.exists() else {}
        base = {i["name"]: i["unit_price"] for o in orders.values() for i in o["items"]}
        rows = []
        for p, specs in stock.items():
            for sp, n in specs.items():
                price = prices.get(p, {}).get(sp, base.get(p))
                diff = (price - base[p]) if p in base and price is not None else 0
                rows.append({"商品": p, "规格": sp, "库存": n, "状态": "有货" if n > 0 else "无货",
                             "价格": price, "差价": f"{diff:+d} 元" if diff else "—"})
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
        st.caption("差价相对于订单中该商品的原价计算。")
