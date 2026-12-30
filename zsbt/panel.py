"""把日线按「天 × 标的」读进内存，给写 Python 的脚本用。

每个字段一张 numpy 表，行是交易日，列是标的。停牌、没上市的格子是 NaN。
脚本点名用到哪只才读哪只；用到全市场时一次读完。
PanelMarket 按需给出「某只某天」的 Bar，撮合、费用、涨跌停、T+1 全部由 engine.Engine 完成。
"""
from __future__ import annotations

from datetime import date, timedelta

import numpy as np

from . import rules
from .engine import Bar
from .market import _has, cut_off, renamed

CORE = ("open", "close", "factor", "high_limit", "low_limit")  # 撮合要用的；别的字段脚本用到才读
# 日线表里的估值列 → (脚本里的名字, 换算)。市值从万元换成亿元，股本从万股保持万股。
VALUATION = {"total_mv": ("market_cap", 1e-4), "circ_mv": ("circulating_market_cap", 1e-4),
             "pe": ("pe_ratio_lyr", 1.0), "pe_ttm": ("pe_ratio", 1.0), "pb": ("pb_ratio", 1.0), "ps_ttm": ("ps_ratio", 1.0),
             "turnover_rate": ("turnover_ratio", 1.0), "total_share": ("capitalization", 1.0),
             "float_share": ("circulating_cap", 1.0)}
SOURCES = (("daily", rules.STOCK), ("fund_daily", rules.ETF), ("index_daily", rules.INDEX))
WARMUP = 400  # 自然日。脚本要更早的数据时会明说不够


class Panel:
    def __init__(self, con, start: date, end: date, warmup: int = WARMUP, adj_mode: str = "hfq"):
        self.con = con
        self.adj_mode = adj_mode
        lo = start - timedelta(days=warmup)
        if not _has(con, "trade_calendar"):
            raise ValueError("数据库里没有交易日历，请先导入 A股日线数据包")
        self.calendar = [r[0] for r in con.execute("SELECT trade_date FROM trade_calendar ORDER BY 1").fetchall()]
        self.days = [d for d in self.calendar if lo <= d <= end]
        self.day_ix = {d: i for i, d in enumerate(self.days)}
        self.codes: list[str] = []
        self.ix: dict[str, int] = {}
        self.specs: dict[str, rules.Spec] = {}
        self.m: dict[str, np.ndarray] = {}
        self._at: np.ndarray | None = None
        self._cols = {t: {r[0] for r in con.execute(f"DESCRIBE {t}").fetchall()} for t, _ in SOURCES if _has(con, t)}
        self.home: dict[str, str] = {}  # 代码 → 表
        self.first: dict[str, date] = {}
        self.last: dict[str, date] = {}
        for t, _ in reversed(SOURCES):  # 同名时股票优先
            if t in self._cols:
                for c, a, b in con.execute(f"SELECT ts_code, min(trade_date), max(trade_date) FROM {t} GROUP BY 1").fetchall():
                    self.home[c], self.first[c], self.last[c] = t, a, b
        self.basic: dict[str, tuple] = {}  # 代码 → (名称, 上市日, 退市日)
        if _has(con, "stock_basic"):
            have = {r[0] for r in con.execute("DESCRIBE stock_basic").fetchall()}
            pick = [c if c in have else "NULL" for c in ("name", "list_date", "delist_date")]
            self.basic = {r[0]: r[1:] for r in con.execute(f"SELECT ts_code, {', '.join(pick)} FROM stock_basic").fetchall()}
        self.listed: dict[str, date] = {}  # 股票 → 上市日。从行情里的上市天数倒推，退没退市的都一样算
        if "listed_days" in self._cols.get("daily", ()):
            self.listed = dict(con.execute("SELECT ts_code, min(trade_date) - min_by(listed_days, trade_date)::INTEGER FROM daily "
                                           "WHERE listed_days IS NOT NULL GROUP BY 1").fetchall())
        self.renamed = renamed(con)
        self.cut_off = cut_off(con, self.renamed)
        for c in self.renamed:
            self.home.pop(c, None)
        self.called: dict[str, list[tuple[date, str]]] = {}  # 代码 → [(从哪天起, 叫什么)]，数据包里有改名记录才有
        if _has(con, "name_history"):
            for c, a, n in con.execute("SELECT ts_code, start_date::DATE, name FROM name_history "
                                       "WHERE start_date IS NOT NULL AND name IS NOT NULL ORDER BY 1, 2").fetchall():
                self.called.setdefault(c, []).append((a, n))

    def name_at(self, code: str, day: date) -> str | None:
        """这一天叫什么。没有改名记录，或者记录里最早的一条还在这天之后，是 None。"""
        return next((n for a, n in reversed(self.called.get(code, ())) if a <= day), None)

    def all_of(self, table: str) -> list[str]:
        return sorted(c for c, t in self.home.items() if t == table)

    def add(self, codes) -> None:
        """把这些标的的列读进来；已经有的跳过。"""
        new = [c for c in dict.fromkeys(codes) if c not in self.ix]
        for table, spec in SOURCES:
            part = [c for c in new if self.home.get(c) == table]
            if part:
                self._read(table, part)
                for c in part:
                    self.ix[c] = len(self.codes)
                    self.codes.append(c)
                    self.specs[c] = rules.stock(c) if table == "daily" else spec

    def _query(self, table: str, codes: list[str], exprs: list[str], lo: date, hi: date):
        con = self.con
        con.execute("CREATE OR REPLACE TEMP TABLE _pd AS SELECT unnest($d::DATE[]) d, unnest(range($n))::INTEGER i",
                    {"d": self.days, "n": len(self.days)})
        con.execute("CREATE OR REPLACE TEMP TABLE _pc AS SELECT unnest($c::VARCHAR[]) c, unnest(range($n))::INTEGER j",
                    {"c": codes, "n": len(codes)})
        join, live = "", "coalesce(t.vol, 0) > 0"
        if table == "daily" and _has(con, "suspend"):
            join = ("ANTI JOIN (SELECT ts_code, trade_date FROM suspend WHERE suspend_type = 'S' AND suspend_timing IS NULL) s"
                    " ON s.ts_code = t.ts_code AND s.trade_date = t.trade_date")
        if table == "index_daily":
            live = "TRUE"
        adj = ""
        if table == "fund_daily" and _has(con, "adj_factor"):
            adj = "LEFT JOIN adj_factor a ON a.ts_code = t.ts_code AND a.trade_date = t.trade_date"
        # 半连接只能放在最后，所以先把行挑出来，再接别的表
        base = f"(SELECT t.* FROM {table} t {join} WHERE {live} AND t.trade_date BETWEEN DATE '{lo}' AND DATE '{hi}')"
        return con.execute(f"""SELECT _pd.i, _pc.j, {', '.join(exprs)} FROM {base} t
            JOIN _pd ON _pd.d = t.trade_date JOIN _pc ON _pc.c = t.ts_code {adj}""")

    def _fill(self, table: str, codes: list[str], names: list[str], exprs: list[str]) -> dict[str, np.ndarray]:
        out = {n: np.full((len(self.days), len(codes)), np.nan) for n in names}
        step = 250 if len(codes) > 500 else len(self.days)  # 全市场分年读，免得查询结果一次占满内存
        for a in range(0, len(self.days), step):
            part = self.days[a:a + step]
            q = self._query(table, codes, [f"({e})::DOUBLE v{k}" for k, e in enumerate(exprs)], part[0], part[-1]).fetchnumpy()
            for k, n in enumerate(names):
                out[n][q["i"], q["j"]] = np.ma.filled(q[f"v{k}"], np.nan)
        return out

    def _expr(self, table: str, name: str) -> str:
        cols = self._cols[table]
        if name == "volume":
            return "t.vol * 100"
        if name == "money":
            return "t.amount * 1000"
        if name == "factor":
            if self.adj_mode == "raw":
                return "1.0"
            return ("coalesce(t.adj_factor, 1.0)" if "adj_factor" in cols else
                    "coalesce(a.adj_factor, 1.0)" if table == "fund_daily" and _has(self.con, "adj_factor") else "1.0")
        src = {"high_limit": "up_limit", "low_limit": "down_limit"}.get(name, name)
        return f"t.{src}" if src in cols else "NULL"

    def _read(self, table: str, codes: list[str]) -> None:
        names = list(dict.fromkeys(list(CORE) + list(self.m)))
        got = self._fill(table, codes, names, [self._expr(table, n) for n in names])
        for n in names:
            old = self.m.get(n)
            self.m[n] = got[n] if old is None else np.hstack([old, got.pop(n)])
        self._at = None

    @property
    def at(self) -> np.ndarray:
        """at[i, j]：第 j 只在第 i 天（含）以前最近一个有行情的行号，没有是 -1。"""
        if self._at is None:
            rows = np.arange(len(self.days), dtype=np.int16)[:, None]
            self._at = np.maximum.accumulate(np.where(np.isnan(self.m["close"]), np.int16(-1), rows), axis=0)
        return self._at

    def field(self, name: str) -> np.ndarray:
        """取一张表；核心字段以外的（is_st、估值）第一次用到时才读。"""
        if name not in self.m:
            tab = np.full((len(self.days), len(self.codes)), np.nan)
            for table, _ in SOURCES:
                part = [c for c in self.codes if self.home[c] == table]
                if part and self._expr(table, name) != "NULL":
                    got = self._fill(table, part, [name], [self._expr(table, name)])[name]
                    tab[:, [self.ix[c] for c in part]] = got
            self.m[name] = tab
        return self.m[name]


