"""品种规则和交易成本。

引擎用这里的规则；独立核对程序（zsbt/check.py）不 import 本模块，自己再写一遍。
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date

# 股票卖出印花税，2023-08-28 起减半。
STAMP_CUT_DATE = date(2023, 8, 28)
STAMP_BEFORE = 0.001
STAMP_AFTER = 0.0005


@dataclass(frozen=True)
class Spec:
    """一个品种怎么交易。

    lot：一手多少（股、张、份、手）。multiplier：一点值多少钱（股票为 1）。
    margin：保证金比例；None 表示全额现金买卖。t_plus：1 表示当天买的当天不能卖。
    short：能不能做空。stamp：卖出收不收印花税。tick：最小变动价位，用于按「跳」算滑点。
    """

    kind: str
    lot: int
    multiplier: float = 1.0
    margin: float | None = None
    t_plus: int = 1
    short: bool = False
    stamp: bool = False
    tick: float = 0.001


STOCK = Spec("stock", 100, t_plus=1, stamp=True, tick=0.01)
ETF = Spec("etf", 100, t_plus=1, tick=0.001)
CB = Spec("cb", 10, t_plus=0, tick=0.001)  # 可转债一手 10 张，当天可以买卖
INDEX = Spec("index", 1, t_plus=1, tick=0.01)  # 示例指数当成可交易标的练手，1 份一手


def future(multiplier: float, margin: float = 0.12, tick: float = 0.2) -> Spec:
    return Spec("future", 1, multiplier=multiplier, margin=margin, t_plus=0, short=True, tick=tick)


@dataclass(frozen=True)
class Costs:
    """交易成本。界面上能改的是佣金率、最低佣金和滑点。

    slippage：股票、ETF、可转债按成交价的比例；期货按「跳」。
    scale：体检「交易成本翻倍」时整体乘 2，佣金、最低佣金、印花税、滑点一起翻。
    """

    commission_rate: float = 0.00025
    min_commission: float = 5.0
    slippage: float = 0.001
    scale: float = 1.0
    slip_abs: float = 0.0  # 脚本里用 FixedSlippage 写的固定价差（单边，元）
    stamp: float | None = None  # 脚本里写死的印花税率；None 表示按日期用当时的税率

    def doubled(self) -> "Costs":
        return replace(self, scale=self.scale * 2)


DEFAULT_COSTS = {
    "stock": Costs(0.00025, 5.0, 0.001),
    "etf": Costs(0.00025, 5.0, 0.001),
    "cb": Costs(0.0001, 1.0, 0.001),
    "index": Costs(0.00025, 5.0, 0.001),
    "future": Costs(0.000023, 0.0, 1.0),  # 期货佣金按成交金额，滑点 1 跳
}


DEFAULT_CASH = {"future": 2_000_000.0}  # 期指一手的名义金额常在百万以上
DEFAULT_LOTS = 1  # 期货每次开仓最多几手


def default_cash(spec: Spec) -> float:
    return DEFAULT_CASH.get(spec.kind, 1_000_000.0)


def stamp_rate(spec: Spec, day: date) -> float:
    if not spec.stamp:
        return 0.0
    return STAMP_BEFORE if day < STAMP_CUT_DATE else STAMP_AFTER


def commission(costs: Costs, amount: float) -> float:
    """佣金按成交金额乘费率，不足最低佣金按最低收，四舍五入到分。"""
    return round(max(amount * costs.commission_rate * costs.scale, costs.min_commission * costs.scale), 2)


def stamp_tax(spec: Spec, costs: Costs, day: date, amount: float) -> float:
    rate = costs.stamp if costs.stamp is not None and spec.stamp else stamp_rate(spec, day)
    return round(amount * rate * costs.scale, 2)


def slipped(spec: Spec, costs: Costs, price: float, side: str) -> float:
    """滑点后的成交价：买贵一点、卖便宜一点。"""
    if spec.kind == "future":
        d = costs.slippage * costs.scale * spec.tick
    else:
        d = (price * costs.slippage + costs.slip_abs) * costs.scale
    return price + d if side == "buy" else price - d
