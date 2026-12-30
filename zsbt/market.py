"""从数据库读出一只标的的日线或 1 分钟线，变成引擎用的 Market。

认得的品种和表：
- 股票：daily（不复权价、涨跌停价、复权因子），停牌看 suspend 表和当天有没有行情；
- ETF：fund_daily 加 adj_factor；包里没有涨跌停价，不判断涨跌停；
- 可转债：cb_daily。2022-08-01 起按昨收 ±20% 算涨跌停，上市首日 +57.3% / -43.3%；之前不判断；
- 股指期货主力连续：main_continuous_daily。涨跌停按昨结算 ±10%；换月按两份合约昨结算价的差
  往后累加成 offset，只用已经发生的换月；
- 指数：index_daily，当成 1 份一手的练习标的，不判断涨跌停。

1 分钟线（period="1m"）：
- 股票读 minute_1m，期货主力连续读 main_continuous_1m；复权因子、涨跌停价、换月从日线表按天取；
- 没有成交的那一分钟（成交量为 0）只用来算均线，不能成交；
- 停牌日包里不出行，在那天 09:31 放一根空的，挂着的单子就按「停牌」作废，和日线一致。
"""
from __future__ import annotations

from bisect import bisect_right
from datetime import date, datetime, time, timedelta

from . import rules
from .engine import Bar, Market, T, day_of

FUTURE_MULT = {"IF": 300.0, "IH": 300.0, "IC": 200.0, "IM": 200.0}
CB_LIMIT_FROM = date(2022, 8, 1)
MINUTE_WARMUP = timedelta(days=60)  # 给了开始日时，多读这么多天给均线预热


def _has(con, table: str) -> bool:
    return bool(con.execute("SELECT count(*) FROM information_schema.tables WHERE table_name = ?",
                            [table]).fetchone()[0])


def _has_code(con, table: str, code: str) -> bool:
    return _has(con, table) and bool(con.execute(f'SELECT 1 FROM "{table}" WHERE ts_code = ? LIMIT 1',
                                                 [code]).fetchone())


def kind_of(con, code: str, period: str = "1d") -> str:
    if period in ("1m", "5m", "15m", "30m"):
        for table, kind in (("minute_1m", "stock"), ("etf_minute_1m", "etf"), ("main_continuous_1m", "future")):
            if _has_code(con, table, code):
                return kind
        raise KeyError(f"数据库里没有 {code} 的分钟线")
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


def _limits(con, table: str) -> str:
    """涨跌停价那两列。有的数据包没有，就当空的，结果页会写明没有拦。"""
    cols = {r[0] for r in con.execute(f"DESCRIBE {table}").fetchall()}
    return ", ".join(c if c in cols else f"NULL::DOUBLE {c}" for c in ("up_limit", "down_limit"))


def _round(x: float, tick: float) -> float:
    return round(round(x / tick) * tick, 6)


def _future_days(con, code: str, end: date | None = None) -> list[tuple]:
    """主力连续每天一行：(日期, 开, 高, 低, 收, 换月累计价差, 涨停, 跌停, 成交量, 合约)。"""
    cond, args = (" AND trade_date <= ?", [code, end]) if end else ("", [code])
    rows = con.execute(f"""SELECT trade_date, open, high, low, close, settle, pre_settle, volume, mapped_symbol
        FROM main_continuous_daily WHERE ts_code = ?{cond} ORDER BY trade_date""", args).fetchall()
    out, offset, prev = [], 0.0, None
    for d, o, h, l, c, st, pst, vol, sym in rows:
        if prev is not None and sym != prev[1] and prev[0] is not None and pst is not None:
            offset += prev[0] - pst  # 旧合约昨结算 − 新合约昨结算
        up = dn = None
        if pst:
            up, dn = _round(pst * 1.1, 0.2), _round(pst * 0.9, 0.2)
        out.append((d, o, h, l, c, offset, up, dn, vol, sym))
        prev = (st, sym)
    return out


def _future_spec(con, code: str) -> rules.Spec:
    mult = FUTURE_MULT.get(code, 0.0)
    if _has(con, "fut_basic"):
        r = con.execute("SELECT max(multiplier) FROM fut_basic WHERE fut_code = ? AND multiplier > 0",
                        [code]).fetchone()
        mult = r[0] or mult
    if not mult:
        raise KeyError(f"不知道 {code} 的合约乘数")
    return rules.future(mult)


