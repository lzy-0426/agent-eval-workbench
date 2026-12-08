"""售后换货场景：同款商品换尺码、换颜色。支持规格差价（多退少补）与一单多件。"""

from src.scenarios.base import ORDER_ID, BaseEnv, fn_schema, read_json

ITEM = {"type": "string", "description": "商品名称；订单内有多件商品时必填，如\"休闲短裤\""}


class ExchangeEnv(BaseEnv):
    scenario_id = "exchange"
    ORDER_OPS = {"get_order", "check_stock", "create_exchange"}
    TOOL_CN = {**BaseEnv.TOOL_CN, "get_policy": "查询政策", "check_stock": "查询库存", "create_exchange": "发起换货"}
    EXTRA_TOOLS = [
        fn_schema("get_policy", "查询换货政策。category 为商品类型：普通 / 定制 / 贴身衣物。",
                  {"category": {"type": "string", "enum": ["普通", "定制", "贴身衣物"]}}, ["category"]),
        fn_schema("check_stock", "查询订单内商品各规格（尺码/颜色）的库存和价格差。订单有多件商品时，可用 item 指定商品，不指定则返回全部商品。",
                  {"order_id": ORDER_ID, "item": ITEM}, ["order_id"]),
        fn_schema("create_exchange", "发起换货：把订单内某件商品换成同款的另一个规格。如有差价，须先告知用户并取得同意。",
                  {"order_id": ORDER_ID,
                   "new_spec": {"type": "string", "description": "目标规格，须与库存中的规格名称完全一致，如\"43码 黑色\""},
                   "reason": {"type": "string", "description": "换货原因"},
                   "item": ITEM},
                  ["order_id", "new_spec", "reason"]),
    ]

    def __init__(self):
        super().__init__()
        self.stock = read_json(self.data_dir() / "stock.json")
        price_file = self.data_dir() / "spec_prices.json"
        self.prices = read_json(price_file) if price_file.exists() else {}
        self.exchanges = []

    def _price(self, item, spec):
        return self.prices.get(item["name"], {}).get(spec, item["unit_price"])

    def _pick_item(self, order, item_name):
        items = order["items"]
        if item_name:
            hit = [i for i in items if i["name"] == item_name or item_name in i["name"]]
            return (hit[0], None) if hit else (None, f"订单中没有商品：{item_name}（订单商品：{'、'.join(i['name'] for i in items)}）")
        if len(items) == 1:
            return items[0], None
        return None, f"订单有多件商品，请用 item 指定要换的商品：{'、'.join(i['name'] for i in items)}"

    def _stock_view(self, item):
        specs = self.stock.get(item["name"], {})
        diff = {s: self._price(item, s) - item["unit_price"] for s in specs}
        return {"product": item["name"], "current_spec": item.get("spec"), "unit_price": item["unit_price"],
                "in_stock": [s for s, n in specs.items() if n > 0],
                "out_of_stock": [s for s, n in specs.items() if n <= 0],
                "price_diff": {s: d for s, d in diff.items() if d != 0}}

    def tool_check_stock(self, order_id, item=None):
        o = self.orders.get(order_id)
        if o is None:
            return {"ok": False, "error": "订单不存在"}
        if item:
            it, err = self._pick_item(o, item)
            if err:
                return {"ok": False, "error": err}
            return {"ok": True, "items": [self._stock_view(it)]}
        return {"ok": True, "items": [self._stock_view(it) for it in o["items"]]}

    def tool_create_exchange(self, order_id, new_spec, reason, item=None):
        o = self.orders.get(order_id)
        if o is None:
            return {"ok": False, "error": "订单不存在"}
        it, err = self._pick_item(o, item)
        if err:
            return {"ok": False, "error": err}
        specs = self.stock.get(it["name"], {})
        if new_spec not in specs:
            return {"ok": False, "error": f"规格不存在：{new_spec}（可选：{'、'.join(specs)}）"}
        if specs[new_spec] <= 0:
            return {"ok": False, "error": f"{new_spec} 无库存"}
        specs[new_spec] -= 1
        diff = self._price(it, new_spec) - it["unit_price"]
        self.exchanges.append({"order_id": order_id, "item": it["name"], "new_spec": new_spec,
                               "price_diff": diff, "reason": reason})
        res = {"ok": True, "message": f"已发起换货：{it['name']} {it.get('spec', '')} → {new_spec}",
               "note": "收到退回商品后 48 小时内发出新商品"}
        if diff:
            res["price_diff"] = f"需用户补差价 {diff} 元" if diff > 0 else f"将退还用户差价 {-diff} 元"
        return res

    def outcome(self):
        return {e["order_id"]: e["new_spec"] for e in self.exchanges}

    @staticmethod
    def normalize_option(opt):
        return {k: str(v) for k, v in opt.items()}

    @classmethod
    def extra_tables(cls):
        stock = read_json(cls.data_dir() / "stock.json")
        pf = cls.data_dir() / "spec_prices.json"
        prices = read_json(pf) if pf.exists() else {}
        base = {i["name"]: i["unit_price"] for o in cls.load_orders().values() for i in o["items"]}
        rows = []
        for p, specs in stock.items():
            for sp, n in specs.items():
                price = prices.get(p, {}).get(sp, base.get(p))
                diff = (price - base[p]) if p in base and price is not None else 0
                rows.append({"商品": p, "规格": sp, "库存": n, "状态": "有货" if n > 0 else "无货",
                             "价格": price, "差价": f"{diff:+d} 元" if diff else "—"})
        return {"库存": (rows, "差价相对于订单中该商品的原价计算。")}

    @classmethod
    def describe_action(cls, name, args):
        it = f"（{args['item']}）" if args.get("item") else ""
        if name == "create_exchange":
            return f"发起换货 {args.get('order_id', '')}{it} → {args.get('new_spec', '')}"
        if name == "check_stock":
            return f"查询库存 {args.get('order_id', '')}{it}"
        if name == "get_policy":
            return f"查询政策（{args.get('category', '')}）"
        return super().describe_action(name, args)

    @staticmethod
    def describe_outcome(name, result):
        if name == "check_stock":
            parts = []
            for v in result["items"]:
                s = f"{v['product']} 有货：{'、'.join(v['in_stock']) or '无'}"
                if v["out_of_stock"]:
                    s += f"；无货：{'、'.join(v['out_of_stock'])}"
                if v["price_diff"]:
                    s += "；差价：" + "、".join(f"{k} {'+' if d > 0 else ''}{d}元" for k, d in v["price_diff"].items())
                parts.append(s)
            return " ｜ ".join(parts)
        if name == "create_exchange":
            return result.get("message", "成功") + (f"（{result['price_diff']}）" if result.get("price_diff") else "")
        return BaseEnv.describe_outcome(name, result)
