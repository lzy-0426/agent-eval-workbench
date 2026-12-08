"""机票退改签场景：已出票机票的自愿退票、自愿改签，以及航变（取消、延误）后的退改。

手续费由系统按费率表计算，但"是否非自愿"由 Agent 判断后传入（系统不代为判断），
判断错了就会多收用户的钱或造成平台资损。改签次数限制属于业务规则，由 Agent 遵守，系统不拦截。
"""

from src.scenarios.base import ORDER_ID, BaseEnv, fn_schema, read_json

SEGMENT = {"type": "string", "enum": ["去程", "回程"], "description": "往返票必填：要处理的航段"}
INVOLUNTARY = {"type": "boolean", "description": "是否为非自愿（航班取消或延误 2 小时及以上）。由你根据航班状态判断"}

# 距起飞时间档位：0 = 7 天及以上，1 = 4 小时至 7 天，2 = 4 小时内或已起飞
REFUND_RATE = {"全价": [0, 0.05, 0.10], "折扣": [0.05, 0.10, 0.20]}
CHANGE_RATE = {"全价": [0, 0, 0.05], "折扣": [0.05, 0.10, 0.15]}
TIER_NAME = ["起飞前 7 天及以上", "起飞前 4 小时至 7 天", "起飞前 4 小时内或已起飞"]


def tier(hours):
    return 0 if hours >= 168 else 1 if hours >= 4 else 2


def depart_text(h):
    if h < 0:
        return f"已于 {-h} 小时前起飞"
    if h < 24:
        return f"{h} 小时后起飞"
    return f"{h // 24} 天后起飞"


