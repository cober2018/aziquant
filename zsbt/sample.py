"""生成示例数据包，格式和真实数据包一样（manifest.json + data/*.parquet）。

价格是随机游走编出来的，不是真实行情，只用来练手和测试。代码都以 DEMO 开头。
里面故意放了：开盘涨停、开盘跌停、连续停牌、除权（复权因子变化）、期货换月。
"""
from __future__ import annotations

import csv
import hashlib
import json
import random
import struct
import tempfile
import zipfile
from datetime import date, datetime, time, timedelta
from pathlib import Path

import duckdb

START, END = date(2021, 1, 4), date(2025, 12, 31)
HOLIDAYS = {date(y, m, d) for y in range(2021, 2026) for m, d in ((1, 1), (5, 1), (10, 1), (10, 2), (10, 3))}


def calendar(start: date = START, end: date = END) -> list[date]:
    out, d = [], start
    while d <= end:
        if d.weekday() < 5 and d not in HOLIDAYS:
            out.append(d)
        d += timedelta(days=1)
    return out


def _walk(rng: random.Random, n: int, p0: float, vol: float) -> list[float]:
    p, out = p0, []
    for _ in range(n):
        p *= 1 + rng.gauss(0.0003, vol)
        out.append(max(p, 0.5))
    return out


def _r(x: float, nd: int = 2) -> float:
    return round(x, nd)


def _stock_rows(code: str, seed: int, cal: list[date], p0: float):
    rng = random.Random(seed)
    closes = _walk(rng, len(cal), p0, 0.02)
    daily, adj, suspend = [], [], []
    factor, pre = 1.0, None
    stop = set(cal[300:306]) if seed % 2 == 0 else set()  # 连续停牌 6 天
    exdiv = {cal[200], cal[700]}  # 除权日：价格按比例往下，因子往上
    for i, d in enumerate(cal):
        if d in stop:
            suspend.append((code, d, "S", None))
            continue
        c = closes[i] / factor
        if d in exdiv:
            factor *= 1.05
            c = closes[i] / factor
            pre_adj = _r(pre / 1.05) if pre else None
        else:
            pre_adj = pre
        pc = pre_adj or c
        up, dn = _r(pc * 1.1), _r(pc * 0.9)
        o = _r(c * (1 + rng.gauss(0, 0.005)))
        if i % 97 == 50:
            o = up  # 开盘就涨停
        if i % 131 == 70:
            o = dn  # 开盘就跌停
        c = _r(min(max(c, dn), up))
        o = min(max(o, dn), up)
        h, l = max(o, c) * 1.01, min(o, c) * 0.99
        daily.append((code, d, o, _r(min(h, up)), _r(max(l, dn)), c, pc, _r(c - pc), _r((c / pc - 1) * 100, 4),
                      float(rng.randint(10000, 90000)), float(rng.randint(10000, 90000)), up, dn, factor))
        adj.append((code, d, factor))
        pre = c
    return daily, adj, suspend


def _write_pack(out_dir: Path, package: str, version: str, tables: dict[str, tuple[str, list]]) -> Path:
    """tables: 文件名 → (建表 SQL 的列定义, 行)。"""
    work = Path(tempfile.mkdtemp(prefix="zsbt_sample_"))
    root = work / package
    (root / "data").mkdir(parents=True)
    con = duckdb.connect()
    files = []
    for fname, (cols, rows) in tables.items():
        con.execute(f"CREATE OR REPLACE TABLE t ({cols})")
        if rows:
            with open(work / "t.csv", "w", newline="", encoding="utf-8") as f:
                csv.writer(f).writerows(rows)
            con.execute(f"COPY t FROM '{work / 't.csv'}' (FORMAT csv, HEADER false, NULLSTR '')")
        p = root / "data" / f"{fname}.parquet"
        con.execute(f"COPY t TO '{p}' (FORMAT parquet)")
        files.append({"path": f"data/{fname}.parquet", "rows": len(rows), "bytes": p.stat().st_size,
                      "sha256": hashlib.sha256(p.read_bytes()).hexdigest()})
    (root / "manifest.json").write_text(json.dumps({"package": package, "version": version, "files": files},
                                                   ensure_ascii=False), encoding="utf-8")
    (root / "README.md").write_text("示例数据，价格是编出来的，不是真实行情。\n", encoding="utf-8")
    out_dir.mkdir(parents=True, exist_ok=True)
    zpath = out_dir / f"{package}_{version}.zip"
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(root.rglob("*")):
            if f.is_file():
                z.write(f, f.relative_to(work).as_posix())
    return zpath


