"""教学策略。每个策略只管一只标的，参数就是模板填空里的数字。"""
from __future__ import annotations

import math

from .engine import Context, Strategy, Trade


def _gap(a: float, b: float) -> float:
    """两条均线的差；差在价格的十亿分之一以内算相等，免得浮点误差把「相等」算成「穿过」。"""
    d = a - b
    return 0.0 if abs(d) <= 1e-9 * max(abs(a), abs(b), 1.0) else d


class BuyAndHold(Strategy):
    """第一根 K 线开盘买入，一直拿到最后。体检第 1 项拿它比。

    股票、ETF、可转债用全部本金买；期货按设定的手数（默认 1 手）做多主力连续，名义金额不超过本金。
    """

    numeric: tuple = ()

    def __init__(self, params: dict):
        self.params = dict(params)
        self.code = params["code"]

    def on_start(self, ctx: Context) -> None:
        ctx.buy(self.code, "第一天开盘买入，一直拿着")


class MACross(Strategy):
    """当 [short] 日均线向上穿过 [long] 日均线时买入，向下穿过时卖出，最多拿 [max_days] 天。

    direction 为 "short" 时反过来：向下穿过时开空，向上穿过时平空（只有能做空的品种可用）。
    均线用复权（期货用换月连续）收盘价算；max_days 为 0 表示不限。
    """

    defaults = {"short": 5, "long": 20, "max_days": 0, "direction": "long"}
    numeric = ("short", "long", "max_days")

    def __init__(self, params: dict):
        self.params = {**self.defaults, **params}
        self.code = self.params["code"]

    def on_bar(self, ctx: Context) -> None:
        if not ctx.trading_now(self.code):
            return
        s, l, cap = int(self.params["short"]), int(self.params["long"]), int(self.params["max_days"])
        if s <= 0 or l <= 0:
            return
        px = ctx.closes(self.code, max(s, l) + 1)
        if len(px) < max(s, l) + 1:
            return
        now = _gap(sum(px[-s:]) / s, sum(px[-l:]) / l)
        prev = _gap(sum(px[-s - 1:-1]) / s, sum(px[-l - 1:-1]) / l)
        u, hold = ctx.unit
        up = prev <= 0 and now > 0
        down = prev >= 0 and now < 0
        pos = ctx.position(self.code)
        expired = pos != 0 and cap > 0 and ctx.holding_bars(self.code) >= cap
        if self.params["direction"] == "short":
            if pos == 0 and down:
                ctx.sell(self.code, f"{s} {u}均线向下穿过 {l} {u}均线，开空")
            elif pos < 0 and (up or expired):
                ctx.buy(self.code, f"{s} {u}均线向上穿过 {l} {u}均线，平空" if up else f"已经拿满 {cap} {hold}，平空")
        else:
            if pos == 0 and up:
                ctx.buy(self.code, f"{s} {u}均线向上穿过 {l} {u}均线")
            elif pos > 0 and (down or expired):
                ctx.sell(self.code, f"{s} {u}均线向下穿过 {l} {u}均线" if down else f"已经拿满 {cap} {hold}")


class Grid(Strategy):
    """价格每跌 [step]% 买一份，每涨 [step]% 卖一份，最多 [units] 份。

    以开始那天的复权收盘价为起点，价格比起点低 k 格就应当拿 k 份（不超过 units 份），
    一天最多加一份；每份的钱是本金除以份数。只做多。
    """

    defaults = {"step": 3, "units": 10}
    numeric = ("step", "units")

    def __init__(self, params: dict):
        self.params = {**self.defaults, **params}
        self.code = self.params["code"]
        self.base: float | None = None
        self.held = 0
        self.unit_value = 0.0
        self._after_sell = 0

    def on_start(self, ctx: Context) -> None:
        self.unit_value = ctx.cash / int(self.params["units"])

    def on_fill(self, trade: Trade) -> None:
        if trade.side == "buy":
            self.held += 1
        elif trade.side == "sell":
            self.held = self._after_sell

    def on_bar(self, ctx: Context) -> None:
        if not ctx.trading_now(self.code):
            return
        p = ctx.closes(self.code, 1)[-1]
        if self.base is None:
            self.base = p
            return
        step, units = float(self.params["step"]) / 100, int(self.params["units"])
        if step <= 0 or units <= 0:
            return
        k = math.floor(math.log(self.base / p) / math.log(1 + step) + 1e-12)
        target = min(max(k, 0), units)
        pos = ctx.position(self.code)
        if target > self.held:
            ctx.buy(self.code, f"比起点低了 {target} 格，加一份", value=self.unit_value)
        elif target < self.held and pos > 0:
            self._after_sell = target
            if target == 0:
                ctx.sell(self.code, "回到起点以上，全部卖出")
            else:
                ctx.sell(self.code, f"回升到第 {target} 格，卖一份", qty=pos * (self.held - target) / self.held)


TEMPLATES = {"ma_cross": MACross, "grid": Grid, "buy_hold": BuyAndHold}


def make(template: str):
    cls = TEMPLATES[template]
    return lambda params: cls(params)