class PanelMarket:
    """engine.Engine 要的行情接口，背后是 Panel。"""

    period = "1d"

    def __init__(self, panel: Panel):
        self.panel = panel
        self.times = panel.days
        self.warnings: list[str] = []
        self.specs = panel.specs
        self.names = {c: v[0] for c, v in panel.basic.items() if v[0]}
        self._memo: dict[str, Bar | None] = {}
        self._memo_t: date | None = None

    def _bar(self, i: int, j: int) -> Bar:
        m = self.panel.m
        up, dn = m["high_limit"][i, j], m["low_limit"][i, j]
        o, c = float(m["open"][i, j]), float(m["close"][i, j])
        return Bar(o, max(o, c), min(o, c), c,  # 撮合用不到最高最低，不为它多占内存
                   factor=float(m["factor"][i, j]), up_limit=None if up != up else float(up),
                   down_limit=None if dn != dn else float(dn))

    def tradable(self, code: str, t: date) -> Bar | None:
        if t != self._memo_t:
            self._memo, self._memo_t = {}, t
        if code not in self._memo:
            i, j = self.panel.day_ix[t], self.panel.ix[code]
            ok = not np.isnan(self.panel.m["close"][i, j])
            self._memo[code] = self._bar(i, j) if ok else None
        return self._memo[code]

    def last_bar(self, code: str, t: date) -> Bar | None:
        b = self.tradable(code, t)
        if b is not None:
            return b
        j = self.panel.ix[code]
        i = int(self.panel.at[self.panel.day_ix[t], j])
        return self._bar(i, j) if i >= 0 else None