DAILY_COLS = ("ts_code VARCHAR, trade_date DATE, open DOUBLE, high DOUBLE, low DOUBLE, close DOUBLE, pre_close DOUBLE, "
              "change DOUBLE, pct_chg DOUBLE, vol DOUBLE, amount DOUBLE, up_limit DOUBLE, down_limit DOUBLE, adj_factor DOUBLE")
ADJ_COLS = "ts_code VARCHAR, trade_date DATE, adj_factor DOUBLE"
SUSP_COLS = "ts_code VARCHAR, trade_date DATE, suspend_type VARCHAR, suspend_timing VARCHAR"
CAL_COLS = "trade_date DATE"


def stock_pack(out_dir: Path, codes=("DEMOA", "DEMOB"), version: str = "v20260101",
               days: list[date] | None = None, package: str = "示例_A股日线",
               delisting: dict[str, date] | None = None) -> Path:
    """delisting：{代码: 从哪天起进入退市整理期}。给了就多一列 is_delisting，和 2026-12 月底以后的真实包一样放在最后。"""
    cal_all = calendar(START, max(END, max(days))) if days else calendar()
    days = days or cal_all
    tables: dict = {}
    for k, code in enumerate(codes):
        d, a, s = _stock_rows(code, 11 + k, cal_all, 10.0 + 5 * k)
        keep = set(days)
        for y in sorted({x.year for x in days}):
            mark = (lambda r: (*r, int(r[1] >= delisting.get(code, date.max)))) if delisting is not None else (lambda r: r)
            cols = DAILY_COLS + (", is_delisting INTEGER" if delisting is not None else "")
            tables.setdefault(f"daily_{y}", (cols, []))[1].extend(mark(r) for r in d if r[1].year == y and r[1] in keep)
            tables.setdefault(f"adj_factor_{y}", (ADJ_COLS, []))[1].extend(r for r in a if r[1].year == y and r[1] in keep)
        tables.setdefault("suspend", (SUSP_COLS, []))[1].extend(r for r in s if r[1] in keep)
    tables["trade_calendar"] = (CAL_COLS, [(x,) for x in cal_all])
    return _write_pack(out_dir, package, version, tables)


def index_pack(out_dir: Path, version: str = "v20260101") -> Path:
    cal = calendar()
    rng = random.Random(7)
    cl = _walk(rng, len(cal), 4000.0, 0.012)
    rows, pre = [], None
    for d, c in zip(cal, cl):
        o = c * (1 + rng.gauss(0, 0.003))
        pc = pre or c
        rows.append(("DEMOIDX", d, _r(o), _r(max(o, c) * 1.005), _r(min(o, c) * 0.995), _r(c), _r(pc),
                     _r(c - pc), _r((c / pc - 1) * 100, 4), 1e6, 1e7))
        pre = c
    cols = ("ts_code VARCHAR, trade_date DATE, open DOUBLE, high DOUBLE, low DOUBLE, close DOUBLE, pre_close DOUBLE, "
            "change DOUBLE, pct_chg DOUBLE, vol DOUBLE, amount DOUBLE")
    return _write_pack(out_dir, "示例_指数日线", version, {"index_daily": (cols, rows), "trade_calendar": (CAL_COLS, [(x,) for x in cal])})