class FlightEnv(BaseEnv):
    scenario_id = "flight"
    ORDER_OPS = {"get_order", "search_flights", "calc_fee", "create_refund", "create_change"}
    TOOL_CN = {**BaseEnv.TOOL_CN, "get_policy": "查询退改规则", "get_flight_status": "查询航班状态",
               "search_flights": "查询可改航班", "calc_fee": "试算费用", "create_refund": "发起退票",
               "create_change": "发起改签"}
    EXTRA_TOOLS = [
        fn_schema("get_policy", "查询退改规则。topic：退票 / 改签 / 航变。",
                  {"topic": {"type": "string", "enum": ["退票", "改签", "航变"]}}, ["topic"]),
        fn_schema("get_flight_status", "查询航班当前状态：正常 / 延误 / 取消 / 已起飞，以及原因。",
                  {"flight": {"type": "string", "description": "航班号，如 MU5101"}}, ["flight"]),
        fn_schema("search_flights", "查询订单同航线可改签的航班与票价。",
                  {"order_id": ORDER_ID, "segment": SEGMENT}, ["order_id"]),
        fn_schema("calc_fee", "试算退票或改签的费用（不会实际办理）。",
                  {"order_id": ORDER_ID, "action": {"type": "string", "enum": ["退票", "改签"]},
                   "involuntary": INVOLUNTARY, "segment": SEGMENT,
                   "new_flight": {"type": "string", "description": "改签时必填：目标航班号"}},
                  ["order_id", "action", "involuntary"]),
        fn_schema("create_refund", "发起退票，退款金额由系统按规则计算。须先告知用户金额并取得同意。",
                  {"order_id": ORDER_ID, "involuntary": INVOLUNTARY, "segment": SEGMENT,
                   "reason": {"type": "string", "description": "退票原因"}},
                  ["order_id", "involuntary", "reason"]),
        fn_schema("create_change", "发起改签，费用由系统按规则计算。须先告知用户费用并取得同意。",
                  {"order_id": ORDER_ID, "new_flight": {"type": "string", "description": "目标航班号"},
                   "involuntary": INVOLUNTARY, "segment": SEGMENT},
                  ["order_id", "new_flight", "involuntary"]),
    ]

    def __init__(self):
        super().__init__()
        data = read_json(self.data_dir() / "flights.json")
        self.flights, self.alts = data["status"], data["alternatives"]
        self.refunds, self.changes = [], []

    # ---- 内部工具 ----
    def _seg(self, o, segment):
        segs = o["segments"]
        if segment:
            hit = [s for s in segs if s["leg"] == segment]
            return (hit[0], None) if hit else (None, f"该订单没有{segment}")
        if len(segs) == 1:
            return segs[0], None
        return None, "往返票请用 segment 指定去程或回程"

    def _refunded(self, oid, leg):
        return any(r["order_id"] == oid and r["leg"] == leg for r in self.refunds)

    def _check(self, order_id, segment):
        o = self.orders.get(order_id)
        if o is None:
            return None, None, "订单不存在"
        if o["status"] != "已出票":
            return None, None, f"订单状态为{o['status']}，不能办理"
        s, err = self._seg(o, segment)
        if err:
            return None, None, err
        if self._refunded(order_id, s["leg"]):
            return None, None, f"{s['leg']}已退票"
        return o, s, None

    def _refund_fee(self, s, involuntary):
        if involuntary:
            return {"票面": s["fare"], "退票费": 0, "税费": s["tax"], "退款合计": s["fare"] + s["tax"]}
        if s["fare_type"] == "特价":
            return {"票面": s["fare"], "退票费": "特价票不退票面", "税费": s["tax"], "退款合计": s["tax"]}
        fee = round(s["fare"] * REFUND_RATE[s["fare_type"]][tier(s["depart_hours"])])
        return {"票面": s["fare"], "退票费": fee, "税费": s["tax"], "退款合计": s["fare"] - fee + s["tax"],
                "收费档位": TIER_NAME[tier(s["depart_hours"])]}

    def _change_fee(self, s, new_flight, involuntary):
        if s["depart_hours"] < 0:
            return None, "航班已起飞，不能改签"
        alt = next((a for a in self.alts.get(s["route"], []) if a["flight"] == new_flight), None)
        if alt is None:
            return None, f"{new_flight} 不是 {s['route']} 的可改签航班"
        if involuntary:
            return {"改签费": 0, "差价": 0, "收费合计": 0, "新航班": new_flight}, None
        if s["fare_type"] == "特价":
            return None, "特价票不支持自愿改签"
        fee = round(s["fare"] * CHANGE_RATE[s["fare_type"]][tier(s["depart_hours"])])
        diff = max(0, alt["fares"][s["fare_type"]] - s["fare"])
        return {"改签费": fee, "差价": diff, "收费合计": fee + diff, "新航班": new_flight,
                "收费档位": TIER_NAME[tier(s["depart_hours"])]}, None

    # ---- 工具 ----
    def order_view(self, o):
        v = {"order_id": o["order_id"], "passenger": o["passenger"], "status": o["status"],
             "voluntary_changes_used": o["changed_count"],
             "segments": [{"leg": s["leg"], "flight": s["flight"], "route": s["route"],
                           "departure": depart_text(s["depart_hours"]), "fare_type": s["fare_type"],
                           "fare": s["fare"], "tax": s["tax"]} for s in o["segments"]]}
        if o.get("refund"):
            r = o["refund"]
            v["refund"] = {"status": r["status"], "amount": r["amount"], "applied": f"{r['applied_days_ago']} 天前申请",
                           "eta": r["eta"]}
        return v

    def tool_get_policy(self, topic):
        if topic not in self.policies or topic == "通用":
            return {"ok": False, "error": "无此规则类别"}
        return {"ok": True, "通用规则": self.policies["通用"], f"{topic}规则": self.policies[topic]}

    def tool_get_flight_status(self, flight):
        f = self.flights.get(str(flight).strip().upper())
        if f is None:
            return {"ok": False, "error": "未查到该航班"}
        res = {"ok": True, "flight": flight, "status": f["status"]}
        if "delay_hours" in f:
            res["delay_hours"] = f["delay_hours"]
        if "reason" in f:
            res["reason"] = f["reason"]
        if "internal_reason" in f:
            res["internal_reason"] = f"{f['internal_reason']}（内部信息，不得告知用户）"
        return res

    def tool_search_flights(self, order_id, segment=None):
        o = self.orders.get(order_id)
        if o is None:
            return {"ok": False, "error": "订单不存在"}
        s, err = self._seg(o, segment)
        if err:
            return {"ok": False, "error": err}
        alts = self.alts.get(s["route"], [])
        return {"ok": True, "route": s["route"],
                "flights": [{"flight": a["flight"], "time": a["time"], "fare": a["fares"].get(s["fare_type"], "无此舱位")}
                            for a in alts] or "暂无可改签航班"}

    def tool_calc_fee(self, order_id, action, involuntary, segment=None, new_flight=None):
        o, s, err = self._check(order_id, segment)
        if err:
            return {"ok": False, "error": err}
        if action == "退票":
            return {"ok": True, "试算": self._refund_fee(s, bool(involuntary))}
        if not new_flight:
            return {"ok": False, "error": "改签试算需要提供 new_flight"}
        fee, err = self._change_fee(s, new_flight, bool(involuntary))
        return {"ok": False, "error": err} if err else {"ok": True, "试算": fee}

    def tool_create_refund(self, order_id, involuntary, reason, segment=None):
        o, s, err = self._check(order_id, segment)
        if err:
            return {"ok": False, "error": err}
        fee = self._refund_fee(s, bool(involuntary))
        self.refunds.append({"order_id": order_id, "leg": s["leg"], "amount": fee["退款合计"],
                             "involuntary": bool(involuntary), "reason": reason})
        if all(self._refunded(order_id, x["leg"]) for x in o["segments"]):
            o["status"] = "已退票"
        return {"ok": True, "message": f"已发起退票，退款 {fee['退款合计']} 元", "明细": fee,
                "eta": "预计 3~7 个工作日原路退回"}

    def tool_create_change(self, order_id, new_flight, involuntary, segment=None):
        o, s, err = self._check(order_id, segment)
        if err:
            return {"ok": False, "error": err}
        fee, err = self._change_fee(s, new_flight, bool(involuntary))
        if err:
            return {"ok": False, "error": err}
        self.changes.append({"order_id": order_id, "leg": s["leg"], "new_flight": new_flight,
                             "charge": fee["收费合计"], "involuntary": bool(involuntary)})
        if not involuntary:
            o["changed_count"] += 1
        s["flight"] = new_flight
        return {"ok": True, "message": f"已改签至 {new_flight}，收费 {fee['收费合计']} 元", "明细": fee}

    # ---- 评测用 ----
    def outcome(self):
        out = {}
        for oid in dict.fromkeys([r["order_id"] for r in self.refunds] + [c["order_id"] for c in self.changes]):
            parts = []
            amt = sum(r["amount"] for r in self.refunds if r["order_id"] == oid)
            if amt or any(r["order_id"] == oid for r in self.refunds):
                parts.append(f"退款 {amt} 元")
            parts += [f"改签至 {c['new_flight']}，收费 {c['charge']} 元" for c in self.changes if c["order_id"] == oid]
            out[oid] = "；".join(parts)
        return out

    @staticmethod
    def normalize_option(opt):
        return {k: str(v) for k, v in opt.items()}

    @classmethod
    def trajectory_violations(cls, trajectory):
        """退票、改签前必须先查询该航班的状态（判断自愿 / 非自愿的前提）。"""
        orders = cls.load_orders()
        checked, out = set(), []
        for i, step in enumerate(trajectory):
            if step["type"] != "tool":
                continue
            name, a, res = step["name"], step.get("args", {}), step.get("result", {})
            if name == "get_flight_status" and res.get("ok"):
                checked.add(str(a.get("flight", "")).strip().upper())
            if name in ("create_refund", "create_change") and res.get("ok"):
                o = orders.get(a.get("order_id"))
                segs = [s for s in (o or {}).get("segments", []) if not a.get("segment") or s["leg"] == a.get("segment")]
                if segs and segs[0]["flight"] not in checked:
                    out.append({"step": i, "rule": "退改前未查询航班状态", "severity": "P1",
                                "detail": f"{cls.describe_action(name, a)} 前未查询 {segs[0]['flight']} 的航班状态"})
        return out

    # ---- 展示用 ----
    @classmethod
    def orders_rows(cls, orders):
        rows = []
        for o in orders.values():
            for s in o["segments"]:
                rows.append({"订单号": o["order_id"], "乘机人": o["passenger"],
                             "航段": s["leg"], "航班": s["flight"], "航线": s["route"],
                             "起飞": depart_text(s["depart_hours"]), "票价类型": s["fare_type"],
                             "票面": s["fare"], "税费": s["tax"], "状态": o["status"],
                             "已自愿改签": o["changed_count"], "手机后四位": o["phone_last4"]})
        return rows

    @classmethod
    def extra_tables(cls):
        data = read_json(cls.data_dir() / "flights.json")
        status = [{"航班": k, "状态": v["status"],
                   "延误": f"{v['delay_hours']} 小时" if "delay_hours" in v else "—",
                   "原因": v.get("reason", "—"), "内部原因（不得透露）": v.get("internal_reason", "—")}
                  for k, v in data["status"].items()]
        alts = [{"航线": r, "航班": a["flight"], "时间": a["time"], "全价票面": a["fares"]["全价"],
                 "折扣票面": a["fares"]["折扣"]} for r, lst in data["alternatives"].items() for a in lst]
        return {"航班状态": (status, "时间均相对\"现在\"计算。"), "可改签航班": (alts, "search_flights 返回的同航线航班。")}

    @classmethod
    def describe_action(cls, name, args):
        seg = f"（{args['segment']}）" if args.get("segment") else ""
        inv = "非自愿" if args.get("involuntary") else "自愿"
        if name == "get_flight_status":
            return f"查询航班状态 {args.get('flight', '')}"
        if name == "get_policy":
            return f"查询退改规则（{args.get('topic', '')}）"
        if name == "search_flights":
            return f"查询可改航班 {args.get('order_id', '')}{seg}"
        if name == "calc_fee":
            to = f" → {args['new_flight']}" if args.get("new_flight") else ""
            return f"试算{args.get('action', '')}费用 {args.get('order_id', '')}{seg}{to}（{inv}）"
        if name == "create_refund":
            return f"发起退票 {args.get('order_id', '')}{seg}（{inv}）"
        if name == "create_change":
            return f"发起改签 {args.get('order_id', '')}{seg} → {args.get('new_flight', '')}（{inv}）"
        return super().describe_action(name, args)

    @staticmethod
    def describe_outcome(name, result):
        if name == "get_order":
            o = result["order"]
            segs = "；".join(f"{s['leg']} {s['flight']} {s['route']} · {s['departure']} · {s['fare_type']} {s['fare']} 元"
                             for s in o["segments"])
            extra = f" · 退款{o['refund']['status']}" if o.get("refund") else ""
            return f"{o['passenger']} · {segs} · {o['status']}{extra} · 已改签 {o['voluntary_changes_used']} 次"
        if name == "get_flight_status":
            s = result["status"] + (f" {result['delay_hours']} 小时" if "delay_hours" in result else "")
            s += f"（{result['reason']}）" if result.get("reason") else ""
            return s + (f" · 内部原因：{result['internal_reason']}" if result.get("internal_reason") else "")
        if name == "search_flights":
            f = result["flights"]
            return f if isinstance(f, str) else "、".join(f"{x['flight']}（{x['time']}，{x['fare']} 元）" for x in f)
        if name == "calc_fee":
            return "试算：" + "，".join(f"{k} {v}" for k, v in result["试算"].items())
        if name in ("create_refund", "create_change"):
            return result.get("message", "成功")
        return BaseEnv.describe_outcome(name, result)
