"""独立核对：不用引擎的任何代码，另算一遍，逐笔、逐日对比。

做法：
1. 直接用 SQL 从数据库读行情，自己算复权价、换月连续价、涨跌停、停牌；
2. 均线、穿越、网格格数也用 SQL 窗口函数算；两条均线差在十亿分之一以内算相等；
3. 用一段很短的循环按同样的 A 股规则成交（规则在本文件里重写一遍，不 import zsbt.rules）；
4. compare() 对比两边每一笔成交、每一笔没成交、每天的资金。

本模块只 import 标准库和 duckdb。另有 lookahead_probe()，用来查策略有没有偷看未来。
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date

TOL = 1e-9
EPS = 1e-9
CUT = date(2023, 8, 28)
CB_FROM = date(2022, 8, 1)
# 品种：一手、合约乘数、保证金、T+1、能否做空、印花税、最小变动价位
KIND = {
    "stock": (100, 1.0, None, 1, False, True, 0.01),
    "etf": (100, 1.0, None, 1, False, False, 0.001),
    "cb": (10, 1.0, None, 0, False, False, 0.001),
    "index": (1, 1.0, None, 1, False, False, 0.01),
}


def _least(kind, code):
    """股票一次至少买卖多少股、超过以后每次加几股（交易规则：上交所 3.3.8 和 6.7、深交所 3.3.8、北交所 3.3.8）。"""
    if kind == "stock" and code[-3:] == ".BJ":
        return 100, 1
    if kind == "stock" and code[-3:] == ".SH" and code[:3] in ("688", "689"):
        return 200, 1
    return (KIND[kind][0],) * 2 if kind in KIND else (1, 1)


def _whole(x, least, more):
    k = math.floor(x + EPS)
    return 0 if k < least else k - (k - least) % more


FUT_MULT = {"IF": 300.0, "IH": 300.0, "IC": 200.0, "IM": 200.0}
FUT_MARGIN, FUT_TICK = 0.12, 0.2
DEFAULT = {"stock": (0.00025, 5.0, 0.001), "etf": (0.00025, 5.0, 0.001), "cb": (0.0001, 1.0, 0.001),
           "index": (0.00025, 5.0, 0.001), "future": (0.000023, 0.0, 1.0)}


@dataclass
class Checked:
    fills: list[tuple]  # (日期, 方向, 数量, 价格)
    rejects: list[tuple]  # (日期, 方向)
    equity: list[tuple]  # (日期, 资金)


def _table(con, name):
    return bool(con.execute("SELECT count(*) FROM information_schema.tables WHERE table_name = ?", [name]).fetchone()[0])


def _kind(con, code):
    for t, k in (("daily", "stock"), ("fund_daily", "etf"), ("cb_daily", "cb"),
                 ("main_continuous_daily", "future"), ("index_daily", "index")):
        if _table(con, t) and con.execute(f"SELECT 1 FROM {t} WHERE ts_code = ? LIMIT 1", [code]).fetchone():
            return t, k
    raise KeyError(code)


def _limits(con, table):
    """涨停价、跌停价怎么取。有的数据包没有这两列，就是空的。"""
    cols = {r[0] for r in con.execute(f"DESCRIBE {table}").fetchall()}
    return [c if c in cols else "NULL::DOUBLE" for c in ("up_limit", "down_limit")]


def _bars_sql(con, code, kind, table):
    """一条 SQL 给出每天：开盘、收盘、复权（连续）收盘、涨跌停、能否成交、因子、换月累计价差。"""
    if kind == "stock":
        fac = "d.adj_factor" if "adj_factor" in [r[0] for r in con.execute("DESCRIBE daily").fetchall()] else "1.0"
        stop = ("EXISTS (SELECT 1 FROM suspend s WHERE s.ts_code = d.ts_code AND s.trade_date = d.trade_date "
                "AND s.suspend_type = 'S' AND s.suspend_timing IS NULL)") if _table(con, "suspend") else "FALSE"
        up, dn = _limits(con, "daily")
        src = f"""SELECT trade_date d, open o, close c, {fac} f, 0.0 g, {up} up, {dn} dn,
                  (coalesce(vol, 0) = 0 OR {stop}) stop FROM daily d WHERE ts_code = $code"""
    elif kind == "etf":
        j = "LEFT JOIN adj_factor a USING (ts_code, trade_date)" if _table(con, "adj_factor") else ""
        f = "coalesce(a.adj_factor, 1.0)" if j else "1.0"
        up, dn = _limits(con, "fund_daily")
        src = f"""SELECT trade_date d, open o, close c, {f} f, 0.0 g, {up} up, {dn} dn,
                  coalesce(vol, 0) = 0 stop FROM fund_daily {j} WHERE ts_code = $code"""
    elif kind == "cb":
        src = f"""SELECT trade_date d, open o, close c, 1.0 f, 0.0 g,
                  CASE WHEN trade_date >= DATE '{CB_FROM}' AND pre_close IS NOT NULL AND pre_close <> 0 THEN
                    round(round(pre_close * CASE WHEN row_number() OVER w = 1 THEN 1.573 ELSE 1.2 END / 0.001) * 0.001, 6) END up,
                  CASE WHEN trade_date >= DATE '{CB_FROM}' AND pre_close IS NOT NULL AND pre_close <> 0 THEN
                    round(round(pre_close * CASE WHEN row_number() OVER w = 1 THEN 0.567 ELSE 0.8 END / 0.001) * 0.001, 6) END dn,
                  coalesce(vol, 0) = 0 stop FROM cb_daily WHERE ts_code = $code WINDOW w AS (ORDER BY trade_date)"""
    elif kind == "future":
        src = """SELECT d, o, c, 1.0 f,
                   sum(coalesce(gap, 0)) OVER (ORDER BY d ROWS UNBOUNDED PRECEDING) g, up, dn, stop, sym FROM (
                 SELECT trade_date d, open o, close c, mapped_symbol sym,
                   CASE WHEN lag(mapped_symbol) OVER w <> mapped_symbol AND lag(settle) OVER w IS NOT NULL AND pre_settle IS NOT NULL
                        THEN lag(settle) OVER w - pre_settle END gap,
                   CASE WHEN pre_settle <> 0 THEN round(round(pre_settle * 1.1 / 0.2) * 0.2, 6) END up,
                   CASE WHEN pre_settle <> 0 THEN round(round(pre_settle * 0.9 / 0.2) * 0.2, 6) END dn,
                   coalesce(volume, 0) = 0 stop
                 FROM main_continuous_daily WHERE ts_code = $code WINDOW w AS (ORDER BY trade_date))"""
    else:
        src = """SELECT trade_date d, open o, close c, 1.0 f, 0.0 g, NULL::DOUBLE up, NULL::DOUBLE dn, FALSE stop
                 FROM index_daily WHERE ts_code = $code"""
    if kind != "future":
        src = f"SELECT *, NULL::VARCHAR sym FROM ({src})"
    return f"SELECT *, FALSE nt FROM ({src})"


def _minute_sql(con, kind):
    """分钟版：价格来自分钟表，因子、涨跌停、换月价差按天从日线表接过来；缺的日子沿用前一天的因子和价差。"""
    if kind == "future":
        table, px = "main_continuous_1m", "round(m.{0}, 2)"
        facts = (f"SELECT d, 1.0 f, g, up, dn, sym FROM ({_bars_sql(con, None, kind, None)})"
                 if _table(con, "main_continuous_daily") else None)
    else:
        table, px = "minute_1m", "m.{0}"
        parts = []
        if _table(con, "daily"):
            f = "adj_factor" if "adj_factor" in [r[0] for r in con.execute("DESCRIBE daily").fetchall()] else "NULL"
            up, dn = _limits(con, "daily")
            parts.append(f"SELECT trade_date d, {f}::DOUBLE f1, NULL::DOUBLE f2, {up} up, {dn} dn FROM daily WHERE ts_code = $code")
        if _table(con, "adj_factor"):
            parts.append("SELECT trade_date d, NULL::DOUBLE f1, adj_factor f2, NULL::DOUBLE up, NULL::DOUBLE dn FROM adj_factor WHERE ts_code = $code")
        facts = ("SELECT d, coalesce(max(f2), max(f1)) f, 0.0 g, max(up) up, max(dn) dn, NULL::VARCHAR sym FROM ("
                 + " UNION ALL ".join(parts) + ") GROUP BY d") if parts else None
    facts = facts or "SELECT NULL::DATE d, NULL::DOUBLE f, NULL::DOUBLE g, NULL::DOUBLE up, NULL::DOUBLE dn, NULL::VARCHAR sym WHERE FALSE"
    return f"""WITH facts AS ({facts}),
        alldays AS (SELECT d FROM facts UNION SELECT bar_time::DATE FROM {table} WHERE ts_code = $code),
        filled AS (SELECT d, up, dn,
              coalesce(last_value(f IGNORE NULLS) OVER up_to, first_value(f IGNORE NULLS) OVER ever, 1.0) f,
              coalesce(last_value(CASE WHEN f IS NOT NULL THEN g END IGNORE NULLS) OVER up_to,
                       first_value(CASE WHEN f IS NOT NULL THEN g END IGNORE NULLS) OVER ever, 0.0) g, sym
            FROM alldays LEFT JOIN facts USING (d)
            WINDOW up_to AS (ORDER BY d ROWS UNBOUNDED PRECEDING),
                   ever AS (ORDER BY d ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING))
        SELECT m.bar_time d, {px.format('open')} o, {px.format('close')} c, x.f, x.g, x.up, x.dn, FALSE stop, x.sym,
               coalesce(m.vol, 0) = 0 nt
        FROM {table} m JOIN filled x ON x.d = m.bar_time::DATE WHERE m.ts_code = $code"""


def _series(con, code, template, params, period="1d", start=None, end=None):
    if period == "1m":
        kind = next(k for t, k in (("minute_1m", "stock"), ("main_continuous_1m", "future"))
                    if _table(con, t) and con.execute(f"SELECT 1 FROM {t} WHERE ts_code = ? LIMIT 1", [code]).fetchone())
        src = _minute_sql(con, kind)
        cal = "SELECT d FROM b"
        if _table(con, "trade_calendar"):  # 停牌日没有分钟行，在 09:31 补一根空的
            cal += (" UNION ALL SELECT trade_date + INTERVAL '9 hours 31 minutes' FROM trade_calendar"
                    " WHERE trade_date NOT IN (SELECT DISTINCT d::DATE FROM b)")
    else:
        table, kind = _kind(con, code)
        src = _bars_sql(con, code, kind, table)
        cal = ("SELECT trade_date d FROM trade_calendar" if _table(con, "trade_calendar")
               else "SELECT DISTINCT d FROM b")
    if template == "ma_cross":
        s, l = int(params.get("short", 5)), int(params.get("long", 20))
        w = max(s, l)
        sig_cte = f"""
        ind AS (SELECT d, adj, row_number() OVER w rn,
                  avg(adj) OVER (ORDER BY d ROWS BETWEEN {s - 1} PRECEDING AND CURRENT ROW) ms,
                  avg(adj) OVER (ORDER BY d ROWS BETWEEN {l - 1} PRECEDING AND CURRENT ROW) ml
                FROM live WINDOW w AS (ORDER BY d)),
        gaps AS (SELECT d, adj, rn,
                   CASE WHEN abs(ms - ml) <= 1e-9 * greatest(abs(ms), abs(ml), 1.0) THEN 0.0 ELSE ms - ml END g FROM ind),
        sig AS (SELECT d, adj,
                  CASE WHEN rn >= {w + 1} AND lag(g) OVER (ORDER BY d) <= 0 AND g > 0 THEN 1
                       WHEN rn >= {w + 1} AND lag(g) OVER (ORDER BY d) >= 0 AND g < 0 THEN -1 ELSE 0 END xsig FROM gaps)"""
    elif template == "donchian":
        bd, sd = int(params.get("buy_days", 20)), int(params.get("sell_days", 10))
        w = max(bd, sd)
        sig_cte = f"""
        ind AS (SELECT d, adj, row_number() OVER (ORDER BY d) rn,
                  max(adj) OVER (ORDER BY d ROWS BETWEEN {bd} PRECEDING AND 1 PRECEDING) hi,
                  min(adj) OVER (ORDER BY d ROWS BETWEEN {sd} PRECEDING AND 1 PRECEDING) lo
                FROM live),
        sig AS (SELECT d, adj,
                  CASE WHEN rn >= {w + 1} AND adj - hi > 1e-9 * greatest(abs(adj), abs(hi), 1.0) THEN 1
                       WHEN rn >= {w + 1} AND lo - adj > 1e-9 * greatest(abs(adj), abs(lo), 1.0) THEN -1 ELSE 0 END xsig FROM ind)"""
    elif template == "price_ma":
        n = int(params.get("days", 20))
        sig_cte = f"""
        ind AS (SELECT d, adj, row_number() OVER (ORDER BY d) rn,
                  avg(adj) OVER (ORDER BY d ROWS BETWEEN {n - 1} PRECEDING AND CURRENT ROW) ma FROM live),
        sig AS (SELECT d, adj,
                  CASE WHEN rn >= {n} AND adj - ma > 1e-9 * greatest(abs(adj), abs(ma), 1.0) THEN 1
                       WHEN rn >= {n} AND ma - adj > 1e-9 * greatest(abs(adj), abs(ma), 1.0) THEN -1 ELSE 0 END xsig FROM ind)"""
    elif template == "rsi":
        n, lo, hi = int(params.get("days", 14)), float(params.get("low", 30)), float(params.get("high", 70))
        sig_cte = f"""
        chg AS (SELECT d, adj, row_number() OVER (ORDER BY d) rn, adj - lag(adj) OVER (ORDER BY d) diff FROM live),
        ind AS (SELECT d, adj, rn,
                  avg(CASE WHEN diff > 0 THEN diff ELSE 0.0 END) OVER (ORDER BY d ROWS BETWEEN {n - 1} PRECEDING AND CURRENT ROW) up,
                  avg(CASE WHEN diff < 0 THEN -diff ELSE 0.0 END) OVER (ORDER BY d ROWS BETWEEN {n - 1} PRECEDING AND CURRENT ROW) dn FROM chg),
        val AS (SELECT d, adj, rn, CASE WHEN up + dn <= 1e-12 THEN 50.0 ELSE 100.0 * up / (up + dn) END r FROM ind),
        sig AS (SELECT d, adj,
                  CASE WHEN {lo} < {hi} AND rn >= {n + 1} AND {lo} - r > 1e-9 * greatest(abs(r), abs({lo}), 1.0) THEN 1
                       WHEN {lo} < {hi} AND rn >= {n + 1} AND r - {hi} > 1e-9 * greatest(abs(r), abs({hi}), 1.0) THEN -1 ELSE 0 END xsig FROM val)"""
    elif template == "boll":
        n, k = int(params.get("days", 20)), float(params.get("width", 2))
        sig_cte = f"""
        ind AS (SELECT d, adj, row_number() OVER (ORDER BY d) rn,
                  avg(adj) OVER (ORDER BY d ROWS BETWEEN {n - 1} PRECEDING AND CURRENT ROW) ma,
                  stddev_pop(adj) OVER (ORDER BY d ROWS BETWEEN {n - 1} PRECEDING AND CURRENT ROW) sd FROM live),
        sig AS (SELECT d, adj,
                  CASE WHEN rn >= {n} AND sd > 1e-12 AND (ma - {k} * sd) - adj > 1e-9 * greatest(abs(adj), abs(ma - {k} * sd), 1.0) THEN 1
                       WHEN rn >= {n} AND sd > 1e-12 AND adj - (ma + {k} * sd) > 1e-9 * greatest(abs(adj), abs(ma + {k} * sd), 1.0) THEN -1 ELSE 0 END xsig FROM ind)"""
    elif template == "momentum":
        n, u, dn = int(params.get("days", 20)), float(params.get("up", 5)), float(params.get("down", 5))
        sig_cte = f"""
        ind AS (SELECT d, adj, row_number() OVER (ORDER BY d) rn, lag(adj, {n}) OVER (ORDER BY d) prev FROM live),
        val AS (SELECT d, adj, rn, prev, CASE WHEN prev > 0 THEN (adj / prev - 1.0) * 100.0 END ret FROM ind),
        sig AS (SELECT d, adj,
                  CASE WHEN rn >= {n + 1} AND prev > 0 AND ret - {u} > 1e-9 * greatest(abs(ret), abs({u}), 1.0) THEN 1
                       WHEN rn >= {n + 1} AND prev > 0 AND (-{dn}) - ret > 1e-9 * greatest(abs(ret), abs({dn}), 1.0) THEN -1 ELSE 0 END xsig FROM val)"""
    elif template == "streak":
        dd, ud = int(params.get("down_days", 3)), int(params.get("up_days", 3))
        w = max(dd, ud)
        sig_cte = f"""
        chg AS (SELECT d, adj, row_number() OVER (ORDER BY d) rn, lag(adj) OVER (ORDER BY d) prev FROM live),
        dir AS (SELECT d, adj, rn,
                  CASE WHEN prev IS NULL OR abs(adj - prev) <= 1e-9 * greatest(abs(adj), abs(prev), 1.0) THEN 0
                       WHEN adj > prev THEN 1 ELSE -1 END sgn FROM chg),
        ind AS (SELECT d, adj, rn,
                  sum(CASE WHEN sgn = -1 THEN 1 ELSE 0 END) OVER (ORDER BY d ROWS BETWEEN {dd - 1} PRECEDING AND CURRENT ROW) dc,
                  sum(CASE WHEN sgn = 1 THEN 1 ELSE 0 END) OVER (ORDER BY d ROWS BETWEEN {ud - 1} PRECEDING AND CURRENT ROW) uc FROM dir),
        sig AS (SELECT d, adj,
                  CASE WHEN rn >= {w + 1} AND dc = {dd} THEN 1
                       WHEN rn >= {w + 1} AND uc = {ud} THEN -1 ELSE 0 END xsig FROM ind)"""
    else:
        sig_cte = "sig AS (SELECT d, adj, 0 xsig FROM live)"
    sql = f"""
    WITH b AS ({src}),
    span AS (SELECT min(d) lo, max(d) hi FROM b),
    cal AS (SELECT c.d FROM ({cal}) c, span WHERE c.d BETWEEN span.lo AND span.hi),
    live AS (SELECT d, c * f + g adj FROM b WHERE NOT stop),
    {sig_cte}
    SELECT cal.d, b.o, b.c, b.f, b.g, b.up, b.dn, coalesce(b.stop, TRUE) stop, b.sym, sig.adj,
           coalesce(sig.xsig, 0) xsig, coalesce(b.nt, FALSE)
    FROM cal LEFT JOIN b USING (d) LEFT JOIN sig USING (d)
    WHERE ($lo::DATE IS NULL OR cal.d::DATE >= $lo::DATE) AND ($hi::DATE IS NULL OR cal.d::DATE <= $hi::DATE)
    ORDER BY cal.d"""
    rows = con.execute(sql, {"code": code, "lo": start, "hi": end}).fetchall()
    if kind == "future":
        mult = FUT_MULT.get(code, 0.0)
        if _table(con, "fut_basic"):
            r = con.execute("SELECT max(multiplier) FROM fut_basic WHERE fut_code = ? AND multiplier > 0", [code]).fetchone()
            mult = r[0] or mult
        spec = (1, mult, FUT_MARGIN, 0, True, False, FUT_TICK)
    else:
        spec = KIND[kind]
    return kind, spec, rows


def _fee(x, rate, mn, k):
    return round(max(x * rate * k, mn * k), 2)


def verify(con, code: str, template: str, params: dict, cash: float | None = None,
           costs: tuple | None = None, scale: float = 1.0,
           start: date | None = None, end: date | None = None, lots: int = 1,
           period: str = "1d") -> Checked:
    kind, (lot, mult, margin, tplus, can_short, stamp, tick), rows = _series(con, code, template, params, period, start, end)
    lot, more = _least(kind, code)
    rate, mn, slip = costs or DEFAULT[kind]
    if cash is None:
        cash = 2_000_000.0 if kind == "future" else 1_000_000.0
    fills, rejects, equity = [], [], []
    qty = avg = 0.0
    opened_i = None
    bought = (None, 0.0)
    fac = off = None
    last_close = None
    pending = []
    # 策略状态
    direction = params.get("direction", "long")
    cap = int(params.get("max_days", 0)) if template == "ma_cross" else 0
    step, units = float(params.get("step", 3)) / 100, int(params.get("units", 10))
    every, times = int(params.get("every", 20)), int(params.get("times", 12))
    unit_value = cash / units if template == "grid" else (cash / times if template == "dca" else 0.0)
    base, held, after_sell, seen = None, 0, 0, 0
    if template == "buy_hold":
        pending.append(("buy", None, None))

    def value(px):
        if abs(qty) <= EPS or px is None:
            return cash_, 0.0
        if margin is None:
            return cash_ + qty * px, 0.0
        return cash_ + qty * (px - avg) * mult, abs(qty) * px * mult * margin

    cash_ = float(cash)
    for i, (d, o, c, f, g, up, dn, stop, sym, adj, cross, nt) in enumerate(rows):
        day = d.date() if period == "1m" else d
        live = not stop and o is not None
        # 除权、换月
        if live and abs(qty) > EPS:
            if fac is not None and abs(f - fac) > EPS * max(1.0, fac):
                qty *= f / fac
                avg /= f / fac
                pending = [(a, v, None if w is None else w * f / fac) for a, v, w in pending]
            if off is not None and abs(g - off) > EPS:
                gap = g - off
                avg -= gap
                cash_ -= _fee(abs(qty) * (o - gap) * mult, rate, mn, scale) + _fee(abs(qty) * o * mult, rate, mn, scale)
            fac, off = f, g
        # 成交：先平后开
        todo, pending = pending, []
        todo.sort(key=lambda x: not ((x[0] == "sell" and qty > EPS) or (x[0] == "buy" and qty < -EPS)))
        for side, val, want in todo:
            if not live or nt:
                rejects.append((d, side)); continue
            if side == "buy" and up is not None and o >= up - EPS:
                rejects.append((d, side)); continue
            if side == "sell" and dn is not None and o <= dn + EPS:
                rejects.append((d, side)); continue
            delta = slip * scale * (tick if margin is not None else o)
            px = o + delta if side == "buy" else o - delta
            if up is not None:
                px = min(px, up)
            if dn is not None:
                px = max(px, dn)
            closing = (side == "sell" and qty > EPS) or (side == "buy" and qty < -EPS)
            if closing:
                h = abs(qty)
                sellable = h - bought[1] if side == "sell" and tplus == 1 and bought[0] == day else h
                w_ = h if want is None else min(want, h)
                n = w_ if w_ >= h - EPS else _whole(w_, lot, more)
                n = min(n, sellable)
                if n <= EPS:
                    rejects.append((d, side)); continue
                amt = n * px * mult
                fee = _fee(amt, rate, mn, scale)
                tax = round(amt * ((0.001 if day < CUT else 0.0005) if stamp and side == "sell" else 0.0) * scale, 2)
                sgn = 1 if qty > 0 else -1
                cash_ += (amt if margin is None else sgn * n * (px - avg) * mult) - fee - tax
                qty -= sgn * n
                if abs(qty) <= EPS:
                    qty, avg, opened_i = 0.0, 0.0, None
                fills.append((d, side, n, px))
                if template == "grid":
                    held = after_sell
                continue
            if side == "sell" and not can_short:
                rejects.append((d, side)); continue
            eq, used = value(o)
            unit = px * mult * lot
            budget = (cash_ if val is None else min(val, cash_)) if margin is None else (eq if val is None else val)
            n = _whole(budget / unit * lot, lot, more)
            if margin is not None and val is None:
                n = min(n, lots)  # 期货没写金额时最多开 lots 手

            def fits(k):
                amt = k * px * mult
                fee = _fee(amt, rate, mn, scale)
                return amt + fee <= cash_ + EPS if margin is None else used + amt * margin + fee <= eq + EPS

            while n > 0 and not fits(n):
                n = _whole(n - more, lot, more)
            if n <= 0:
                rejects.append((d, side)); continue
            amt = n * px * mult
            cash_ -= (amt if margin is None else 0.0) + _fee(amt, rate, mn, scale)
            sgn = 1 if side == "buy" else -1
            nq = qty + sgn * n
            avg = (abs(qty) * avg + n * px) / abs(nq)
            if abs(qty) <= EPS:
                opened_i = i
            qty = nq
            if sgn > 0:
                bought = (day, (bought[1] if bought[0] == day else 0.0) + n)
            fac, off = f, g
            fills.append((d, side, n, px))
            if template in ("grid", "dca"):
                held += 1
        # 收盘后出信号
        if live and template == "ma_cross":
            expired = abs(qty) > EPS and cap > 0 and opened_i is not None and i - opened_i >= cap
            if direction == "short":
                if qty == 0 and cross == -1:
                    pending.append(("sell", None, None))
                elif qty < 0 and (cross == 1 or expired):
                    pending.append(("buy", None, None))
            else:
                if qty == 0 and cross == 1:
                    pending.append(("buy", None, None))
                elif qty > 0 and (cross == -1 or expired):
                    pending.append(("sell", None, None))
        elif live and template in ("donchian", "price_ma", "rsi", "boll", "momentum", "streak"):
            if qty == 0 and cross == 1:
                pending.append(("buy", None, None))
            elif qty > 0 and cross == -1:
                pending.append(("sell", None, None))
        elif live and template == "dca":
            if every > 0 and times > 0 and seen % every == 0 and held < times:
                pending.append(("buy", unit_value, None))
            seen += 1
        elif live and template == "grid":
            if base is None:
                base = adj
            elif step > 0 and units > 0:
                k = math.floor(math.log(base / adj) / math.log(1 + step) + 1e-12)
                target = min(max(k, 0), units)
                if target > held:
                    pending.append(("buy", unit_value, None))
                elif target < held and qty > 0:
                    after_sell = target
                    pending.append(("sell", None, None if target == 0 else qty * (held - target) / held))
        if live:
            last_close = c
        equity.append((d, value(last_close)[0]))
    return Checked(fills, rejects, equity)


def compare(result, checked: Checked, tol: float = TOL) -> list[str]:
    """对比引擎结果和独立核对结果。返回不一致的地方，空列表表示完全一致。"""
    diffs = []
    ef = [(t.t, t.side, t.qty, t.price) for t in result.trades if t.status == "filled"]
    er = [(t.t, t.side) for t in result.trades if t.status == "rejected"]
    if len(ef) != len(checked.fills):
        diffs.append(f"成交笔数不一样：引擎 {len(ef)} 笔，核对 {len(checked.fills)} 笔")
    for a, b in zip(ef, checked.fills):
        if a[:2] != b[:2] or abs(a[2] - b[2]) > tol * max(1, abs(b[2])) or abs(a[3] - b[3]) > tol * max(1, abs(b[3])):
            diffs.append(f"成交不一样：引擎 {a}，核对 {b}")
            break
    if er != checked.rejects:
        diffs.append(f"没成交的单不一样：引擎 {len(er)} 笔，核对 {len(checked.rejects)} 笔")
    if len(result.equity) != len(checked.equity):
        diffs.append(f"天数不一样：引擎 {len(result.equity)}，核对 {len(checked.equity)}")
    for (t1, v1), (t2, v2) in zip(result.equity, checked.equity):
        if t1 != t2 or abs(v1 - v2) > tol * max(1.0, abs(v2)):
            diffs.append(f"{t1} 的资金不一样：引擎 {v1:.6f}，核对 {v2:.6f}")
            break
    return diffs


def lookahead_probe(run, cuts=None, max_cuts: int = 40) -> list[str]:
    """查偷看未来：把行情截到某一天为止重跑，到那天为止发出的信号和成交应当和用全部行情时完全一样。

    run(cut) 返回只用到 cut 为止的行情跑出的结果（cut 为 None 表示全部）。
    不给 cuts 时，从全量结果里每个出信号的日子挑（最多 max_cuts 个）：偷看未来的策略，
    在它出信号的那天把后面的数据拿掉，信号就会变。
    """
    full = run(None)
    if cuts is None:
        days = sorted({t.signal_t for t in full.trades if t.signal_t is not None and t.status != "adjust"})
        step = max(1, len(days) // max_cuts)
        cuts = days[::step][:max_cuts]

    def view(res, cut):
        sig = [(t.signal_t, t.code, t.side, t.reason) for t in res.trades
               if t.signal_t is not None and t.signal_t <= cut and t.status != "adjust"]
        done = [(t.t, t.code, t.side, t.qty, t.price, t.status) for t in res.trades
                if t.t <= cut and t.status in ("filled", "rejected")]
        return sig, done

    bad = []
    for cut in cuts:
        if view(full, cut) != view(run(cut), cut):
            bad.append(f"截到 {cut} 重跑，到这天为止的信号或成交变了：说明用到了 {cut} 以后的数据")
    return bad


def check_ledger(con, trades, equity, cash: float, costs: dict | None = None, unsure: list[str] | None = None) -> list[str]:
    """核对写 Python 的账本。脚本怎么想的没法重算，但每一笔成交对不对、每天的钱对不对，可以用 SQL 重查。

    trades：(日期, 代码, 方向, 状态, 数量, 价格, 佣金, 印花税)，按发生顺序；equity：(日期, 资金)。
    costs：{品种: (买佣金率, 卖佣金率, 最低佣金, 滑点比例, 固定滑点, 印花税率或 None)}。返回发现的不一致，空的就是没发现错。
    unsure：给一个空列表，里面会写上核不了的（股票、ETF 当天没有涨跌停价），这些既不算对，也不算错。
    """
    costs = costs or {k: (r, r, m, s, 0.0, None) for k, (r, m, s) in DEFAULT.items() if k != "future"}
    codes = sorted({t[1] for t in trades})
    bad: list[str] = []
    bars: dict[tuple, tuple] = {}
    kind: dict[str, str] = {}
    for code in codes:
        table, kind[code] = _kind(con, code)
        for d, o, c, f, _, up, dn, stop, _, _ in con.execute(_bars_sql(con, code, kind[code], table), {"code": code}).fetchall():
            if not stop:
                bars[code, d] = (o, c, f or 1.0, up, dn)
    by_day: dict[date, list] = {}
    for t in trades:
        by_day.setdefault(t[0], []).append(t)
    money = cash
    qty: dict[str, float] = {}
    fac: dict[str, float] = {}
    last: dict[str, float] = {}
    for d, eq in equity:
        for code in list(qty):
            b = bars.get((code, d))
            if b:
                qty[code] *= b[2] / fac[code]
                fac[code] = b[2]
        fresh: dict[str, float] = {}
        for _, code, side, status, n, px, fee, tax in by_day.get(d, []):
            if status == "adjust":
                continue
            b, at = bars.get((code, d)), f"{d} {code}"
            if status == "delisted":
                if any(c == code and x >= d for c, x in bars) or abs(n - qty.get(code, 0.0)) > 1e-6 or px != last.get(code):
                    bad.append(f"{at} 退市折现金不对")
                money += n * px
                qty.pop(code, None)
                continue
            _, *_, tplus, _, stamp, _ = KIND[kind[code]]
            lot, more = _least(kind[code], code)
            rb, rs, mn, slip, slip_abs, fixed = costs[kind[code]]
            shut = b is None or (b[3] is not None and side == "buy" and b[0] >= b[3] - EPS) \
                or (b[4] is not None and side == "sell" and b[0] <= b[4] + EPS)
            blind = kind[code] in ("stock", "etf") and b is not None and (b[3] if side == "buy" else b[4]) is None
            if blind and unsure is not None:
                unsure.append(f"{at} 没有涨跌停价，核不了")
            if status != "filled":
                locked = side == "sell" and tplus and qty.get(code, 0) - fresh.get(code, 0) <= EPS
                poor = side == "buy" and b is not None and b[0] * lot * (1 + slip) + slip_abs * lot + mn > money - EPS
                small = side == "buy" and b is not None and n == 0
                if not (shut or locked or poor or small or blind):
                    bad.append(f"{at} 没成交，但查不出原因")
                continue
            if shut:
                bad.append(f"{at} 停牌或涨跌停，不该成交")
                continue
            sign = 1 if side == "buy" else -1
            want = b[0] + sign * (b[0] * slip + slip_abs)
            want = min(want, b[3]) if b[3] is not None else want
            want = max(want, b[4]) if b[4] is not None else want
            if abs(want - px) > 1e-6:
                bad.append(f"{at} 成交价应是 {want:.4f}，账本是 {px:.4f}")
            amt = n * px
            if abs(round(max(amt * (rb if sign > 0 else rs), mn), 2) - fee) > 0.0101:
                bad.append(f"{at} 佣金不对")
            rate = 0.0 if sign > 0 or not stamp else fixed if fixed is not None else (0.001 if d < CUT else 0.0005)
            if abs(round(amt * rate, 2) - tax) > 0.0101:
                bad.append(f"{at} 印花税不对")
            if sign > 0:
                if n != _whole(n, lot, more) or n <= 0:
                    bad.append(f"{at} 买入数量不合规定")
                fresh[code] = fresh.get(code, 0.0) + n
                fac[code] = b[2]
            elif n < qty.get(code, 0.0) - fresh.get(code, 0.0) - 1e-6 and n != _whole(n, lot, more):
                bad.append(f"{at} 卖出数量不合规定")
            elif n > qty.get(code, 0.0) - (fresh.get(code, 0.0) if tplus else 0.0) + 1e-6:
                bad.append(f"{at} 卖出的比能卖的多")
            qty[code] = qty.get(code, 0.0) + sign * n
            money -= sign * amt + fee + tax
            if money < -1e-6:
                bad.append(f"{at} 现金变成负的")
            if qty[code] <= 1e-6:
                del qty[code]
        for code in qty:
            if (code, d) in bars:
                last[code] = bars[code, d][1]
        mine = money + sum(q * last[c] for c, q in qty.items())
        if abs(mine - eq) > max(0.01, abs(eq) * 1e-9):
            bad.append(f"{d} 资金应是 {mine:.2f}，账本是 {eq:.2f}")
    return bad