def etf_pack(out_dir: Path, version: str = "v20260101") -> Path:
    cal = calendar()
    rng = random.Random(9)
    cl = _walk(rng, len(cal), 3.0, 0.012)
    rows, adj = [], []
    for d, c in zip(cal, cl):
        o = c * (1 + rng.gauss(0, 0.002))
        rows.append(("DEMOETF", "ETF", d, _r(o, 3), _r(max(o, c) * 1.004, 3), _r(min(o, c) * 0.996, 3), _r(c, 3),
                     None, None, None, 50000.0, 15000.0))
        adj.append(("DEMOETF", d, 1.0))
    cols = ("ts_code VARCHAR, fund_class VARCHAR, trade_date DATE, open DOUBLE, high DOUBLE, low DOUBLE, close DOUBLE, "
            "pre_close DOUBLE, change DOUBLE, pct_chg DOUBLE, vol DOUBLE, amount DOUBLE")
    return _write_pack(out_dir, "示例_ETF日线", version, {"fund_daily": (cols, rows), "adj_factor": (ADJ_COLS, adj),
                                                     "trade_calendar": (CAL_COLS, [(x,) for x in cal])})


def cb_pack(out_dir: Path, version: str = "v20260101") -> Path:
    cal = calendar()
    rng = random.Random(13)
    cl = _walk(rng, len(cal), 110.0, 0.01)
    rows, pre = [], None
    for d, c in zip(cal, cl):
        pc = pre or 100.0
        o = c * (1 + rng.gauss(0, 0.003))
        rows.append(("DEMOCB", "示例转债", d, _r(pc, 3), _r(o, 3), _r(max(o, c) * 1.005, 3), _r(min(o, c) * 0.995, 3),
                     _r(c, 3), None, None, 20000.0, 2200.0))
        pre = _r(c, 3)
    cols = ("ts_code VARCHAR, bond_short_name VARCHAR, trade_date DATE, pre_close DOUBLE, open DOUBLE, high DOUBLE, "
            "low DOUBLE, close DOUBLE, change DOUBLE, pct_chg DOUBLE, vol DOUBLE, amount DOUBLE")
    return _write_pack(out_dir, "示例_可转债日线", version, {"cb_daily": (cols, rows),
                                                      "trade_calendar": (CAL_COLS, [(x,) for x in cal])})


def _future_rows(cal: list[date]) -> list[tuple]:
    """主力连续：每 60 个交易日换一次月，新合约比旧合约低 spread 点；连续价在换月日直接跳，不平移。"""
    rng = random.Random(17)
    spot = _walk(rng, len(cal), 4000.0, 0.013)
    rows, basis, sym = [], 0.0, "DEMOF0"
    pre_c = pre_s = None
    for i, (d, sp) in enumerate(zip(cal, spot)):
        pre_settle = pre_s
        if i and i % 60 == 0:
            spread = round(rng.uniform(5, 40), 1)
            basis += spread
            sym = f"DEMOF{i // 60}"
            pre_settle = round(pre_s - spread, 1)  # 新合约自己的昨结算
        c = sp - basis
        o = c * (1 + rng.gauss(0, 0.003))
        st = c * (1 + rng.gauss(0, 0.001))
        rows.append(("DEMOF", d, _r(o, 1), _r(max(o, c) * 1.004, 1), _r(min(o, c) * 0.996, 1), _r(c, 1), pre_c,
                     pre_settle, _r(st, 1), 50000.0, 1e6, 1e5, "DEMOF", "main", sym, "demo"))
        pre_c, pre_s = _r(c, 1), _r(st, 1)
    return rows


def future_pack(out_dir: Path, version: str = "v20260101") -> Path:
    cal = calendar()
    rows = _future_rows(cal)
    cols = ("ts_code VARCHAR, trade_date DATE, open DOUBLE, high DOUBLE, low DOUBLE, close DOUBLE, pre_close DOUBLE, "
            "pre_settle DOUBLE, settle DOUBLE, volume DOUBLE, turnover DOUBLE, open_interest DOUBLE, fut_code VARCHAR, "
            "series_type VARCHAR, mapped_symbol VARCHAR, source_provider VARCHAR")
    basic = [("DEMOF0", "DEMOF0", "DEMO", "示例期货", "DEMOF", 300.0)]
    bcols = "ts_code VARCHAR, symbol VARCHAR, exchange VARCHAR, name VARCHAR, fut_code VARCHAR, multiplier DOUBLE"
    return _write_pack(out_dir, "示例_股指期货主力连续日线", version,
                       {"main_continuous_daily": (cols, rows), "fut_basic": (bcols, basic),
                        "trade_calendar": (CAL_COLS, [(x,) for x in cal])})