def _stock_days(con, code: str) -> dict[date, tuple]:
    """股票每天的（复权因子, 涨停, 跌停）。因子先看 adj_factor 表，没有再看日线表。"""
    fac: dict[date, float] = {}
    lim: dict[date, tuple] = {}
    if _has_code(con, "daily", code):
        has_adj = "adj_factor" in [r[0] for r in con.execute("DESCRIBE daily").fetchall()]
        for d, f, up, dn in con.execute(f"""SELECT trade_date, {"adj_factor" if has_adj else "NULL"}, {_limits(con, "daily")}
                FROM daily WHERE ts_code = ?""", [code]).fetchall():
            lim[d] = (up, dn)
            if f:
                fac[d] = f
    if _has_code(con, "adj_factor", code):
        fac.update((d, f) for d, f in con.execute(
            "SELECT trade_date, adj_factor FROM adj_factor WHERE ts_code = ?", [code]).fetchall() if f)
    return {d: (fac.get(d), *lim.get(d, (None, None))) for d in fac.keys() | lim.keys()}


def _load_minute(con, code: str, start: date | None, end: T | None) -> Market:
    kind = kind_of(con, code, "1m")
    table = "minute_1m" if kind == "stock" else "main_continuous_1m"
    cond, args = "", [code]
    if start:
        cond += " AND bar_time >= ?"
        args.append(datetime.combine(day_of(start) - MINUTE_WARMUP, time()))
    if end:
        cond += " AND bar_time <= ?"
        args.append(end if isinstance(end, datetime) else datetime.combine(end, time.max))

    # 每天不变的东西：(复权因子, 换月价差, 涨停, 跌停, 合约)；这天没有就沿用前一天的因子和价差
    if kind == "stock":
        spec = rules.stock(code)
        facts = {d: (f, 0.0, up, dn, None) for d, (f, up, dn) in _stock_days(con, code).items()}
        lost = "没有复权因子，沿用前一天的；这些天如果除权，结果会不准"
    else:
        spec = _future_spec(con, code)
        facts = {r[0]: (1.0, r[5], r[6], r[7], r[9]) for r in _future_days(con, code)} \
            if _has(con, "main_continuous_daily") else {}
        lost = "没有期货日线，不知道有没有换月；这些天如果换月，结果会不准"
    known = sorted(d for d, f in facts.items() if f[0] is not None)

    def fact(d: date) -> tuple:
        f = facts.get(d)
        if f is not None and f[0] is not None:
            return f
        missing.append(d)
        up, dn = (f[2], f[3]) if f else (None, None)
        if not known:
            return 1.0, 0.0, up, dn, None
        b = facts[known[max(0, bisect_right(known, d) - 1)]]
        return b[0], b[1], up, dn, b[4]

    bars: dict[datetime, Bar] = {}
    missing: list[date] = []
    cur, f = None, None
    # 期货分钟价来自单精度数（3994.2 存成 3994.19995），取两位小数还原
    nd = "round({0}, 2)" if kind == "future" else "{0}"
    q = con.execute(f"""SELECT bar_time, {', '.join(nd.format(c) for c in ('open', 'high', 'low', 'close'))}, vol
        FROM {table} WHERE ts_code = ?{cond} ORDER BY bar_time""", args)
    while chunk := q.fetchmany(50_000):
        for t, o, h, l, c, vol in chunk:
            if t.date() != cur:
                cur = t.date()
                f = fact(cur)
            bars[t] = Bar(o, h, l, c, factor=f[0], offset=f[1], up_limit=f[2], down_limit=f[3],
                          no_trade=not vol, contract=f[4])
    if not bars:
        raise KeyError(f"{code} 在这段时间里没有分钟线")
    days = sorted({t.date() for t in bars})
    have = set(days)
    empty = [datetime.combine(d, time(9, 31)) for d in _calendar(con, days[0], days[-1], days) if d not in have]
    warn = [f"有 {len(missing)} 个交易日{lost}（{missing[0]} 到 {missing[-1]} 之间）"] if missing else []
    return Market(list(bars) + empty, {code: bars}, {code: spec}, period="1m", warnings=warn)


