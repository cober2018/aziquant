"""结果页要写明的事：哪些成交限制是估算的、哪些没判断，以及本金不够开一手。只陈述事实。"""
from __future__ import annotations

import math

from .engine import Market, Result, day_of


def cash_note(res: Result, market: Market) -> str | None:
    """有单子因为钱不够没成交时，写明一手约需多少、本金要调到多少。"""
    short = [t for t in res.trades if t.need_cash > 0]
    if not short:
        return None
    worst = max(short, key=lambda t: t.need_cash)
    wan = math.ceil(worst.need_cash / 10_000)
    spec = market.specs[worst.code]
    one = math.ceil(worst.price * spec.multiplier * spec.lot / 10_000)
    least = f"{spec.board}一次至少买 {spec.lot} 股，" if spec.board else "一手"
    return (f"有 {len(short)} 次因为钱不够一手没成交。{market.names.get(worst.code, worst.code)} {least}约需 {one} 万，"
            f"请把本金调到 {wan} 万以上")


ORDER_SIZE = ("股票的申报数量按 2026-07-06 起施行的交易规则算，历史上略有不同。"
              "没有判断单笔数量上限（科创板限价单 10 万股、创业板 30 万股、其他 100 万股），实际超过时要拆成几笔")


def script_notes(res: Result, unmarked: int = 0) -> list[str]:
    """写 Python 的结果要写明的事。unmarked：多少个交易日没有退市整理期标记。"""
    out = []
    exdiv = sum(t.status == "adjust" and t.reason.startswith("除权") for t in res.trades)
    if exdiv:
        out.append(f"持有期间有 {exdiv} 次除权：分红和送股都折成股数，没有扣红利税")
    gone = [t for t in res.trades if t.status == "delisted"]
    if gone:
        out.append(f"有 {len(gone)} 次手里的股票退市了，按最后一个收盘价折成现金，一共 {sum(t.amount for t in gone):,.0f} 元。"
                   "实际能不能按这个价卖掉说不准。因为合并、换股退市的，按最后收盘价算更接近；因为面值太低等原因退市的，可能卖不到这个价")
    if unmarked:
        out.append("这份数据没有退市整理期标记，选股时去不掉正在退市的股票" if unmarked >= len(res.equity) else
                   f"有 {unmarked} 个交易日的数据没有退市整理期标记，那些天选股时去不掉正在退市的股票")
    return out


def notes(res: Result, market: Market) -> list[str]:
    out = []
    first = cash_note(res, market)
    if first:
        out.append(first)
    out += market.warnings
    out += script_notes(res)
    if market.period != "1d":
        out.append("分钟线：信号在这一分钟收盘后发出，下一分钟开盘成交；下一分钟没有人成交时，单子作废")
    for code, spec in market.specs.items():
        if spec.kind == "stock":
            out.append(ORDER_SIZE)
            days = {day_of(t) for t, b in market.bars[code].items()
                    if day_of(res.start) <= day_of(t) <= day_of(res.end) and not b.suspended
                    and (b.up_limit is None or b.down_limit is None)}
            if days:
                out.append(f"有 {len(days)} 个交易日的数据没有涨跌停价（{min(days)} 到 {max(days)} 之间），"
                           "这些天未判断涨跌停成交限制")
        elif spec.kind == "etf":
            out.append("ETF 未判断涨跌停成交限制")
        elif spec.kind == "cb":
            out.append("可转债的涨跌停价是按规则估算的：2022-08-01 起按昨收上下 20%，上市首日 +57.3% / -43.3%；"
                       "2022-08-01 以前未判断")
        elif spec.kind == "future":
            out.append(f"期指的涨跌停价是估算的：按昨结算价上下 10%，没有处理最后交易日的特殊幅度；"
                       f"保证金按 {spec.margin * 100:g}% 估算")
        elif spec.kind == "index":
            out.append("指数不能直接买卖，这里当成 1 份一手的练习标的，未判断涨跌停成交限制")
    return out
