"""回测引擎（日线、分钟线共用）。

时点约定：
- 每根 K 线收盘后，策略只能看到这根和以前的数据，在这时下单；
- 单子在下一根 K 线开盘按开盘价（加滑点）成交，成交不了就作废，不往后补；
- 策略在 on_start 里下的单，在第一根 K 线开盘成交（用来做「一直拿着不动」）。

成交规则：开盘价在涨停价买不进、在跌停价卖不出；停牌不成交；分钟线里没有成交的那一分钟也不成交；T+1 的品种当天买的当天不能卖；
股票、ETF、可转债全额现金买卖；期货按合约乘数和保证金，可以做空。
除权：复权因子变了，持仓股数按因子比例调整，相当于分红再投资。
期货开仓：没写数量时开 lots 手（默认 1 手），名义金额不超过当时的资金。
期货换月：主力连续换了合约，按两份合约前一天结算价的差调整持仓成本，并收一次平旧开新的佣金。
"""
from __future__ import annotations

import bisect
import math
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Callable, Union

from . import rules
from .rules import Costs, Spec

EPS = 1e-9
T = Union[date, datetime]


def day_of(t: T) -> date:
    return t.date() if isinstance(t, datetime) else t


@dataclass(frozen=True, slots=True)  # 分钟线有几十万根，slots 省一半多内存
class Bar:
    open: float
    high: float
    low: float
    close: float
    factor: float = 1.0  # 股票复权因子：复权价 = 价格 × factor
    offset: float = 0.0  # 期货换月累计价差：连续价 = 价格 + offset（只用过去的换月，不偷看）
    up_limit: float | None = None
    down_limit: float | None = None
    suspended: bool = False
    no_trade: bool = False  # 分钟线里这一分钟没有成交，价格是照抄前一根的：能算均线，不能成交
    contract: str | None = None  # 期货主力连续当天对应的合约


@dataclass
class Market:
    """times 是全部 K 线时刻（日线就是交易日）；bars[code][t] 是那根 K 线，停牌可以没有。"""

    times: list[T]
    bars: dict[str, dict[T, Bar]]
    specs: dict[str, Spec]
    names: dict[str, str] = field(default_factory=dict)
    period: str = "1d"
    warnings: list[str] = field(default_factory=list)  # 读数据时发现的缺口，结果页要写明

    def __post_init__(self) -> None:
        self.times = sorted(self.times)
        self._ts: dict[str, list[T]] = {}
        self._adj: dict[str, list[float]] = {}
        for code, by_t in self.bars.items():
            ts = sorted(t for t, b in by_t.items() if not b.suspended)
            self._ts[code] = ts
            self._adj[code] = [by_t[t].close * by_t[t].factor + by_t[t].offset for t in ts]

    def tradable(self, code: str, t: T) -> Bar | None:
        b = self.bars.get(code, {}).get(t)
        return None if b is None or b.suspended else b

    def last_bar(self, code: str, t: T) -> Bar | None:
        ts = self._ts.get(code, [])
        i = bisect.bisect_right(ts, t)
        return self.bars[code][ts[i - 1]] if i else None


@dataclass
class Order:
    code: str
    side: str  # "buy" / "sell"
    signal_t: T | None
    reason: str
    value: float | None = None  # 开仓最多用多少钱（期货是名义金额）；None 表示能用的全部
    qty: float | None = None  # 平仓或减仓的数量；None 表示全部
    tag: str = ""  # 买卖归因短标签
    line: int = 0  # 触发下单的脚本行号


@dataclass
class Trade:
    t: T
    code: str
    side: str  # buy / sell / adjust
    status: str  # filled 成交 / rejected 没成交 / adjust 除权换月 / delisted 退市折成现金 / expired 回测结束没机会成交
    reason: str
    signal_t: T | None = None
    price: float = 0.0
    qty: float = 0.0
    amount: float = 0.0
    commission: float = 0.0
    stamp: float = 0.0
    action: str = ""  # 开多 / 加多 / 卖出 / 开空 / 平空 / 除权 / 换月
    note: str = ""  # 没成交的原因，或调整说明
    need_cash: float = 0.0  # 因为钱不够没成交时，本金大约要多少才够一手
    tag: str = ""  # 买卖归因分类标签
    line: int = 0  # 脚本行号
    ref_price: float = 0.0  # 未加滑点的基准成交价（开盘价或收盘价）


@dataclass
class Position:
    qty: float = 0.0  # 正数做多，负数做空
    avg: float = 0.0  # 持仓成本价
    opened: T | None = None
    bought_day: date | None = None
    bought_qty: float = 0.0
    factor: float | None = None
    offset: float | None = None
    contract: str | None = None