def renamed(con, only: str | None = None) -> dict[str, str]:
    """换过代码的公司：旧代码 → 新代码。only：只看这一只，快一些。

    新代码下面有从头到尾的行情，所以换代码那天前后，持仓、成本和挂的单都不会断。
    先看数据包里的换代码记录，没有才用 rules.RENAMED。旧的数据包里旧代码还有一份重复的行情，不能当成两只，也不是退市。
    重复的认法：旧代码最后一个有成交的日子，另一只的收盘价、成交量、成交额都和它一样，而且之后还有行情。
    """
    if not _has(con, "daily"):
        return {}
    told = dict(con.execute("SELECT old_code, new_code FROM code_change").fetchall()) if _has(con, "code_change") else rules.RENAMED
    out = {a: b for a, b in told.items() if only in (None, a)}
    for a, b in out.items():
        seen = {a}
        while b in told and b not in seen:  # 换过不止一次的，一直找到现在的代码
            seen.add(b)
            b = told[b]
        out[a] = b
    have = {r[0] for r in con.execute("SELECT DISTINCT ts_code FROM daily WHERE ts_code IN (SELECT unnest($1::VARCHAR[]))",
                                      [list(out.values())]).fetchall()} if out else set()
    out = {a: b for a, b in out.items() if b in have and a != b}
    if out and only or not {"vol", "amount"} <= {r[0] for r in con.execute("DESCRIBE daily").fetchall()}:
        return out
    if only:
        a, b = con.execute("SELECT max(trade_date) FILTER (ts_code = ?), max(trade_date) FROM daily", [only]).fetchone()
        if a in (None, b):
            return out
    return out | dict(con.execute("""WITH e AS (SELECT ts_code, max(trade_date) FILTER (vol > 0) d FROM daily GROUP BY 1),
        o AS (SELECT t.* FROM daily t JOIN e ON e.ts_code = t.ts_code AND e.d = t.trade_date
              WHERE e.d < (SELECT max(d) FROM e) AND ($only IS NULL OR t.ts_code = $only))
        SELECT o.ts_code, n.ts_code FROM o JOIN daily n ON n.trade_date = o.trade_date AND n.close = o.close AND n.vol = o.vol
          AND n.amount = o.amount AND n.ts_code <> o.ts_code JOIN e ON e.ts_code = n.ts_code AND e.d > o.trade_date""",
        {"only": only}).fetchall())


def cut_off(con, pairs: dict[str, str]) -> dict[str, str]:
    """换过代码、但以前的行情还只在旧代码下面的（先导入旧包、换代码以后只补了新的几天）。接不起来，要重新导入。"""
    first = dict(con.execute("SELECT ts_code, min(trade_date) FROM daily WHERE ts_code IN (SELECT unnest($1::VARCHAR[])) GROUP BY 1",
                             [[*pairs, *pairs.values()]]).fetchall()) if pairs else {}
    return {a: b for a, b in pairs.items() if a in first and first[a] < first[b]}


CUT_OFF = "{0} 后来改成了 {1}，但换代码以前的行情还在旧代码下面，接不起来。请重新导入最新的 A股日线数据包"


