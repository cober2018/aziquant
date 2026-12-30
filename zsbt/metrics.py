"""回测结果的数字：总收益、年化、最大回撤、完整交易、逐笔归因与 14 项标准量化指标。只陈述数字，不做评价。"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date

from .engine import Market, Result, T, _derive_tag, day_of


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


def _bar_factor(market: Market, code: str, t: T) -> float:
    b = market.tradable(code, t) or market.last_bar(code, t)
    return float(b.factor) if b is not None and b.factor else 1.0


def _bar_ref_open(market: Market, code: str, t: T, fallback: float) -> float:
    b = market.tradable(code, t)
    return float(b.open) if b is not None else fallback


def detailed_round_trips(res: Result, market: Market, names: dict[str, str] | None = None) -> list[dict]:
    """生成带开平仓双原因、原始/后复权双价格、费用/滑点与持仓周期的逐笔回合交割记录。"""
    times = [t for t, _ in res.equity]
    at = {t: i for i, t in enumerate(times)}
    out: list[dict] = []
    lots: dict[str, list[dict]] = {}
    seq = 0

    for tr in res.trades:
        spec = market.specs[tr.code]
        q = lots.setdefault(tr.code, [])
        if tr.status == "adjust":
            if tr.action == "除权" and q:
                held = sum(l["rem_qty"] for l in q)
                if held > 1e-9:
                    ratio = (held + tr.qty) / held
                    for l in q:
                        l["rem_qty"] *= ratio
                        l["cost_px"] /= ratio
                        l["unit_entry_fee"] /= ratio
                        l["unit_entry_slip"] /= ratio
                        l["adj_qty"] *= ratio
            elif tr.action == "换月" and q:
                held = sum(l["rem_qty"] for l in q)
                if held > 1e-9:
                    for l in q:
                        share_fee = tr.commission * l["rem_qty"] / held
                        l["realized_pnl"] -= share_fee
                        l["fee_acc"] += share_fee
            continue
        if tr.status not in ("filled", "delisted"):
            continue
        fac = _bar_factor(market, tr.code, tr.t)
        ref_px = tr.ref_price if tr.ref_price > 0 else _bar_ref_open(market, tr.code, tr.t, tr.price)
        unit_slip = abs(tr.price - ref_px) * spec.multiplier if tr.status == "filled" else 0.0
        tag = tr.tag or _derive_tag(tr.reason)

        if tr.action in ("开多", "加多", "开空", "加空"):
            sign = 1 if tr.side == "buy" else -1
            q.append({
                "opened": tr.t,
                "rem_qty": tr.qty,
                "init_qty": tr.qty,
                "adj_qty": tr.qty,
                "cost_px": tr.price,
                "entry_raw_px": tr.price,
                "entry_hfq_px": tr.price * fac,
                "realized_pnl": 0.0,
                "sign": sign,
                "unit_entry_fee": tr.commission / tr.qty,
                "unit_entry_slip": unit_slip,
                "fee_acc": 0.0,
                "slip_acc": 0.0,
                " weighted_exit_raw": 0.0,
                "weighted_exit_hfq": 0.0,
                "closed_qty": 0.0,
                "entry_tag": tag,
                "entry_reason": tr.reason,
            })
            continue

        left = tr.qty
        exit_fee_unit = (tr.commission + tr.stamp) / tr.qty if tr.qty > 0 else 0.0
        exit_comm_unit = tr.commission / tr.qty if tr.qty > 0 else 0.0
        exit_stamp_unit = tr.stamp / tr.qty if tr.qty > 0 else 0.0
        while left > 1e-9 and q:
            l = q[0]
            n = min(left, l["rem_qty"])
            fee_part = n * (l["unit_entry_fee"] + exit_fee_unit)
            slip_part = n * (l["unit_entry_slip"] + unit_slip)
            l["realized_pnl"] += l["sign"] * n * (tr.price - l["cost_px"]) * spec.multiplier - fee_part
            l["fee_acc"] += fee_part
            l["slip_acc"] += slip_part
            l["stamp_acc"] = l.get("stamp_acc", 0.0) + n * exit_stamp_unit
            l["comm_acc"] = l.get("comm_acc", 0.0) + n * (l["unit_entry_fee"] + exit_comm_unit)
            l[" weighted_exit_raw"] += n * tr.price
            l["weighted_exit_hfq"] += n * (tr.price * fac)
            l["closed_qty"] += n
            l["rem_qty"] -= n
            left -= n
            if l["rem_qty"] <= 1e-9:
                seq += 1
                ei = at.get(l["opened"], 0)
                xi = at.get(tr.t, len(times) - 1)
                denom = max(1e-9, l["init_qty"] * l["entry_raw_px"] * spec.multiplier)
                cq = max(1e-9, l["closed_qty"])
                out.append({
                    "id": seq,
                    "code": tr.code,
                    "name": (names or market.names).get(tr.code, tr.code),
                    "direction": "LONG" if l["sign"] > 0 else "SHORT",
                    "status": "DELISTED" if tr.status == "delisted" else "CLOSED",
                    "entry_time": str(l["opened"]),
                    "exit_time": str(tr.t),
                    "entry_idx": ei,
                    "exit_idx": xi,
                    "holding_bars": max(1, xi - ei),
                    "qty": round(l["adj_qty"], 4),
                    "entry_raw_price": round(l["entry_raw_px"], 4),
                    "entry_hfq_price": round(l["entry_hfq_px"], 4),
                    "exit_raw_price": round(l[" weighted_exit_raw"] / cq, 4),
                    "exit_hfq_price": round(l["weighted_exit_hfq"] / cq, 4),
                    "commission": round(l.get("comm_acc", l["fee_acc"]), 2),
                    "stamp_tax": round(l.get("stamp_acc", 0.0), 2),
                    "fee_total": round(l["fee_acc"], 2),
                    "slip_cost": round(l["slip_acc"], 2),
                    "net_pnl": round(l["realized_pnl"], 2),
                    "return_pct": round(l["realized_pnl"] / denom, 6),
                    "entry_tag": l["entry_tag"],
                    "entry_reason": l["entry_reason"],
                    "exit_tag": "退市折现" if tr.status == "delisted" else tag,
                    "exit_reason": tr.note if tr.status == "delisted" else tr.reason,
                })
                q.pop(0)

    end = res.end
    end_idx = len(times) - 1
    for code, q in lots.items():
        b = market.last_bar(code, end)
        mult = market.specs[code].multiplier
        fac = float(b.factor) if b is not None and b.factor else 1.0
        for l in q:
            if l["rem_qty"] > 1e-9 and b is not None:
                seq += 1
                n = l["rem_qty"]
                entry_fee_rem = n * l["unit_entry_fee"]
                entry_slip_rem = n * l["unit_entry_slip"]
                pnl = l["realized_pnl"] + l["sign"] * n * (b.close - l["cost_px"]) * mult - entry_fee_rem
                fee_tot = l["fee_acc"] + entry_fee_rem
                slip_tot = l["slip_acc"] + entry_slip_rem
                ei = at.get(l["opened"], 0)
                denom = max(1e-9, l["init_qty"] * l["entry_raw_px"] * mult)
                out.append({
                    "id": seq,
                    "code": code,
                    "name": (names or market.names).get(code, code),
                    "direction": "LONG" if l["sign"] > 0 else "SHORT",
                    "status": "OPEN",
                    "entry_time": str(l["opened"]),
                    "exit_time": str(end),
                    "entry_idx": ei,
                    "exit_idx": end_idx,
                    "holding_bars": max(1, end_idx - ei),
                    "qty": round(l["adj_qty"], 4),
                    "entry_raw_price": round(l["entry_raw_px"], 4),
                    "entry_hfq_price": round(l["entry_hfq_px"], 4),
                    "exit_raw_price": round(b.close, 4),
                    "exit_hfq_price": round(b.close * fac, 4),
                    "commission": round(l.get("comm_acc", 0.0) + entry_fee_rem, 2),
                    "stamp_tax": round(l.get("stamp_acc", 0.0), 2),
                    "fee_total": round(fee_tot, 2),
                    "slip_cost": round(slip_tot, 2),
                    "net_pnl": round(pnl, 2),
                    "return_pct": round(pnl / denom, 6),
                    "entry_tag": l["entry_tag"],
                    "entry_reason": l["entry_reason"],
                    "exit_tag": "期末持仓估值",
                    "exit_reason": "回测结束时尚未平仓，按期末收盘价盯市估值",
                })
    return out


def summarize_attribution(trips: list[dict], cash0: float) -> dict:
    """按买入触发原因（entry_tag）与卖出触发原因（exit_tag）分类汇总笔数、胜率、盈亏比与净收益贡献。"""
    def _group(tag_key: str, reason_key: str) -> list[dict]:
        buckets: dict[str, list[dict]] = {}
        for rt in trips:
            t = rt.get(tag_key) or "信号触发"
            buckets.setdefault(t, []).append(rt)
        rows = []
        for tag, items in buckets.items():
            n = len(items)
            wins = [x["net_pnl"] for x in items if x["net_pnl"] > 0]
            losses = [x["net_pnl"] for x in items if x["net_pnl"] <= 0]
            avg_win = sum(wins) / len(wins) if wins else 0.0
            avg_loss = abs(sum(losses) / len(losses)) if losses else 0.0
            payoff = round(avg_win / avg_loss, 3) if avg_loss > 1e-9 else (round(avg_win, 2) if avg_win > 0 else 0.0)
            gross_loss = abs(sum(losses))
            pf = round(sum(wins) / gross_loss, 3) if gross_loss > 1e-9 else None
            net = sum(x["net_pnl"] for x in items)
            rows.append({
                "tag": tag,
                "sample_reason": items[0].get(reason_key, tag),
                "count": n,
                "win_count": len(wins),
                "loss_count": len(losses),
                "win_rate": round(len(wins) / n, 4) if n else 0.0,
                "avg_win": round(avg_win, 2),
                "avg_loss": round(avg_loss, 2),
                "payoff_ratio": payoff if avg_loss > 1e-9 else None,
                "profit_factor": pf,
                "avg_return_pct": round(sum(x["return_pct"] for x in items) / n, 6) if n else 0.0,
                "avg_holding_bars": round(sum(x["holding_bars"] for x in items) / n, 1) if n else 0.0,
                "net_pnl": round(net, 2),
                "pnl_pct": round(net / cash0, 6) if cash0 > 0 else 0.0,
            })
        rows.sort(key=lambda r: (-abs(r["net_pnl"]), -r["count"]))
        return rows

    return {
        "buy": _group("entry_tag", "entry_reason"),
        "sell": _group("exit_tag", "exit_reason"),
    }


def compute_quant_metrics(
    res: Result,
    sm: Summary,
    trips: list[dict],
    bench_equity: list[float] | None = None,
    slip_total: float = 0.0,
    exposure_ratio: float | None = None,
    period: str = "1d",
) -> dict:
    """计算 14 项标准机构量化指标矩阵。"""
    eq = [v for _, v in res.equity]
    n = len(eq)
    bars_per_year = {
        "1d": 252.0,
        "30m": 252.0 * 8.0,
        "15m": 252.0 * 16.0,
        "5m": 252.0 * 48.0,
        "1m": 252.0 * 240.0,
    }.get(period, 252.0)

    rets = [(eq[i] / eq[i - 1] - 1.0) if eq[i - 1] > 0 else 0.0 for i in range(1, n)]
    mean_r = sum(rets) / len(rets) if rets else 0.0
    var_r = sum((r - mean_r) ** 2 for r in rets) / (len(rets) - 1) if len(rets) > 1 else 0.0
    vol = math.sqrt(var_r) * math.sqrt(bars_per_year)
    sharpe = (mean_r * bars_per_year) / vol if vol > 1e-12 else 0.0

    down_sq = [min(0.0, r) ** 2 for r in rets]
    down_dev = math.sqrt(sum(down_sq) / len(down_sq)) * math.sqrt(bars_per_year) if down_sq else 0.0
    sortino = (mean_r * bars_per_year) / down_dev if down_dev > 1e-12 else 0.0
    calmar = sm.annual_return / sm.max_drawdown if sm.max_drawdown > 1e-6 else 0.0

    alpha, beta = 0.0, 1.0
    if bench_equity and len(bench_equity) == n and n > 2:
        brets = [(bench_equity[i] / bench_equity[i - 1] - 1.0) if bench_equity[i - 1] and bench_equity[i - 1] > 0 else 0.0 for i in range(1, n)]
        mean_b = sum(brets) / len(brets)
        var_b = sum((b - mean_b) ** 2 for b in brets) / (len(brets) - 1)
        if var_b > 1e-14:
            cov = sum((r - mean_r) * (b - mean_b) for r, b in zip(rets, brets)) / (len(rets) - 1)
            beta = cov / var_b
        bench_total = bench_equity[-1] / bench_equity[0] - 1.0 if bench_equity[0] > 0 else 0.0
        days = max(1, (day_of(res.equity[-1][0]) - day_of(res.equity[0][0])).days)
        bench_ann = (1.0 + bench_total) ** (365.25 / days) - 1.0 if days > 0 and bench_total > -1 else bench_total
        alpha = sm.annual_return - beta * bench_ann

    wins = [x["net_pnl"] for x in trips if x["net_pnl"] > 0]
    losses = [x["net_pnl"] for x in trips if x["net_pnl"] <= 0]
    win_rate = len(wins) / len(trips) if trips else 0.0
    avg_win = sum(wins) / len(wins) if wins else 0.0
    avg_loss = abs(sum(losses) / len(losses)) if losses else 0.0
    payoff = avg_win / avg_loss if avg_loss > 1e-9 else None
    gross_loss = abs(sum(losses))
    profit_factor = sum(wins) / gross_loss if gross_loss > 1e-9 else None

    traded_notional = sum(abs(t.amount) for t in res.trades if t.status == "filled")
    mean_eq = sum(eq) / n if n else res.cash0
    yrs = max(1.0 / 252.0, (day_of(res.equity[-1][0]) - day_of(res.equity[0][0])).days / 365.25) if n else 1.0
    turnover = (traded_notional / 2.0) / max(1.0, mean_eq) / yrs

    if exposure_ratio is None:
        active_flags = [0] * n
        for rt in trips:
            a = max(0, min(n - 1, rt["entry_idx"]))
            b = max(a, min(n - 1, rt["exit_idx"]))
            for idx in range(a, b + 1):
                active_flags[idx] = 1
        exposure_ratio = sum(active_flags) / n if n else 0.0

    exposure = max(0.0, min(1.0, float(exposure_ratio)))
    cash_ratio = round(1.0 - exposure, 6)
    friction_amt = sm.fees + slip_total
    friction_drag = friction_amt / res.cash0 if res.cash0 > 0 else 0.0

    return {
        "net_return": round(sm.total_return, 6),
        "cagr": round(sm.annual_return, 6),
        "alpha": round(alpha, 6),
        "beta": round(beta, 4),
        "sharpe": round(sharpe, 4),
        "sortino": round(sortino, 4),
        "calmar": round(calmar, 4),
        "max_dd": round(sm.max_drawdown, 6),
        "win_rate": round(win_rate, 4),
        "payoff_ratio": round(payoff, 4) if payoff is not None else None,
        "profit_factor": round(profit_factor, 4) if profit_factor is not None else None,
        "turnover": round(turnover, 4),
        "exposure": round(exposure, 6),
        "cash_ratio": cash_ratio,
        "friction_drag": round(friction_drag, 6),
        "friction_amount": round(friction_amt, 2),
    }
