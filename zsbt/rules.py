"""品种规则和交易成本。

引擎用这里的规则；独立核对程序（zsbt/check.py）不 import 本模块，自己再写一遍。
"""
from __future__ import annotations

import math
from dataclasses import dataclass, replace
from datetime import date

# 股票卖出印花税，2023-08-28 起减半。
STAMP_CUT_DATE = date(2023, 8, 28)
STAMP_BEFORE = 0.001
STAMP_AFTER = 0.0005


@dataclass(frozen=True)
class Spec:
    """一个品种怎么交易。

    lot：一次至少买卖多少（股、张、份、手）。step：超过 lot 以后每次加多少，不写就和 lot 一样。
    board：板块名，买卖数量和别的股票不一样时才写。multiplier：一点值多少钱（股票为 1）。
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
    step: int = 0
    board: str = ""

    def fit(self, n: float) -> float:
        """不超过 n、又符合申报数量规定的最大数量；连最低数量都不到时是 0。"""
        step = self.step or self.lot
        return 0 if n < self.lot - 1e-9 else self.lot + math.floor((n - self.lot) / step + 1e-9) * step


# 申报数量，2026-12-24 对过三家交易所《交易规则》（都是 2026 年修订、2026-07-06 起施行）的原文：
# - 沪深主板、创业板：买入是 100 股的整数倍；卖出时余额不足 100 股的部分一次卖完。
#   上交所第 3.3.8 条、深交所第 3.3.8 条。
# - 科创板：单笔不小于 200 股，没有要求整数倍，所以超过后按 1 股加；卖出时余额不足 200 股的部分一次卖完。
#   上交所第 6.7 条。
# - 北交所：单笔不低于 100 股，没有要求整数倍；卖出时余额不足 100 股的部分一次卖完。北交所第 3.3.8 条。
# 单笔数量上限（科创板限价 10 万股、创业板限价 30 万股、其他 100 万股）没有处理：超过时可以拆成几笔。
STOCK = Spec("stock", 100, t_plus=1, stamp=True, tick=0.01)
STAR = replace(STOCK, lot=200, step=1, board="科创板")
BSE = replace(STOCK, step=1, board="北交所")


# 换过代码的公司：旧代码 → 新代码。数据包里有换代码记录（code_change 表）就用那份，没有才用这几行
RENAMED = {"000022.SZ": "001872.SZ", "000043.SZ": "001914.SZ", "300114.SZ": "302132.SZ"}


def stock(code: str) -> Spec:
    """按代码找板块。"""
    if code.endswith(".BJ"):
        return BSE
    return STAR if code.startswith(("688", "689")) and code.endswith(".SH") else STOCK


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
