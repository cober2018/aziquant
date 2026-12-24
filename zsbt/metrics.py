"""回测结果的数字：总收益、年化、最大回撤、完整交易。只陈述数字，不做评价。"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from .engine import Market, Result, T, day_of


@dataclass
class RoundTrip:
    """一笔完整交易：一次开仓成交，到它全部平掉（期末没平的按最后收盘价算）。"""

    code: str
    opened: T
    closed: T | None
    qty: float
    pnl: float  # 已扣佣金、印花税


@dataclass
class Summary:
    total_return: float
    annual_return: float
    max_drawdown: float  # 正数，0.18 表示从高点最多回落 18%
    dd_peak: T | None
    dd_trough: T | None
    trades: int  # 成交笔数（买、卖各算一笔）
    round_trips: int
    fees: float  # 佣金 + 印花税 + 换月佣金
    final: float


def round_trips(res: Result, market: Market) -> list[RoundTrip]:
    out: list[RoundTrip] = []
    lots: dict[str, list[list]] = {}  # code → [[开仓时刻, 剩余数量, 成本价, 开仓数量, 已实现盈亏, 方向, 每单位开仓费]]
    for tr in res.trades:
        spec = market.specs[tr.code]
        q = lots.setdefault(tr.code, [])
        if tr.status == "adjust":
            if tr.action == "除权" and q:
                held = sum(l[1] for l in q)
                ratio = (held + tr.qty) / held
                for l in q:
                    l[1] *= ratio
                    l[2] /= ratio
                    l[6] /= ratio
                    l[3] *= ratio
            elif tr.action == "换月" and q:
                held = sum(l[1] for l in q)
                for l in q:
                    l[4] -= tr.commission * l[1] / held
            continue
        if tr.status not in ("filled", "delisted"):
            continue
        if tr.action in ("开多", "加多", "开空", "加空"):
            sign = 1 if tr.side == "buy" else -1
            q.append([tr.t, tr.qty, tr.price, tr.qty, 0.0, sign, tr.commission / tr.qty])
            continue
        left = tr.qty
        exit_fee_unit = (tr.commission + tr.stamp) / tr.qty
        while left > 1e-9 and q:
            l = q[0]
            n = min(left, l[1])
            l[4] += l[5] * n * (tr.price - l[2]) * spec.multiplier - n * exit_fee_unit - n * l[6]
            l[1] -= n
            left -= n
            if l[1] <= 1e-9:
                out.append(RoundTrip(tr.code, l[0], tr.t, l[3], l[4]))
                q.pop(0)
    end = res.end
    for code, q in lots.items():
        b = market.last_bar(code, end)
        mult = market.specs[code].multiplier
        for l in q:
            if l[1] > 1e-9 and b is not None:
                l[4] += l[5] * l[1] * (b.close - l[2]) * mult - l[1] * l[6]
                out.append(RoundTrip(code, l[0], None, l[3], l[4]))
    return out


def summarize(res: Result, market: Market) -> Summary:
    eq = res.equity
    final = eq[-1][1]
    total = final / res.cash0 - 1
    days = (day_of(eq[-1][0]) - day_of(eq[0][0])).days
    annual = (1 + total) ** (365.25 / days) - 1 if days > 0 and total > -1 else total
    peak_v, peak_t, mdd, best = eq[0][1], eq[0][0], 0.0, (None, None)
    for t, v in eq:
        if v > peak_v:
            peak_v, peak_t = v, t
        dd = 1 - v / peak_v if peak_v > 0 else 0.0
        if dd > mdd:
            mdd, best = dd, (peak_t, t)
    fills = [t for t in res.trades if t.status == "filled"]
    fees = sum(t.commission + t.stamp for t in res.trades if t.status in ("filled", "adjust"))
    return Summary(total, annual, mdd, best[0], best[1], len(fills), len(round_trips(res, market)), fees, final)