def _resample_minutes(m: Market, code: str, step_min: int) -> Market:
    """将 1m K 线聚合为 5m / 15m / 30m K 线。"""
    src = m.bars[code]
    buckets: dict[datetime, list[tuple[datetime, Bar]]] = {}
    for t in sorted(m.times):
        b = src.get(t)
        if b is None:
            # 停牌占位时刻原样保留
            buckets[t] = []
            continue
        mins = t.hour * 60 + t.minute
        # 对齐到周期收盘时刻（如 09:31..09:35 -> 09:35）
        slot = ((mins - 1) // step_min + 1) * step_min
        bt = datetime.combine(t.date(), time(min(23, slot // 60), slot % 60))
        buckets.setdefault(bt, []).append((t, b))
    agg_bars: dict[datetime, Bar] = {}
    times_out: list[datetime] = []
    for bt in sorted(buckets):
        seq = buckets[bt]
        times_out.append(bt)
        if not seq:
            continue
        first_b, last_b = seq[0][1], seq[-1][1]
        traded = [b for _, b in seq if not b.no_trade]
        if traded:
            o, c = traded[0].open, traded[-1].close
            hi = max(b.high for b in traded)
            lo = min(b.low for b in traded)
            no_tr = False
        else:
            o, hi, lo, c, no_tr = first_b.open, max(b.high for b in (x[1] for x in seq)), min(b.low for b in (x[1] for x in seq)), last_b.close, True
        agg_bars[bt] = Bar(
            o, hi, lo, c,
            factor=last_b.factor, offset=last_b.offset,
            up_limit=last_b.up_limit, down_limit=last_b.down_limit,
            no_trade=no_tr, contract=last_b.contract,
        )
    return Market(times_out, {code: agg_bars}, m.specs, names=dict(m.names), period=f"{step_min}m", warnings=list(m.warnings))


def _strip_adj(m: Market) -> Market:
    """原始价（Raw）模式：将所有 Bar 的复权因子置为 1.0，不做除权折算。"""
    from dataclasses import replace
    raw_bars = {
        c: {t: replace(b, factor=1.0) for t, b in by_t.items()}
        for c, by_t in m.bars.items()
    }
    return Market(list(m.times), raw_bars, m.specs, names=dict(m.names), period=m.period, warnings=list(m.warnings))


def load(con, code: str, end: T | None = None, period: str = "1d", start: date | None = None, adj_mode: str = "hfq") -> Market:
    """读一只标的的历史（到 end 为止）。早于回测开始日的历史也读进来，给均线预热用。

    分钟线很大，给了 start 就只从 start 前 60 天读起；日线总是全读。
    """
    if period in ("1m", "5m", "15m", "30m"):
        m = _load_minute(con, code, start, end)
        if period != "1m":
            m = _resample_minutes(m, code, int(period[:-1]))
        return _strip_adj(m) if adj_mode == "raw" else m
    kind = kind_of(con, code)
    cond = " AND trade_date <= ?" if end else ""
    args = [code] + ([end] if end else [])
    bars: dict[date, Bar] = {}
    if kind == "stock":
        has_adj = "adj_factor" in [r[0] for r in con.execute("DESCRIBE daily").fetchall()]
        fac = "adj_factor" if has_adj else "1.0::DOUBLE"
        rows = con.execute(f"""SELECT trade_date, open, high, low, close, {fac}, {_limits(con, "daily")}, vol
            FROM daily WHERE ts_code = ?{cond} ORDER BY trade_date""", args).fetchall()
        full_stop = set()
        if _has(con, "suspend"):
            full_stop = {r[0] for r in con.execute(
                "SELECT trade_date FROM suspend WHERE ts_code = ? AND suspend_type = 'S' AND suspend_timing IS NULL",
                [code]).fetchall()}
        for d, o, h, l, c, f, up, dn, vol in rows:
            dd = day_of(d)
            bars[dd] = Bar(o, h, l, c, factor=float(f) if f is not None else 1.0, up_limit=up, down_limit=dn,
                           suspended=(dd in full_stop) or not vol)
        spec = rules.stock(code)
    elif kind == "etf":
        fac = "coalesce(a.adj_factor, 1.0::DOUBLE)" if _has(con, "adj_factor") else "1.0::DOUBLE"
        join = "LEFT JOIN adj_factor a USING (ts_code, trade_date)" if _has(con, "adj_factor") else ""
        rows = con.execute(f"""SELECT trade_date, open, high, low, close, {fac}, {_limits(con, "fund_daily")}, vol FROM fund_daily f {join}
            WHERE ts_code = ?{cond} ORDER BY trade_date""", args).fetchall()
        for d, o, h, l, c, f, up, dn, vol in rows:
            bars[day_of(d)] = Bar(o, h, l, c, factor=float(f) if f is not None else 1.0, up_limit=up, down_limit=dn, suspended=not vol)
        spec = rules.ETF
    elif kind == "cb":
        rows = con.execute(f"""SELECT trade_date, open, high, low, close, pre_close, vol FROM cb_daily
            WHERE ts_code = ?{cond} ORDER BY trade_date""", args).fetchall()
        for i, (d, o, h, l, c, pc, vol) in enumerate(rows):
            dd = day_of(d)
            up = dn = None
            if dd >= CB_LIMIT_FROM and pc:
                up, dn = (pc * 1.573, pc * 0.567) if i == 0 else (pc * 1.2, pc * 0.8)
                up, dn = _round(up, 0.001), _round(dn, 0.001)
            bars[dd] = Bar(o, h, l, c, up_limit=up, down_limit=dn, suspended=not vol)
        spec = rules.CB
    elif kind == "future":
        for d, o, h, l, c, offset, up, dn, vol, sym in _future_days(con, code, end):
            bars[day_of(d)] = Bar(o, h, l, c, offset=offset, up_limit=up, down_limit=dn,
                                  suspended=not vol, contract=sym)
        spec = _future_spec(con, code)
    else:
        rows = con.execute(f"""SELECT trade_date, open, high, low, close FROM index_daily
            WHERE ts_code = ?{cond} ORDER BY trade_date""", args).fetchall()
        for d, o, h, l, c in rows:
            bars[day_of(d)] = Bar(o, h, l, c)
        spec = rules.INDEX
    if not bars:
        raise KeyError(f"{code} 在这段时间里没有行情")
    days = sorted(bars)
    lo = days[0]
    hi = day_of(end) if end else days[-1]
    cal = [day_of(d) for d in _calendar(con, lo, hi, days)]
    cal = [d for d in cal if lo <= d <= max(days)]
    m = Market(cal, {code: bars}, {code: spec}, period="1d")
    return _strip_adj(m) if adj_mode == "raw" else m
