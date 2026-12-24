"""从数据库读出一只标的的日线，变成引擎用的 Market。

认得的品种和表：
- 股票：daily（不复权价、涨跌停价、复权因子），停牌看 suspend 表和当天有没有行情；
- ETF：fund_daily 加 adj_factor；包里没有涨跌停价，不判断涨跌停；
- 可转债：cb_daily。2022-08-01 起按昨收 ±20% 算涨跌停，上市首日 +57.3% / -43.3%；之前不判断；
- 股指期货主力连续：main_continuous_daily。涨跌停按昨结算 ±10%；换月按两份合约昨结算价的差
  往后累加成 offset，只用已经发生的换月；
- 指数：index_daily，当成 1 份一手的练习标的，不判断涨跌停。
"""
from __future__ import annotations

from datetime import date

from . import rules
from .engine import Bar, Market

FUTURE_MULT = {"IF": 300.0, "IH": 300.0, "IC": 200.0, "IM": 200.0}
CB_LIMIT_FROM = date(2022, 8, 1)


def _has(con, table: str) -> bool:
    return bool(con.execute("SELECT count(*) FROM information_schema.tables WHERE table_name = ?",
                            [table]).fetchone()[0])


def _has_code(con, table: str, code: str) -> bool:
    return _has(con, table) and bool(con.execute(f'SELECT 1 FROM "{table}" WHERE ts_code = ? LIMIT 1',
                                                 [code]).fetchone())


def kind_of(con, code: str) -> str:
    for table, kind in (("daily", "stock"), ("fund_daily", "etf"), ("cb_daily", "cb"),
                        ("main_continuous_daily", "future"), ("index_daily", "index")):
        if _has_code(con, table, code):
            return kind
    raise KeyError(f"数据库里没有 {code} 的日线")


def _calendar(con, lo: date, hi: date, fallback: list[date]) -> list[date]:
    if _has(con, "trade_calendar"):
        cal = [r[0] for r in con.execute(
            "SELECT trade_date FROM trade_calendar WHERE trade_date BETWEEN ? AND ? ORDER BY 1", [lo, hi]).fetchall()]
        if cal:
            return cal
    return sorted(set(fallback))


def _round(x: float, tick: float) -> float:
    return round(round(x / tick) * tick, 6)


def load(con, code: str, end: date | None = None) -> Market:
    """读一只标的的全部历史（到 end 为止）。早于回测开始日的历史也读进来，给均线预热用。"""
    kind = kind_of(con, code)
    cond = " AND trade_date <= ?" if end else ""
    args = [code] + ([end] if end else [])
    bars: dict[date, Bar] = {}
    if kind == "stock":
        has_adj = "adj_factor" in [r[0] for r in con.execute("DESCRIBE daily").fetchall()]
        fac = "adj_factor" if has_adj else "1.0"
        rows = con.execute(f"""SELECT trade_date, open, high, low, close, {fac}, up_limit, down_limit, vol
            FROM daily WHERE ts_code = ?{cond} ORDER BY trade_date""", args).fetchall()
        full_stop = set()
        if _has(con, "suspend"):
            full_stop = {r[0] for r in con.execute(
                "SELECT trade_date FROM suspend WHERE ts_code = ? AND suspend_type = 'S' AND suspend_timing IS NULL",
                [code]).fetchall()}
        for d, o, h, l, c, f, up, dn, vol in rows:
            bars[d] = Bar(o, h, l, c, factor=f or 1.0, up_limit=up, down_limit=dn,
                          suspended=(d in full_stop) or not vol)
        spec = rules.STOCK
    elif kind == "etf":
        fac = "coalesce(a.adj_factor, 1.0)" if _has(con, "adj_factor") else "1.0"
        join = "LEFT JOIN adj_factor a USING (ts_code, trade_date)" if _has(con, "adj_factor") else ""
        rows = con.execute(f"""SELECT trade_date, open, high, low, close, {fac}, vol FROM fund_daily f {join}
            WHERE ts_code = ?{cond} ORDER BY trade_date""", args).fetchall()
        for d, o, h, l, c, f, vol in rows:
            bars[d] = Bar(o, h, l, c, factor=f, suspended=not vol)
        spec = rules.ETF
    elif kind == "cb":
        rows = con.execute(f"""SELECT trade_date, open, high, low, close, pre_close, vol FROM cb_daily
            WHERE ts_code = ?{cond} ORDER BY trade_date""", args).fetchall()
        for i, (d, o, h, l, c, pc, vol) in enumerate(rows):
            up = dn = None
            if d >= CB_LIMIT_FROM and pc:
                up, dn = (pc * 1.573, pc * 0.567) if i == 0 else (pc * 1.2, pc * 0.8)
                up, dn = _round(up, 0.001), _round(dn, 0.001)
            bars[d] = Bar(o, h, l, c, up_limit=up, down_limit=dn, suspended=not vol)
        spec = rules.CB
    elif kind == "future":
        rows = con.execute(f"""SELECT trade_date, open, high, low, close, settle, pre_settle, volume, mapped_symbol
            FROM main_continuous_daily WHERE ts_code = ?{cond} ORDER BY trade_date""", args).fetchall()
        offset, prev = 0.0, None
        for d, o, h, l, c, st, pst, vol, sym in rows:
            if prev is not None and sym != prev[1] and prev[0] is not None and pst is not None:
                offset += prev[0] - pst  # 旧合约昨结算 − 新合约昨结算
            up = dn = None
            if pst:
                up, dn = _round(pst * 1.1, 0.2), _round(pst * 0.9, 0.2)
            bars[d] = Bar(o, h, l, c, offset=offset, up_limit=up, down_limit=dn,
                          suspended=not vol, contract=sym)
            prev = (st, sym)
        mult = FUTURE_MULT.get(code, 0.0)
        if _has(con, "fut_basic"):
            r = con.execute("SELECT max(multiplier) FROM fut_basic WHERE fut_code = ? AND multiplier > 0",
                            [code]).fetchone()
            mult = r[0] or mult
        if not mult:
            raise KeyError(f"不知道 {code} 的合约乘数")
        spec = rules.future(mult)
    else:
        rows = con.execute(f"""SELECT trade_date, open, high, low, close FROM index_daily
            WHERE ts_code = ?{cond} ORDER BY trade_date""", args).fetchall()
        for d, o, h, l, c in rows:
            bars[d] = Bar(o, h, l, c)
        spec = rules.INDEX
    if not bars:
        raise KeyError(f"{code} 在这段时间里没有行情")
    days = sorted(bars)
    lo = days[0]
    hi = end or days[-1]
    cal = [d for d in _calendar(con, lo, hi, days) if d >= lo and d <= max(days)]
    return Market(cal, {code: bars}, {code: spec}, period="1d")
