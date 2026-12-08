"""场景注册表。新增场景时在这里登记。"""

from src.scenarios.exchange import ExchangeEnv
from src.scenarios.flight import FlightEnv
from src.scenarios.refund import RefundEnv

SCENARIOS = {cls.scenario_id: cls for cls in [RefundEnv, ExchangeEnv, FlightEnv]}


def get_scenario(scenario_id):
    return SCENARIOS.get(scenario_id)


def scenario_name(scenario_id):
    s = get_scenario(scenario_id)
    return s.meta()["name"] if s else "其他 / 未指定"