MINUTE_COLS = ("ts_code VARCHAR, bar_time TIMESTAMP, {day}open DOUBLE, high DOUBLE, low DOUBLE, close DOUBLE, "
               "vol DOUBLE, amount DOUBLE, filled UTINYINT")


def _minute_day(rng: random.Random, d: date, o: float, c: float, dn: float, up: float, clock: list[time], nd: int):
    """一天的分钟线：从日线开盘走到日线收盘，不超出涨跌停；约 3% 的分钟没有成交，价格照抄前一根。"""
    out, p, n = [], o, len(clock)
    for i, t in enumerate(clock):
        op = o if i == 0 else p
        if 0 < i < n - 1 and rng.random() < 0.03:
            out.append((datetime.combine(d, t), p, p, p, p, 0.0, 0.0, 1))
            continue
        target = c if i == n - 1 else p + (c - p) / (n - i) + rng.gauss(0, 0.0008) * p
        cl = _r(min(max(target, dn), up), nd)
        v = float(rng.randint(1, 500) * 100)
        out.append((datetime.combine(d, t), op, max(op, cl), min(op, cl), cl, v, v * cl, 0))
        p = cl
    return out


def _clock(spans: list[tuple[int, int]]) -> list[time]:
    return [time(m // 60, m % 60) for a, b in spans for m in range(a, b + 1)]


STOCK_CLOCK = _clock([(571, 690), (781, 897), (900, 900)])  # 每天 238 根，和数据包一致
FUTURE_CLOCK = _clock([(571, 690), (781, 900)])  # 每天 240 根


def stock_minute_pack(out_dir: Path, codes=("DEMOA", "DEMOB"), version: str = "v20260101") -> Path:
    """和 stock_pack 同一批股票的 1 分钟线，跨 2021、2022 两年，里面有除权日、开盘涨跌停和连续停牌。"""
    cal = calendar()
    keep = set(cal[195:315])
    tables: dict = {}
    for k, code in enumerate(codes):
        rng = random.Random(31 + k)
        daily, adj, _ = _stock_rows(code, 11 + k, cal, 10.0 + 5 * k)
        for r in (r for r in daily if r[1] in keep):
            rows = tables.setdefault(f"minute_1m_{r[1]:%Y%m}", (MINUTE_COLS.format(day=""), []))[1]
            rows.extend((code, *m) for m in _minute_day(rng, r[1], r[2], r[5], r[12], r[11], STOCK_CLOCK, 2))
        tables.setdefault("adj_factor_2021至2022", (ADJ_COLS, []))[1].extend(r for r in adj if r[1] in keep)
    return _write_pack(out_dir, "示例_A股1分钟", version, tables)


def future_minute_pack(out_dir: Path, version: str = "v20260101") -> Path:
    """和 future_pack 同一条主力连续的 1 分钟线，中间换两次月。价格故意存成单精度，和真实包一样。"""
    cal = calendar()
    rng = random.Random(41)
    rows = []
    for r in _future_rows(cal)[50:130]:
        d, pre = r[1], r[7]
        for t, o, h, l, c, v, a, f in _minute_day(rng, d, r[2], r[5], _r(pre * 0.9, 1), _r(pre * 1.1, 1), FUTURE_CLOCK, 1):
            o, h, l, c = struct.unpack("4f", struct.pack("4f", o, h, l, c))
            rows.append(("DEMOF", t, d, o, h, l, c, v, a, f))
    return _write_pack(out_dir, "示例_股指期货主力连续1分钟", version,
                       {"main_continuous_1m": (MINUTE_COLS.format(day="trade_date DATE, "), rows)})


def minute_packs(out_dir: str | Path) -> list[Path]:
    out_dir = Path(out_dir)
    return [stock_minute_pack(out_dir), future_minute_pack(out_dir)]


def all_packs(out_dir: str | Path) -> list[Path]:
    out_dir = Path(out_dir)
    return [stock_pack(out_dir), index_pack(out_dir), etf_pack(out_dir), cb_pack(out_dir), future_pack(out_dir)]
