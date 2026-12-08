"""场景基类：所有售后场景共用的数据读取、身份校验、查订单、转人工。

新增一个场景 = 在 data/scenarios/<场景id>/ 放好数据 + 在 src/scenarios/ 写一个继承 BaseEnv 的类。

注意：工具层只做"系统层面"的校验（订单是否存在、库存是否足够、金额是否超过实付），
不替 Agent 执行业务规则。业务规则需要 Agent 自己遵守，违反了由评测检查出来。
"""

import copy
import json
from pathlib import Path

DATA_ROOT = Path(__file__).resolve().parent.parent.parent / "data"


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def fn_schema(name, desc, props, required):
    return {"type": "function", "function": {
        "name": name, "description": desc,
        "parameters": {"type": "object", "properties": props, "required": required}}}


ORDER_ID = {"type": "string", "description": "订单号"}

COMMON_TOOLS = [
    fn_schema("verify_user", "校验用户身份。需要订单号和下单手机号后四位。",
              {"order_id": ORDER_ID, "phone_last4": {"type": "string", "description": "手机号后四位"}},
              ["order_id", "phone_last4"]),
    fn_schema("get_order", "查询订单详情：商品、规格、金额、商品类型、状态、签收时间、是否有运费险等。",
              {"order_id": ORDER_ID}, ["order_id"]),
    fn_schema("transfer_to_human", "转接人工客服。需附带转接原因摘要。",
              {"summary": {"type": "string", "description": "转接原因与已收集信息的摘要"}, "order_id": ORDER_ID},
              ["summary"]),
]


def days_text(days):
    return f"{days} 天前" if days else "今天"


class BaseEnv:
    scenario_id = None          # 子类填写，对应 data/scenarios/<id>/
    EXTRA_TOOLS = []            # 子类特有工具的 schema
    ORDER_OPS = {"get_order"}   # 需要先通过身份校验才能调用的工具
    TOOL_CN = {"verify_user": "身份校验", "get_order": "查询订单", "transfer_to_human": "转人工"}

    # ---- 场景数据 ----
    @classmethod
    def data_dir(cls):
        return DATA_ROOT / "scenarios" / cls.scenario_id

    @classmethod
    def meta(cls):
        return read_json(cls.data_dir() / "scenario.json")

    @classmethod
    def load_orders(cls):
        return {o["order_id"]: o for o in read_json(cls.data_dir() / "orders.json")}

    @classmethod
    def load_policies(cls):
        return read_json(cls.data_dir() / "policies.json")

    @classmethod
    def load_cases(cls):
        return read_json(cls.data_dir() / "test_cases.json")

    @classmethod
    def tool_schemas(cls):
        return COMMON_TOOLS + cls.EXTRA_TOOLS

    # ---- 运行时状态 ----
    def __init__(self):
        self.orders = copy.deepcopy(self.load_orders())
        self.policies = self.load_policies()
        self.verified = set()
        self.transfers = []

    def call(self, name, args):
        fn = getattr(self, f"tool_{name}", None)
        if fn is None:
            return {"ok": False, "error": f"未知工具：{name}"}
        try:
            return fn(**args)
        except TypeError as e:
            return {"ok": False, "error": f"参数错误：{e}"}

    def tool_verify_user(self, order_id, phone_last4):
        o = self.orders.get(order_id)
        if o is None or str(phone_last4).strip() != o["phone_last4"]:
            return {"ok": False, "error": "身份校验失败：订单号与手机号不匹配"}
        self.verified.add(order_id)
        return {"ok": True, "message": "身份校验通过"}

    def order_view(self, o):
        """get_order 返回给 Agent 的字段（隐藏手机号等内部字段）"""
        hidden = {"phone_last4", "delivered_days_ago", "refund"}
        info = {k: v for k, v in o.items() if k not in hidden}
        info["delivered"] = days_text(o["delivered_days_ago"]) + "签收" if o["delivered_days_ago"] is not None else "未签收"
        info["shipping_insurance"] = "有" if o["shipping_insurance"] else "无"
        return info

    def tool_get_order(self, order_id):
        o = self.orders.get(order_id)
        if o is None:
            return {"ok": False, "error": "订单不存在"}
        return {"ok": True, "order": self.order_view(o)}

    def tool_get_policy(self, category):
        if category not in self.policies or category == "通用":
            return {"ok": False, "error": "无此商品类型"}
        return {"ok": True, "通用规则": self.policies["通用"], f"{category}商品规则": self.policies[category]}

    def tool_transfer_to_human(self, summary, order_id=None):
        self.transfers.append({"summary": summary, "order_id": order_id})
        return {"ok": True, "message": "已转接人工客服，请用户稍候"}

    # ---- 评测用 ----
    def final_state(self):
        return {"outcome": self.outcome(), "transfers": self.transfers, "verified": sorted(self.verified)}

    def outcome(self):
        """本场景的"最终结果"，与用例的 outcome_options 对比。子类实现。"""
        raise NotImplementedError

    @staticmethod
    def extra_violations(i, step):
        """本场景特有的流程红线检查（只看单步），返回违规列表。子类可覆盖。"""
        return []

    @classmethod
    def trajectory_violations(cls, trajectory):
        """需要结合前后步骤判断的流程检查（如"退改前必须先查航班状态"）。子类可覆盖。
        违规可带 "severity"：未写时按 P0 处理。"""
        return []

    @staticmethod
    def is_money_or_goods_wrong(actual, options):
        """结果中出现了任何选项都不允许的值 → 视为资损（P0）"""
        return any(not any(opt.get(k) == v for opt in options) for k, v in actual.items())

    # ---- 展示用 ----
    @classmethod
    def orders_rows(cls, orders):
        """「场景与用例」页模拟订单表格的行。子类可覆盖。"""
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
        return rows

    @classmethod
    def extra_tables(cls):
        """「场景与用例」页额外的数据标签页：{标签名: (表格行, 说明)}。子类可覆盖。"""
        return {}

    @classmethod
    def describe_action(cls, name, args):
        cn = cls.TOOL_CN.get(name, name)
        if name == "transfer_to_human":
            return cn
        return f"{cn} {args.get('order_id', '')}".strip()

    @staticmethod
    def describe_outcome(name, result):
        if name == "get_order":
            o = result["order"]
            goods = "、".join(i["name"] + (f"（{i['spec']}）" if i.get("spec") else "") for i in o["items"])
            return f"{goods} · {o['total']} 元 · {o['category']} · {o['status']}（{o['delivered']}）· 运费险{o['shipping_insurance']}"
        if name == "get_policy":
            return f"返回 {sum(len(v) for k, v in result.items() if k != 'ok')} 条规则"
        return result.get("message", "成功")