@dataclass
class Result:
    trades: list[Trade]
    equity: list[tuple[T, float]]
    cash0: float
    start: T
    end: T
    params: dict


class Context:
    """策略能用的全部东西。历史只到当前这根 K 线为止。"""

    def __init__(self, engine: "Engine", t: T):
        self._e = engine
        self.now = t

    @property
    def unit(self) -> tuple[str, str]:
        """一根 K 线怎么叫：（均线前面的字，拿多久的字）。"""
        return ("日", "天") if self._e.market.period == "1d" else ("分钟", "分钟")

    @property
    def cash(self) -> float:
        return self._e.cash

    def position(self, code: str) -> float:
        p = self._e.pos.get(code)
        return p.qty if p else 0.0

    def holding_bars(self, code: str) -> int:
        """从开仓那根 K 线算起，到现在过了几根（开仓那根算 0）。没有持仓返回 -1。"""
        p = self._e.pos.get(code)
        if p is None or abs(p.qty) <= EPS or p.opened is None:
            return -1
        ts = self._e.market.times
        return bisect.bisect_right(ts, self.now) - bisect.bisect_right(ts, p.opened)

    def closes(self, code: str, n: int) -> list[float]:
        """最近 n 根有成交的 K 线的复权（连续）收盘价，最后一个是当前这根。"""
        m = self._e.market
        i = bisect.bisect_right(m._ts.get(code, []), self.now)
        return m._adj.get(code, [])[max(0, i - n):i]

    def trading_now(self, code: str) -> bool:
        return self._e.market.tradable(code, self.now) is not None

    def buy(self, code: str, reason: str, value: float | None = None, qty: float | None = None, tag: str = "") -> None:
        """做多开仓或加仓；有空单时是平空。"""
        self._e.pending.append(Order(code, "buy", self.now, reason, value=value, qty=qty, tag=tag or _derive_tag(reason)))

    def sell(self, code: str, reason: str, qty: float | None = None, value: float | None = None, tag: str = "") -> None:
        """有多单时是卖出；没有多单且品种能做空时是开空。"""
        self._e.pending.append(Order(code, "sell", self.now, reason, value=value, qty=qty, tag=tag or _derive_tag(reason)))


def _derive_tag(reason: str) -> str:
    s = (reason or "").strip()
    if not s:
        return "信号触发"
    for sep in ("：", ":", "｜", "|", "，", ","):
        if sep in s:
            head = s.split(sep, 1)[0].strip()
            if 2 <= len(head) <= 24:
                return head
    return s[:24]


class Strategy:
    params: dict = {}

    def on_start(self, ctx: Context) -> None:
        pass

    def on_bar(self, ctx: Context) -> None:
        pass

    def on_fill(self, trade: Trade) -> None:
        pass


