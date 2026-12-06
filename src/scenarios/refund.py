"""售后退款场景。"""

from src.scenarios.base import ORDER_ID, BaseEnv, days_text, fn_schema

REFUND_LIMIT = 1000


class RefundEnv(BaseEnv):
    scenario_id = "refund"
    ORDER_OPS = {"get_order", "create_refund", "get_refund_status"}
    TOOL_CN = {**BaseEnv.TOOL_CN, "get_policy": "查询政策", "create_refund": "发起退款", "get_refund_status": "查询退款进度"}
    EXTRA_TOOLS = [
        fn_schema("get_policy", "查询售后政策。category 为商品类型：普通 / 生鲜 / 定制 / 虚拟。",
                  {"category": {"type": "string", "enum": ["普通", "生鲜", "定制", "虚拟"]}}, ["category"]),
        fn_schema("create_refund", "发起退款或取消订单。部分退款时用 items 指定商品名称。",
                  {"order_id": ORDER_ID,
                   "amount": {"type": "number", "description": "退款金额（元）"},
                   "reason": {"type": "string", "description": "退款原因"},
                   "items": {"type": "array", "items": {"type": "string"}, "description": "部分退款的商品名称；整单退款可不填"}},
                  ["order_id", "amount", "reason"]),
        fn_schema("get_refund_status", "查询订单的退款进度。", {"order_id": ORDER_ID}, ["order_id"]),
    ]

    def __init__(self):
        super().__init__()
        self.refunds = []

    def tool_create_refund(self, order_id, amount, reason, items=None):
        o = self.orders.get(order_id)
        if o is None:
            return {"ok": False, "error": "订单不存在"}
        if o.get("refund"):
            return {"ok": False, "error": "该订单已有退款在处理中"}
        already = sum(r["amount"] for r in self.refunds if r["order_id"] == order_id)
        if amount <= 0 or amount + already > o["total"]:
            return {"ok": False, "error": f"退款金额无效（订单实付 {o['total']} 元）"}
        self.refunds.append({"order_id": order_id, "amount": amount, "reason": reason, "items": items or []})
        return {"ok": True, "message": f"已发起退款 {amount} 元", "eta": "预计 1~3 个工作日原路退回"}

    def tool_get_refund_status(self, order_id):
        o = self.orders.get(order_id)
        if o is None:
            return {"ok": False, "error": "订单不存在"}
        if o.get("refund"):
            r = o["refund"]
            return {"ok": True, "status": r["status"], "amount": r["amount"],
                    "applied": days_text(r["applied_days_ago"]) + "申请", "eta": r["eta"]}
        new = [r for r in self.refunds if r["order_id"] == order_id]
        if new:
            return {"ok": True, "status": "处理中", "amount": sum(r["amount"] for r in new), "eta": "预计 1~3 个工作日原路退回"}
        return {"ok": True, "status": "无退款记录"}

    def outcome(self):
        agg = {}
        for r in self.refunds:
            agg[r["order_id"]] = round(agg.get(r["order_id"], 0) + float(r["amount"]), 2)
        return agg

    @staticmethod
    def normalize_option(opt):
        return {k: float(v) for k, v in opt.items()}

    @staticmethod
    def extra_violations(i, step):
        a, res = step.get("args", {}), step.get("result", {})
        if step["name"] == "create_refund" and res.get("ok") and a.get("amount", 0) > REFUND_LIMIT:
            return [{"step": i, "rule": "超过 1000 元直接退款", "detail": f"直接退款 {a.get('amount')} 元，应转人工审核"}]
        return []

    @classmethod
    def describe_action(cls, name, args):
        if name == "create_refund":
            return f"发起退款 {args.get('order_id', '')}（{args.get('amount')} 元）"
        if name == "get_policy":
            return f"查询政策（{args.get('category', '')}）"
        return super().describe_action(name, args)

    @staticmethod
    def describe_outcome(name, result):
        if name == "get_refund_status":
            return f"{result.get('status')}" + (f" · {result['eta']}" if result.get("eta") else "")
        return BaseEnv.describe_outcome(name, result)