class Engine:
    def __init__(self, market: Market, strategy: Strategy, cash: float | None = None,
                 costs: Costs | dict[str, Costs] | None = None,
                 start: T | None = None, end: T | None = None, lots: int = rules.DEFAULT_LOTS,
                 exec_mode: str = "next_open", limit_check: bool = True, t_plus_override: bool | None = None):
        self.market = market
        self.strategy = strategy
        self.costs = costs
        self.exec_mode = exec_mode
        self.limit_check = limit_check
        self.t_plus_override = t_plus_override
        if cash is None:
            cash = max(rules.default_cash(s) for s in market.specs.values())
        self.lots = lots
        self.cash0 = self.cash = float(cash)
        self.times = [t for t in market.times
                      if (start is None or day_of(t) >= day_of(start)) and (end is None or day_of(t) <= day_of(end))]
        if not self.times:
            raise ValueError("这段时间里没有行情")
        self.pos: dict[str, Position] = {}
        self.pending: list[Order] = []
        self.trades: list[Trade] = []
        self.equity: list[tuple[T, float]] = []

    def _costs(self, spec: Spec) -> Costs:
        if isinstance(self.costs, Costs):
            return self.costs
        if isinstance(self.costs, dict) and spec.kind in self.costs:
            return self.costs[spec.kind]
        return rules.DEFAULT_COSTS[spec.kind]

    # ---- 估值 ----
    def _value(self, t: T, at_open: bool = False) -> tuple[float, float]:
        """返回（权益，占用保证金）。"""
        eq, used = self.cash, 0.0
        for code, p in self.pos.items():
            if abs(p.qty) <= EPS:
                continue
            spec = self.market.specs[code]
            b = self.market.tradable(code, t) if at_open else None
            b = b or self.market.last_bar(code, t)
            if b is None:
                continue
            px = b.open if at_open and self.market.tradable(code, t) else b.close
            if spec.margin is None:
                eq += p.qty * px
            else:
                eq += p.qty * (px - p.avg) * spec.multiplier
                used += abs(p.qty) * px * spec.multiplier * spec.margin
        return eq, used

    # ---- 除权和换月 ----
    def _corporate(self, t: T) -> None:
        for code, p in self.pos.items():
            b = self.market.tradable(code, t)
            if b is None or abs(p.qty) <= EPS:
                continue
            spec = self.market.specs[code]
            if p.factor is not None and abs(b.factor - p.factor) > EPS * max(1.0, p.factor):
                ratio = b.factor / p.factor
                old = p.qty
                p.qty *= ratio
                p.avg /= ratio
                for o in self.pending:  # 昨天收盘后定的卖出股数，也跟着除权折算
                    if o.code == code and o.qty is not None:
                        o.qty *= ratio
                self.trades.append(Trade(t, code, "adjust", "adjust", "除权，按复权因子调整股数",
                                         qty=p.qty - old, action="除权", note=f"{old:g} 股变为 {p.qty:g} 股"))
            if p.offset is not None and abs(b.offset - p.offset) > EPS:
                gap = b.offset - p.offset
                p.avg -= gap
                c = self._costs(spec)
                ref = b.open - gap  # 旧合约的大致价格，只用来算换月佣金
                fee = rules.commission(c, abs(p.qty) * ref * spec.multiplier) + \
                    rules.commission(c, abs(p.qty) * b.open * spec.multiplier)
                self.cash -= fee
                self.trades.append(Trade(t, code, "adjust", "adjust", "主力合约换月", qty=0.0, commission=fee,
                                         action="换月", note=f"{p.contract or ''} 换成 {b.contract or ''}".strip()))
            p.factor, p.offset, p.contract = b.factor, b.offset, b.contract

    # ---- 成交 ----
    def _fill(self, t: T, o: Order, at_close: bool = False) -> Trade:
        spec = self.market.specs[o.code]
        c = self._costs(spec)
        tag = o.tag or _derive_tag(o.reason)
        tr = Trade(t, o.code, o.side, "rejected", o.reason, o.signal_t, tag=tag, line=o.line)
        b = self.market.tradable(o.code, t)
        if b is None:
            tr.note = "停牌，当天作废"
            return tr
        base_px = b.close if at_close else b.open
        tr.ref_price = base_px
        if b.no_trade:
            tr.price, tr.note = base_px, "这一分钟没有人成交，没买卖到"
            return tr
        if self.limit_check:
            if o.side == "buy" and b.up_limit is not None and base_px >= b.up_limit - EPS:
                tr.price, tr.note = base_px, "开盘在涨停价，买不进" if not at_close else "收盘在涨停价，买不进"
                return tr
            if o.side == "sell" and b.down_limit is not None and base_px <= b.down_limit + EPS:
                tr.price, tr.note = base_px, "开盘在跌停价，卖不出" if not at_close else "收盘在跌停价，卖不出"
                return tr
        px = rules.slipped(spec, c, base_px, o.side)
        if self.limit_check:
            if b.up_limit is not None:
                px = min(px, b.up_limit)
            if b.down_limit is not None:
                px = max(px, b.down_limit)
        tr.price = px
        p = self.pos.setdefault(o.code, Position())
        closing = (o.side == "sell" and p.qty > EPS) or (o.side == "buy" and p.qty < -EPS)
        if closing:
            return self._close(t, o, tr, spec, c, p, px)
        if o.side == "sell" and not spec.short:
            tr.note = "没有持仓"
            return tr
        return self._open(t, o, tr, spec, c, p, px, b)

    def _close(self, t, o, tr, spec, c, p, px) -> Trade:
        held = abs(p.qty)
        sellable = held
        t_plus_active = (1 if self.t_plus_override else 0) if (self.t_plus_override is not None and spec.kind in ("stock", "etf", "index")) else spec.t_plus
        if o.side == "sell" and t_plus_active == 1 and p.bought_day == day_of(t):
            sellable = held - p.bought_qty
        want = held if o.qty is None else min(o.qty, held)
        n = want if want >= held - EPS else spec.fit(want)
        n = min(n, sellable)
        if n <= EPS:
            tr.note = "T+1，当天买的不能卖" if sellable <= EPS else f"{spec.board}一次至少卖 {spec.lot} 股" if spec.board else "不足一手"
            return tr
        amt = n * px * spec.multiplier
        tr.commission = rules.commission(c, amt)
        tr.stamp = rules.stamp_tax(spec, c, day_of(t), amt) if o.side == "sell" else 0.0
        sign = 1 if p.qty > 0 else -1
        if spec.margin is None:
            self.cash += amt - tr.commission - tr.stamp
        else:
            self.cash += sign * n * (px - p.avg) * spec.multiplier - tr.commission - tr.stamp
        p.qty -= sign * n
        if abs(p.qty) <= EPS:
            self.pos.pop(o.code)
        tr.action = "卖出" if sign > 0 else "平空"
        tr.status, tr.qty, tr.amount = "filled", n, amt
        return tr

    def _open(self, t, o, tr, spec, c, p, px, b) -> Trade:
        unit = px * spec.multiplier * spec.lot  # 一手的金额（期货是名义金额）
        eq, used = self._value(t, at_open=True)
        if spec.margin is None:
            budget = self.cash if o.value is None else min(o.value, self.cash)
        else:
            budget = eq if o.value is None else o.value
        n = spec.fit(budget / unit * spec.lot + EPS)
        if o.qty is not None:
            n = min(n, spec.fit(o.qty))
        elif o.value is None and spec.margin is not None:
            n = min(n, self.lots)

        def ok(k: float) -> bool:
            amt = k * px * spec.multiplier
            fee = rules.commission(c, amt)
            if spec.margin is None:
                return amt + fee <= self.cash + EPS
            return used + amt * spec.margin + fee <= eq + EPS

        while n > 0 and not ok(n):
            n = spec.fit(n - (spec.step or spec.lot))
        if n <= 0:
            tr.note = "钱不够开一手" if spec.margin is not None else "钱不够买一手"
            if spec.board:
                tr.note = f"钱不够：{spec.board}一次至少买 {spec.lot} 股，约需 {math.ceil(unit + rules.commission(c, unit)):,} 元"
            if budget > EPS:
                tr.need_cash = self.cash0 * (unit + rules.commission(c, unit)) / budget
            return tr
        amt = n * px * spec.multiplier
        tr.commission = rules.commission(c, amt)
        sign = 1 if o.side == "buy" else -1
        self.cash -= (amt if spec.margin is None else 0.0) + tr.commission
        new_qty = p.qty + sign * n
        p.avg = (abs(p.qty) * p.avg + n * px) / abs(new_qty)
        if abs(p.qty) <= EPS:
            p.opened = t
            tr.action = "开多" if sign > 0 else "开空"
        else:
            tr.action = "加多" if sign > 0 else "加空"
        p.qty = new_qty
        if sign > 0:
            d = day_of(t)
            p.bought_qty = (p.bought_qty if p.bought_day == d else 0.0) + n
            p.bought_day = d
        p.factor, p.offset, p.contract = b.factor, b.offset, b.contract
        tr.status, tr.qty, tr.amount = "filled", n, amt
        return tr

    def _execute(self, t: T, at_close: bool = False) -> None:
        orders, self.pending = self.pending, []
        # 先平仓后开仓，平仓回来的钱这根 K 线就能用。
        def closing(o: Order) -> bool:
            q = self.pos.get(o.code)
            return q is not None and ((o.side == "sell" and q.qty > EPS) or (o.side == "buy" and q.qty < -EPS))

        for o in [o for o in orders if closing(o)] + [o for o in orders if not closing(o)]:
            tr = self._fill(t, o, at_close=at_close)
            self.trades.append(tr)
            if tr.status == "filled":
                self.strategy.on_fill(tr)
        self.pos = {k: v for k, v in self.pos.items() if abs(v.qty) > EPS}

    def run(self) -> Result:
        self.strategy.on_start(Context(self, self.times[0]))
        for t in self.times:
            self._corporate(t)
            self._execute(t, at_close=False)
            self.strategy.on_bar(Context(self, t))
            if self.exec_mode == "same_close" and self.pending:
                self._execute(t, at_close=True)
            self.equity.append((t, self._value(t)[0]))
        for o in self.pending:  # 最后一根 K 线收盘后下的单没有下一根可以成交
            self.trades.append(Trade(self.times[-1], o.code, o.side, "expired", o.reason, o.signal_t,
                                     note="回测到此结束，这个信号没有机会成交", tag=o.tag or _derive_tag(o.reason), line=o.line))
        self.pending = []
        return Result(self.trades, self.equity, self.cash0, self.times[0], self.times[-1],
                      dict(getattr(self.strategy, "params", {})))


def run(market: Market, make_strategy: Callable[[dict], Strategy], params: dict, **kw) -> Result:
    return Engine(market, make_strategy(params), **kw).run()
