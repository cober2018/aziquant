"""运行用户写的 Python 脚本。函数名是常见回测平台的写法，实现全部是自己写的。

时点约定（只有日线）：
- 开盘前（09:30 以前）：只看得到昨天为止；下的单在开盘时成交；
- 开盘（09:30）：只看得到昨天为止，加上今天的开盘价和涨跌停价；下单马上按开盘价成交；
- 收盘后（15:00 以后）：看得到今天；下的单不成交；
- 其余时间要 1 分钟线，直接报错。
撮合和账本用 engine.Engine，和填空规则完全是同一套。
"""
from __future__ import annotations

import datetime as datetime_module
import math
import re
import sys
import types
from bisect import bisect_right
from dataclasses import replace
from datetime import date, datetime, time, timedelta
from types import SimpleNamespace
from typing import Callable

import numpy as np
import pandas as pd

from . import engine, lint, rules
from .engine import EPS, Engine, Result
from .market import CUT_OFF
from .panel import VALUATION, WARMUP, Panel, PanelMarket

FILE = "<script>"
PRICE = {"open", "high", "low", "close", "avg", "pre_close", "high_limit", "low_limit"}
FIELDS = PRICE | {"volume", "money", "factor", "paused"}
STD = ["open", "close", "high", "low", "volume", "money"]
AT = {"before": time(9, 0), "open": time(9, 30), "after": time(15, 30)}
MAX_LOGS = 20_000


class ScriptError(Exception):
    """要给用户看的错误。line 是脚本里的行号，0 表示和某一行无关。"""

    def __init__(self, text: str, line: int = 0):
        super().__init__(text)
        self.text, self.line = text, line


class Stopped(Exception):
    pass


def _line() -> int:
    f = sys._getframe(1)
    while f is not None:
        if f.f_code.co_filename == FILE:
            return f.f_lineno
        f = f.f_back
    return 0


def _explain(e: BaseException) -> ScriptError:
    line, tb = 0, e.__traceback__
    while tb is not None:
        if tb.tb_frame.f_code.co_filename == FILE:
            line = tb.tb_lineno
        tb = tb.tb_next
    if isinstance(e, ScriptError):
        return ScriptError(e.text, e.line or line)
    if isinstance(e, NameError) and getattr(e, "name", None):
        text = f"{e.name} 这个名字没有定义过"
    elif isinstance(e, KeyError):
        text = f"找不到 {e.args[0]!r} 这一项" if e.args else "找不到这一项"
    elif isinstance(e, IndexError):
        text = "取的位置超出了范围，可能是数据不够长"
    elif isinstance(e, ZeroDivisionError):
        text = "除数是 0"
    elif isinstance(e, ModuleNotFoundError):
        text = f"没有装 {e.name} 这个库"
    elif isinstance(e, AttributeError) and getattr(e, "name", None):
        text = f"{type(e.obj).__name__} 没有 {e.name} 这一项"
        if e.name == "append" and isinstance(e.obj, (pd.DataFrame, pd.Series)):
            text += "。新版 pandas 请用 pd.concat"
    else:
        text = f"{type(e).__name__}：{e}"
    return ScriptError(text, line)


# ---------- 给脚本用的对象 ----------
class _ReadOnly:
    def __setattr__(self, k, v):
        raise ScriptError(f"{k} 不能改，它是只读的")


class Position(_ReadOnly):
    def __init__(self, run: "Runner", code: str):
        self.__dict__.update(_r=run, _c=code, security=run.out(code), side="long")

    @property
    def _p(self):
        return self._r.pos.get(self._c) or engine.Position()

    @property
    def total_amount(self):
        q = self._p.qty
        return int(q) if q == int(q) else q

    @property
    def today_amount(self):
        p = self._p
        return p.bought_qty if p.bought_day == self._r.today else 0

    @property
    def closeable_amount(self):
        return self.total_amount - (self.today_amount if self._r.market.specs[self._c].t_plus else 0)

    @property
    def avg_cost(self):
        return self._p.avg

    acc_avg_cost = hold_cost = avg_cost

    @property
    def price(self):
        return self._r.last_price(self._c)

    @property
    def value(self):
        return self._p.qty * self.price

    @property
    def init_time(self):
        d = self._p.opened
        return datetime.combine(d, AT["open"]) if d else None

    def __repr__(self):
        return f"Position({self.security}, {self.total_amount} 股)"


class _Positions(dict):
    def __init__(self, run):
        super().__init__((run.out(c), Position(run, c)) for c, p in run.pos.items() if abs(p.qty) > EPS)
        self._r = run

    def _key(self, k):
        return self._r.out(self._r.norm(k))

    def __contains__(self, k):
        return super().__contains__(self._key(k))

    def __getitem__(self, k):
        k = self._key(k)
        return super().__getitem__(k) if super().__contains__(k) else Position(self._r, self._r.need([k])[0])

    def get(self, k, default=None):
        return self[k] if k in self else default


class Portfolio(_ReadOnly):
    def __init__(self, run: "Runner"):
        self.__dict__["_r"] = run

    @property
    def positions(self):
        return _Positions(self._r)

    long_positions = positions

    @property
    def short_positions(self):
        return {}

    @property
    def available_cash(self):
        return self._r.cash

    cash = transferable_cash = available_cash

    @property
    def positions_value(self):
        return sum(p.value for p in self.positions.values())

    @property
    def total_value(self):
        return self._r.cash + self.positions_value

    portfolio_value = total_value

    @property
    def starting_cash(self):
        return self._r.cash0

    inout_cash = starting_cash

    @property
    def returns(self):
        return self.total_value / self._r.cash0 - 1

    locked_cash = 0.0
    type = "stock"


class Context(_ReadOnly):
    def __init__(self, run: "Runner"):
        pf = Portfolio(run)
        self.__dict__.update(_r=run, portfolio=pf, subportfolios=[pf], run_params=SimpleNamespace(
            start_date=run.times[0], end_date=run.times[-1], type="simple_backtest", frequency="day"))

    @property
    def current_dt(self):
        return datetime.combine(self._r.today, AT[self._r.phase])

    @property
    def previous_date(self):
        return self._r.previous

    @property
    def universe(self):
        return [self._r.out(c) for c in self._r.universe]


class Order(_ReadOnly):
    """下单函数的返回值。status：open 等开盘 / held 已成交 / canceled 没成交。"""

    def __init__(self, run, code, amount):
        self.__dict__.update(security=run.out(code), amount=amount, filled=0, price=0.0, status="open", is_buy=amount > 0,
                             commission=0.0, add_time=datetime.combine(run.today, AT[run.phase]))

    def _done(self, tr) -> None:
        ok = tr is not None and tr.status == "filled"
        self.__dict__.update(status="held" if ok else "canceled", filled=tr.qty if ok else 0,
                             price=tr.price if tr else 0.0, commission=tr.commission if ok else 0.0)
        if ok and not self.amount:
            self.__dict__["amount"] = tr.qty


class _Now:
    """get_current_data()[代码]：今天开盘时就能知道的东西。"""

    def __init__(self, run, code):
        self._r, self._c = run, code

    def _today(self, name):
        p = self._r.panel
        return float(p.field(name)[self._r.i, p.ix[self._c]])

    @property
    def paused(self):
        return math.isnan(self._today("close"))

    @property
    def last_price(self):
        return self._r.last_price(self._c)

    @property
    def day_open(self):
        if self._r.phase == "before":
            raise ScriptError("开盘前还不知道今天的开盘价")
        return self._today("open")

    @property
    def high_limit(self):
        return self._today("high_limit")

    @property
    def low_limit(self):
        return self._today("low_limit")

    def _flag(self, name):
        p = self._r.panel
        v, j = p.field(name), p.ix[self._c]
        i = p.at[self._r.i, j]
        return bool(i >= 0 and v[i, j] > 0)

    @property
    def is_st(self):
        return self._flag("is_st")

    @property
    def is_delisting(self):
        """在不在退市整理期。看的是当天的名称带不带「退」，不是事后才知道的退市日期。"""
        return self._flag("is_delisting")

    @property
    def name(self):
        return self._r.shown(self._c, self._r.i)


class _CurrentData(dict):
    def __init__(self, run):
        super().__init__()
        self._r = run

    def __missing__(self, k):
        self[k] = v = _Now(self._r, self._r.need([k])[0])
        return v


class _BarData:
    """handle_data 的 data[代码]：昨天那根日线。"""

    def __init__(self, run, code):
        self._r, self._c = run, code

    def __getattr__(self, name):
        name = "close" if name == "price" else name
        if name not in FIELDS:
            raise AttributeError(name)
        v = self._r.window([self._c], name, 1, False, "pre")[1][0, 0]
        return bool(v) if name == "paused" else float(v)

    def mavg(self, days, field="close"):
        return float(np.mean(self._r.window([self._c], field, days, True, "pre")[1]))


# ---------- 市值查询 query(valuation)… ----------
class _Expr:
    def __init__(self, f):
        self.f = f

    def __and__(self, o):
        return _Expr(lambda d: self.f(d) & o.f(d))

    def __or__(self, o):
        return _Expr(lambda d: self.f(d) | o.f(d))


class _Col:
    def __init__(self, name):
        self.name = name

    def _cmp(self, op, o):
        get = (lambda d: d[o.name]) if isinstance(o, _Col) else (lambda d: o)
        return _Expr(lambda d: getattr(d[self.name], op)(get(d)))

    def __lt__(self, o): return self._cmp("lt", o)
    def __le__(self, o): return self._cmp("le", o)
    def __gt__(self, o): return self._cmp("gt", o)
    def __ge__(self, o): return self._cmp("ge", o)
    def __eq__(self, o): return self._cmp("eq", o)
    def __ne__(self, o): return self._cmp("ne", o)
    __hash__ = object.__hash__

    def in_(self, xs):
        xs = list(xs)
        return _Expr(lambda d: d[self.name].isin(xs))

    def between(self, a, b):
        return _Expr(lambda d: d[self.name].between(a, b))

    def asc(self): return (self.name, True)
    def desc(self): return (self.name, False)


class _Valuation:
    names = ["code", "day"] + [v[0] for v in VALUATION.values()]

    def __getattr__(self, k):
        if k not in self.names:
            raise ScriptError(f"市值表里没有 {k} 这一项")
        return _Col(k)


class _Query:
    def __init__(self, *what):
        self.cols = [c for w in what for c in (_Valuation.names if isinstance(w, _Valuation) else [w.name])]
        self.where, self.sort, self.n = [], [], None

    def filter(self, *xs):
        self.where += xs
        return self

    def order_by(self, *xs):
        self.sort += [x.asc() if isinstance(x, _Col) else x for x in xs]
        return self

    def limit(self, n):
        self.n = n
        return self


def _join(op):
    def f(*xs):
        out = xs[0]
        for x in xs[1:]:
            out = getattr(out, op)(x)
        return out
    return f


# ---------- 设置 ----------
class OrderCost:
    def __init__(self, open_tax=0, close_tax=0, open_commission=0, close_commission=0, close_today_commission=0,
                 min_commission=0):
        self.open_tax, self.close_tax, self.min_commission = open_tax, close_tax, min_commission
        self.open_commission, self.close_commission = open_commission, close_commission


class PerTrade:
    """旧写法 set_commission 用的手续费。公开文档写明：卖出的 0.0013 里已经包含千分之一的印花税。"""

    def __init__(self, buy_cost=0.0003, sell_cost=0.0013, min_cost=5):
        self.buy_cost, self.sell_cost, self.min_cost = buy_cost, sell_cost, min_cost


class PriceRelatedSlippage:
    def __init__(self, value=0.00246):
        self.value = value


class FixedSlippage(PriceRelatedSlippage):
    def __init__(self, value=0.0):
        super().__init__(value)


class MarketOrderStyle:
    def __init__(self, limit_price=None):
        pass


class _Log:
    def __init__(self, run):
        self._r = run

    def _write(self, level, args):
        self._r.write(level, " ".join(str(a) for a in args))

    def info(self, *a): self._write("info", a)
    def debug(self, *a): self._write("info", a)
    def warn(self, *a): self._write("warn", a)
    warning = warn
    def error(self, *a): self._write("error", a)
    def set_level(self, *a): pass


class Runner(Engine):
    """一次脚本回测。on_step(已跑天数, 总天数, 日期) 每天调用一次；它返回 False 就停下。"""

    def __init__(self, con, src: str, start: date, end: date, cash: float = 1_000_000.0,
                 costs: dict[str, rules.Costs] | None = None, panel: Panel | None = None,
                 params: dict | None = None, scale: float = 1.0, delist_zero: bool = False,
                 adj_mode: str = "hfq", limit_check: bool = True, t_plus_override: bool | None = None,
                 default_benchmark: str | None = None,
                 on_step: Callable[[int, int, date], bool | None] | None = None,
                 on_log: Callable[[date, str, str], None] | None = None):
        issues = lint.check(src)
        stop = [x for x in issues if not x.warn]
        if stop:
            raise ScriptError(stop[0].text, stop[0].line)
        texts, biggest = lint.literals(src)
        self.adj_mode = adj_mode
        self.default_benchmark = default_benchmark
        self.panel = panel or Panel(con, start, end, max(WARMUP, int(biggest * 1.2 * 1.6) + 30), adj_mode=adj_mode)
        super().__init__(PanelMarket(self.panel), SimpleNamespace(params=dict(params or {})), cash=cash, costs=costs,
                         start=start, end=end, limit_check=limit_check, t_plus_override=t_plus_override)
        self.src, self.scale, self.delist_zero = src, scale, delist_zero
        self.on_step, self.on_log = on_step, on_log
        self.jq = bool(re.search(r"\.XSH[GE]\b", src))
        self._norm: dict[str, str] = {}
        self.logs: list[tuple[date, str, str]] = []
        self.records: dict[str, list[tuple[date, float]]] = {}
        self.timers: list[tuple] = []
        self.queue: list = []
        self.universe: list[str] = []
        self.benchmark: str | None = None
        self.asked: str | None = None  # set_benchmark 里写的，数据里不一定有
        self.known: dict[str, str] = {}  # 名单表以外的名称（ETF、指数），由软件给
        self.volume_ratio: float | None = None
        self.own_costs: dict[str, OrderCost] = {}
        self.own_slip: dict[str | None, PriceRelatedSlippage] = {}
        self.orders: list[Order] = []
        self._selling = False
        self.dates = pd.DatetimeIndex(self.panel.days)
        self.today, self.phase, self.i = self.times[0], "before", self.panel.day_ix[self.times[0]]
        self.panel.add(c for c in (self.norm(t, None) for t in texts) if c)
        self.context = Context(self)

    # ---- 代码写法 ----
    def norm(self, code, default="raise"):
        """脚本写的代码 → 数据库里的代码。"""
        hit = self._norm.get(code)
        if hit:
            return hit
        if not isinstance(code, str):
            raise ScriptError(f"股票代码要写成文字，现在是 {code!r}")
        s = code.strip().replace(".XSHG", ".SH").replace(".XSHE", ".SZ")
        tries = [s]
        if re.fullmatch(r"\d{6}", s):
            a, b = (".SH", ".SZ") if s[0] in "569" or s[:2] == "11" else (".SZ", ".SH")
            tries = [s + a, s + b, s + ".BJ"]
        for t in tries:
            if t in self.panel.cut_off:
                raise ScriptError(CUT_OFF.format(t, self.panel.cut_off[t]))
            if t in self.panel.renamed:
                self.write("warn", f"{t} 后来改成了 {self.panel.renamed[t]}，这里按新代码算")
                t = self.panel.renamed[t]
            if t in self.panel.home:
                self._norm[code] = t
                return t
        if default != "raise":
            return default
        raise ScriptError(f"数据里没有 {code}")

    def out(self, code: str) -> str:
        return code.replace(".SH", ".XSHG").replace(".SZ", ".XSHE") if self.jq else code

    def need(self, codes) -> list[str]:
        got = [self._norm.get(c) or self.norm(c) for c in codes]
        new = [c for c in got if c not in self.panel.ix]
        if new:
            self.panel.add(new)
        return got

    def shown(self, c: str, i: int) -> str:
        """脚本看到的名称：有改名记录就是第 i 天的真名；没有的话是代码，前面标那天是不是 ST、退市。"""
        p = self.panel
        real = p.name_at(c, p.days[i])
        if real or p.home[c] != "daily":
            return real or self.out(c)
        k, j = p.at[i, p.ix[c]], p.ix[c]
        flag = lambda n: k >= 0 and p.field(n)[k, j] > 0
        return ("退市" if flag("is_delisting") else "ST" if flag("is_st") else "") + self.out(c)

    def name_of(self, code: str) -> str:
        """软件自己写说明时用的名称。名称表里是现在的名字，改名、ST、退市都是后来的事，不能给脚本；脚本用 shown。"""
        name = re.sub(r"^(S\*ST|SST|\*ST|ST|退市)|退$", "", (self.panel.basic.get(code) or ("",))[0] or "")
        return self.known.get(code) or name or self.out(code)

    # ---- 时间 ----
    @property
    def seen(self) -> int:
        """现在看得到的最后一天的行号。"""
        return self.i if self.phase == "after" else self.i - 1

    @property
    def previous(self) -> date:
        cal = self.panel.calendar
        k = bisect_right(cal, self.today) - 2
        return cal[k] if k >= 0 else self.today - timedelta(days=1)

    def last_price(self, code: str) -> float:
        p, j = self.panel, self.panel.ix[code]
        if self.phase == "open" and not np.isnan(p.m["open"][self.i, j]):
            return float(p.m["open"][self.i, j])
        k = self.i if self.phase != "before" else self.i - 1
        i = p.at[k, j] if k >= 0 else -1
        return float(p.m["close"][i, j]) if i >= 0 else float("nan")

    def write(self, level: str, text: str) -> None:
        if len(self.logs) < MAX_LOGS:
            self.logs.append((self.today, level, text))
            if self.on_log:
                self.on_log(self.today, level, text)
        elif len(self.logs) == MAX_LOGS:
            self.logs.append((self.today, "warn", f"日志超过 {MAX_LOGS} 行，后面的不再记录"))
            if self.on_log:
                self.on_log(*self.logs[-1])

    def unmarked_days(self) -> int:
        """从全市场里选股票时，有多少个交易日的数据没有退市整理期标记。"""
        if not re.search(r"\b(get_all_securities|get_fundamentals|is_delisting)\b", self.src):
            return 0
        if "is_delisting" not in self.panel._cols.get("daily", ()):
            return len(self.times)
        return self.panel.con.execute("SELECT count(DISTINCT trade_date) FROM daily WHERE is_delisting IS NULL AND trade_date BETWEEN ? AND ?",
                                      [self.times[0], self.times[-1]]).fetchone()[0]

    # ---- 取数据 ----
    def window(self, codes: list[str], field: str, count: int, skip: bool, fq: str | None, hi: int | None = None,
               lo: int | None = None) -> tuple[np.ndarray, np.ndarray]:
        """返回（行号, 数值[行 × 标的]）。skip=True 只用于一只：跳过停牌日。"""
        if field == "price":
            field = "close"
        if field not in FIELDS:
            raise ScriptError(f"没有 {field} 这个字段，能用的有：{'、'.join(sorted(FIELDS))}")
        p, hi = self.panel, self.seen if hi is None else hi
        js = np.array([p.ix[c] for c in codes], dtype=int)
        close = p.m["close"]
        if skip:
            a = lo if lo is not None else 0
            if lo is None and count < 200:  # 先看最近一段，不够再从头找
                a = max(0, hi + 1 - 2 * count - 10)
            rows = np.flatnonzero(~np.isnan(close[a:hi + 1, js[0]])) + a
            if lo is None:
                if len(rows) < count and a > 0:
                    rows = np.flatnonzero(~np.isnan(close[:hi + 1, js[0]]))
                rows = rows[-count:]
        else:
            rows = np.arange(max(0, hi - count + 1) if lo is None else lo, hi + 1)
        if not len(rows):
            return rows, np.empty((0, len(js)))
        if skip and len(js) == 1 and field in ("open", "high", "low", "close", "volume"):  # 逐只取数最常用，走快路
            j = js[0]
            v = p.field(field)[rows, j]
            if fq == "pre" and p.at[self.i, j] >= 0:
                k = p.m["factor"][rows, j] / p.m["factor"][p.at[self.i, j], j]
                v = v / k if field == "volume" else v * k
            if fq in ("pre", None):
                return rows, v[:, None]
        cell = np.ix_(rows, js)
        shut = np.isnan(close[cell])
        if field == "paused":
            return rows, shut.astype(float)
        if field == "avg":
            with np.errstate(invalid="ignore", divide="ignore"):
                v = p.field("money")[cell] / p.field("volume")[cell]
        else:
            v = p.field(field)[cell]
        f = p.m["factor"][cell]
        if shut.any():  # 停牌：价格用停牌前的收盘价，成交量是 0；上市前是空
            at = p.at[cell]
            far, jj = at.clip(0), np.broadcast_to(js, at.shape)
            f = np.where(at >= 0, p.m["factor"][far, jj], np.nan)
            fill = close[far, jj] if field in PRICE else f if field == "factor" else 0.0
            v = np.where(shut, np.where(at >= 0, fill, np.nan), v)
        if fq is None or (field not in PRICE and field not in ("volume", "factor")):
            return rows, v
        ratio = f
        if fq == "pre":
            ref = p.at[self.i, js]
            ratio = f / np.where(ref >= 0, p.m["factor"][ref.clip(0), js], np.nan)
        elif fq != "post":
            raise ScriptError(f"复权方式 fq 只能是 'pre'、'post' 或 None，现在是 {fq!r}")
        return rows, ratio if field == "factor" else v / ratio if field == "volume" else v * ratio

    @staticmethod
    def _unit(unit) -> int:
        u = {"daily": "1d", "day": "1d", "minute": "1m"}.get(str(unit), str(unit))
        if re.fullmatch(r"\d+d", u) and int(u[:-1]) > 0:
            return int(u[:-1])
        if re.fullmatch(r"\d+m", u):
            raise ScriptError(f"取 {unit} 的数据需要 1 分钟线，现在只有日线")
        raise ScriptError(f"不认识的时间单位 {unit!r}，日线写 '1d'")

    def _table(self, codes, field, count, step, skip, fq, hi=None, lo=None):
        if count is not None and (type(count) not in (int, np.int64) or count <= 0):
            raise ScriptError(f"天数要是大于 0 的整数，现在是 {count!r}")
        if step == 1:
            return self.window(codes, field, count, skip, fq, hi, lo)
        if field not in STD:
            raise ScriptError(f"合成多天的 K 线时，没有 {field} 这个字段")
        rows, v = self.window(codes, field, (count or 0) * step, skip, fq, hi, lo)
        k = len(rows) // step
        rows, v = rows[len(rows) - k * step:].reshape(k, step), v[len(v) - k * step:].reshape(k, step, len(codes))
        how = {"open": v[:, 0], "close": v[:, -1], "high": v.max(axis=1), "low": v.min(axis=1)} if k else {}
        return rows[:, -1] if k else rows[:, 0:0].ravel(), how.get(field, v.sum(axis=1)) if k else np.empty((0, len(codes)))

    def attribute_history(self, security, count, unit="1d", fields=STD, skip_paused=True, df=True, fq="pre"):
        code, step = self.need([security]), self._unit(unit)
        fields = [fields] if isinstance(fields, str) else list(fields)
        got = {f: self._table(code, f, count, step, skip_paused, fq) for f in fields}
        if not df:
            return {f: v[:, 0] for f, (_, v) in got.items()}
        return pd.DataFrame(np.hstack([v for _, v in got.values()]), index=self.dates[got[fields[0]][0]], columns=list(got), copy=False)

    def history(self, count, unit="1d", field="avg", security_list=None, df=True, skip_paused=False, fq="pre"):
        names = self.context.universe if security_list is None else [security_list] if isinstance(security_list, str) else list(security_list)
        codes, step = self.need(names), self._unit(unit)
        if skip_paused and len(codes) > 1:
            if df:
                raise ScriptError("一次取多只时不能跳过停牌日，请写 skip_paused=False")
            return {n: self._table([c], field, count, step, True, fq)[1][:, 0] for n, c in zip(names, codes)}
        rows, v = self._table(codes, field, count, step, skip_paused, fq)
        return pd.DataFrame(v, index=self.dates[rows], columns=names) if df else {n: v[:, k] for k, n in enumerate(names)}

    def _row(self, d, what: str) -> int:
        """日期 → 当天或之前最近一个交易日的行号。晚于现在看得到的，直接报错。"""
        try:
            d = pd.Timestamp(d).date()
        except Exception:
            raise ScriptError(f"{what} 看不懂：{d!r}，请写成 '2024-01-31'")
        if d > self.today or (d == self.today and self.phase != "after"):
            now = f"{self.today} {AT[self.phase]:%H:%M}"
            raise ScriptError(f"{what} 是 {d}，但脚本运行到 {now}，这一天的收盘数据还不知道")
        return bisect_right(self.panel.days, d) - 1

    def _span(self, start_date, end_date, count):
        if count is not None and start_date is not None:
            raise ScriptError("start_date 和 count 只能写一个")
        if count is None and start_date is None:
            raise ScriptError("要写 start_date 或 count，说明取多长")
        hi = self.seen if end_date is None else self._row(end_date, "end_date")
        if start_date is None:
            return hi, None
        d = pd.Timestamp(start_date).date()
        if d < self.panel.days[0] and any(c < self.panel.days[0] for c in self.panel.first.values()):
            raise ScriptError(f"start_date 是 {d}，太早了，这次只读了 {self.panel.days[0]} 以后的数据")
        return hi, int(np.searchsorted(self.dates.values, np.datetime64(d)))

    def get_price(self, security, start_date=None, end_date=None, frequency="daily", fields=None, skip_paused=False,
                  fq="pre", count=None, panel=True, fill_paused=True):
        one = isinstance(security, str)
        names = [security] if one else list(security)
        codes, step = self.need(names), self._unit(frequency)
        fs = STD if fields is None else [fields] if isinstance(fields, str) else list(fields)
        hi, lo = self._span(start_date, end_date, count)

        def grid(f, cs):
            rows, v = self._table(cs, f, count, step, skip_paused, fq, hi, lo)
            if not fill_paused and step == 1 and f != "paused":
                v = np.where(np.isnan(self.panel.m["close"][np.ix_(rows, [self.panel.ix[c] for c in cs])]), np.nan, v)
            return rows, v

        if one:
            got = {f: grid(f, codes) for f in fs}
            return pd.DataFrame({f: v[:, 0] for f, (_, v) in got.items()}, index=self.dates[got[fs[0]][0]], columns=fs)
        if skip_paused:
            if panel:
                raise ScriptError("一次取多只又要跳过停牌日时，请加上 panel=False")
            parts = []
            for n, c in zip(names, codes):
                got = {f: grid(f, [c]) for f in fs}
                parts.append(pd.DataFrame({"time": self.dates[got[fs[0]][0]], "code": n, **{f: v[:, 0] for f, (_, v) in got.items()}}))
            return pd.concat(parts, ignore_index=True)
        got = {f: grid(f, codes) for f in fs}
        idx = self.dates[got[fs[0]][0]]
        if panel:  # 旧写法 df['close'][代码]：用两层列名做出同样的取法
            return pd.concat({f: pd.DataFrame(v, index=idx, columns=names) for f, (_, v) in got.items()}, axis=1)
        return pd.DataFrame({"time": np.tile(idx.values, len(names)), "code": np.repeat(names, len(idx)),
                             **{f: v.T.ravel() for f, (_, v) in got.items()}})

    def get_bars(self, security, count, unit="1d", fields=("date", "open", "high", "low", "close"), include_now=False,
                 end_dt=None, fq_ref_date=0, df=False):
        if include_now:
            raise ScriptError("只有日线时，include_now 不能是 True")
        if fq_ref_date not in (0, None):
            raise ScriptError("fq_ref_date 这一版只支持不写或者 None")
        fs = [fields] if isinstance(fields, str) else list(fields)
        fq, step = "pre" if fq_ref_date == 0 else None, self._unit(unit)
        hi = self.seen if end_dt is None else self._row(end_dt, "end_dt")

        def one(name):
            code = self.need([name])
            rows = self._table(code, "close", count, step, True, fq, hi)[0]
            t = pd.DataFrame({f: [self.panel.days[r] for r in rows] if f == "date" else
                              self._table(code, f, count, step, True, None if f == "factor" else fq, hi)[1][:, 0] for f in fs})
            return t if df else t.to_records(index=False)

        if isinstance(security, str):
            return one(security)
        out = {s: one(s) for s in security}
        return pd.concat(out) if df else out

    def _listed(self, c: str) -> date:
        return self.panel.listed.get(c) or self.panel.basic.get(c, (None, None))[1] or self.panel.first[c]

    def _alive(self, c: str, day: date) -> bool:
        """这一天已经上市、还没退市。名单表里没有的，最后一天有行情之后就算不在了。"""
        p = self.panel
        gone = p.basic[c][2] if c in p.basic else p.last[c] if p.basic and p.home[c] == "daily" else None
        return self._listed(c) <= day and (gone is None or day <= gone)

    def get_all_securities(self, types=("stock",), date=None):
        types = [types] if isinstance(types, str) else list(types) or ["stock"]
        i = self.seen if date is None else self._row(date, "date")
        day = self.panel.days[i] if i >= 0 else self.previous
        p, rows = self.panel, []
        for t in types:
            table = {"stock": "daily", "etf": "fund_daily", "index": "index_daily"}.get(t)
            if table is None:
                raise ScriptError(f"这一版没有 {t} 这类标的，能用的有：stock、etf、index")
            if table == "daily":
                p.add(p.all_of(table))
            for c in p.all_of(table):
                if self._alive(c, day):
                    # 退市日期是事后才知道的，不能给脚本：还在名单里的，一律写没有退市
                    rows.append((self.out(c), self.shown(c, max(i, 0)), c.split(".")[0], self._listed(c), _FAR, t))
        return pd.DataFrame([r[1:] for r in rows], index=[r[0] for r in rows],
                            columns=["display_name", "name", "start_date", "end_date", "type"])

    def get_security_info(self, code, date=None):
        c = self.need([code])[0]
        gone = self.panel.basic.get(c, (None, None, None))[2]
        kind = {"daily": "stock", "fund_daily": "etf", "index_daily": "index"}[self.panel.home[c]]
        return SimpleNamespace(code=self.out(c), display_name=self.shown(c, self.i), name=c.split(".")[0], type=kind,
                               start_date=self._listed(c), end_date=gone if gone and gone < self.today else _FAR)

    def get_extras(self, info, security_list, start_date=None, end_date=None, df=True, count=None):
        if info != "is_st":
            raise ScriptError(f"get_extras 这一版只支持 'is_st'，现在是 {info!r}")
        names = [security_list] if isinstance(security_list, str) else list(security_list)
        codes = self.need(names)
        hi, lo = self._span(start_date, end_date, count)
        lo = max(0, hi - count + 1) if lo is None else lo
        v = self.panel.field("is_st")[lo:hi + 1, [self.panel.ix[c] for c in codes]] > 0
        return pd.DataFrame(v, index=self.dates[lo:hi + 1], columns=names) if df else {n: v[:, k] for k, n in enumerate(names)}

    def get_trade_days(self, start_date=None, end_date=None, count=None):
        cal = self.panel.calendar
        e = pd.Timestamp(end_date).date() if end_date is not None else self.today
        days = cal[:bisect_right(cal, e)]
        if count is not None:
            return np.array(days[-count:])
        s = pd.Timestamp(start_date).date() if start_date is not None else cal[0]
        return np.array([d for d in days if d >= s])

    def _valuation(self, codes: list[str], i: int) -> pd.DataFrame:
        js = np.array([self.panel.ix[c] for c in codes], dtype=int)
        out = {"code": [self.out(c) for c in codes], "day": self.panel.days[i]}
        at = p.at[i, js] if (p := self.panel) and i >= 0 else np.full(len(js), -1)
        for src, (name, k) in VALUATION.items():
            v = self.panel.field(src)[at.clip(0), js] * k
            out[name] = np.where(at >= 0, v, np.nan)
        return pd.DataFrame(out)

    def get_valuation(self, security, start_date=None, end_date=None, fields=None, count=None):
        codes = self.need([security] if isinstance(security, str) else security)
        if start_date is None and count is None:
            count = 1
        hi, lo = self._span(start_date, end_date, count)
        lo = max(0, hi - count + 1) if lo is None else lo
        fs = [fields] if isinstance(fields, str) else list(fields or [n for n in _Valuation.names if n not in ("code", "day")])
        for f in fs:
            getattr(_Valuation(), f)
        got = pd.concat([self._valuation(codes, i) for i in range(lo, hi + 1)], ignore_index=True)
        return got[["code", "day"] + [f for f in fs if f not in ("code", "day")]]

    def get_fundamentals(self, query_object, date=None, statDate=None):
        if statDate is not None:
            raise ScriptError("statDate 是查财务报表用的，软件里没有财务报表")
        i = self.seen if date is None else self._row(date, "date")
        q, p = query_object, self.panel
        stocks = p.all_of("daily")
        p.add(stocks)
        t = self._valuation(stocks, i)
        # 当时已经上市、还没退市的
        day = p.days[i]
        t = t[[p.first[c] <= day and self._alive(c, day) for c in stocks]]
        for w in q.where:
            t = t[w.f(t)]
        if q.sort:
            t = t.sort_values([s[0] for s in q.sort], ascending=[s[1] for s in q.sort], kind="stable")
        return t[q.cols].head(q.n if q.n is not None else 5000).reset_index(drop=True)

    # ---- 下单 ----
    def _costs(self, spec):
        c = super()._costs(spec)
        kinds = {"stock": "stock", "etf": "fund"}.get(spec.kind)
        own = self.own_costs.get(kinds)
        if own:
            c = replace(c, commission_rate=own.close_commission if self._selling else own.open_commission,
                        min_commission=own.min_commission, stamp=own.close_tax)
        slip = self.own_slip.get(kinds) or self.own_slip.get(None)
        if isinstance(slip, FixedSlippage):
            c = replace(c, slippage=0.0, slip_abs=slip.value / 2)
        elif slip:
            c = replace(c, slippage=slip.value / 2)
        return replace(c, scale=c.scale * self.scale)

    def _order(self, how: str, security, x, style=None, side="long", pindex=0, close_today=False, tag: str = "", reason: str = ""):
        if side != "long":
            raise ScriptError("这一版只支持买入和卖出，不支持做空")
        if pindex != 0:
            raise ScriptError(lint.not_yet("set_subportfolios"))
        if style is not None and not isinstance(style, MarketOrderStyle):
            raise ScriptError(lint.not_yet("LimitOrderStyle"))
        code = self.need([security])[0]
        if self.market.specs[code].kind == "index":
            raise ScriptError(f"{security} 是指数，不能直接买卖")
        if x is None or not math.isfinite(x):
            raise ScriptError(f"{security} 的下单数量是空的，可能是前面算出了空值")
        if self.phase == "after":
            self.write("warn", f"{self.name_of(code)} 是收盘后下的单，不会成交")
            return None
        line = _line()
        tag_s = str(tag or "").strip()
        reason_s = str(reason or tag or "").strip()
        if self.phase == "before":
            o = Order(self, code, x if how in ("order", "target") else 0)
            self.queue.append((o, how, code, x, line, tag_s, reason_s))
            return o
        return self._deal(how, code, float(x), line, tag=tag_s, reason=reason_s)

    def _deal(self, how, code, x, line, o: Order | None = None, tag: str = "", reason: str = ""):
        b, spec = self.market.tradable(code, self.today), self.market.specs[code]
        lot = spec.lot
        p = self.pos.get(code)
        held = p.qty if p else 0.0
        px = b.open if b else self.last_price(code)
        buy = sell = value = None  # 买多少股 / 卖多少股（inf 是全部）/ 最多花多少钱
        if how in ("order", "target"):
            d = x - held if how == "target" else x
            if d > 0:
                buy = d
            else:
                sell = math.inf if how == "target" and x <= 0 else -d
        else:
            d = x - held * px if how == "target_value" else x
            if d > 0:
                value = d
            else:
                sell = math.inf if how == "target_value" and x <= 0 else -d / px
        cap = None
        if self.volume_ratio is not None and b:
            cap = self.panel.field("volume")[self.i, self.panel.ix[code]] * self.volume_ratio
        if sell is not None:
            qty = min(sell, held, math.inf if cap is None else cap)
            if held <= EPS or (qty < held - EPS and qty < lot - EPS):
                return None if o is None else o._done(None)
            side, args = "sell", {"qty": None if qty >= held - EPS else qty}
        else:
            small = buy < lot - EPS if buy is not None else b is not None and value < b.open * lot
            if small and how.startswith("target") and held > EPS:
                return None if o is None else o._done(None)  # 已经差不多了，不用动
            if small and buy is not None:
                self.write("warn", f"{self.name_of(code)} 没买到：{buy:g} 股太少，{spec.board}一次至少买 {lot} 股")
                return None if o is None else o._done(None)
            qty = min(buy if buy is not None else math.inf, math.inf if cap is None else cap)
            side, args = "buy", {"value": value, "qty": None if qty == math.inf else qty}
        o = o or Order(self, code, 0)
        self._selling = side == "sell"
        final_reason = reason or tag or f"脚本第 {line} 行"
        final_tag = tag or engine._derive_tag(final_reason)
        tr = self._fill(self.today, engine.Order(code, side, self.today, final_reason, tag=final_tag, line=line, **args))
        if tr.status == "rejected" and tr.note.startswith("停牌") and not self._alive(code, self.today):
            tr.note = "还没上市，不能买卖" if self.today < self._listed(code) else "已经退市，不能买卖"
        self.trades.append(tr)
        if code in self.pos and abs(self.pos[code].qty) <= EPS:
            del self.pos[code]
        if tr.status != "filled":
            self.write("warn", f"{self.name_of(code)} 没{'买到' if side == 'buy' else '卖出'}：{tr.note}")
        o._done(tr)
        self.orders.append(o)
        return o if tr.status == "filled" or b else None

    def _delisted(self, t: date) -> None:
        """手里的股票退市了：退市后的第一个交易日，按最后一个收盘价折成现金。不然钱会一直卡着，还一直算在总资金里。"""
        p = self.panel
        for code, pos in list(self.pos.items()):
            name, _, gone = p.basic.get(code, ("退", None, None))
            if gone is None and p.basic and p.home[code] == "daily" and "退" in (name or ""):
                # 名单里没有这只，或者名字里带「退」却没写日期：最后一天有行情就是退市日。
                # 名单里没有、但离数据最后一天还不到 1 年的，可能只是停牌很久，不当成退市
                if code in p.basic or (max(p.last.values()) - p.last[code]).days >= 365:
                    gone = p.last[code]
            if gone is None or t <= gone or t <= p.last[code]:
                continue
            px = 0.0 if self.delist_zero else self.market.last_bar(code, t).close
            self.cash += pos.qty * px
            self.trades.append(engine.Trade(t, code, "sell", "delisted", "退市", price=px, qty=pos.qty, amount=pos.qty * px,
                                            action="退市", note="已退市，按最后一个收盘价折成现金"))
            self.write("warn", f"{self.name_of(code)} 已退市，按最后一个收盘价折成现金 {pos.qty * px:,.0f} 元")
            del self.pos[code]

    # ---- 定时 ----
    def _timer(self, kind, func, nth, at, force):
        phase = lint.phase_of(at)
        if phase is None:
            raise ScriptError(lint.need_minutes(at))
        self.timers.append((kind, func, nth, phase, force))

    def _due(self, kind, nth, force) -> bool:
        if kind == "daily":
            return True
        key = (lambda d: (d.year, d.month)) if kind == "monthly" else (lambda d: d.isocalendar()[:2])
        cal, first = self.panel.calendar, self.times[0]
        k = bisect_right(cal, self.today) - 1
        a = b = k
        while a > 0 and key(cal[a - 1]) == key(self.today) and cal[a - 1] >= first:
            a -= 1  # 第一个月从回测开始那天数起
        while b + 1 < len(cal) and key(cal[b + 1]) == key(self.today):
            b += 1
        n = b - a + 1
        want = nth - 1 if nth > 0 else n + nth
        if not 0 <= want < n:
            if not force:
                return False
            want = min(max(want, 0), n - 1)
        return k - a == want

    # ---- 运行 ----
    def _names(self) -> dict:
        def named(first, how):  # 参数名要和常见写法一致，同时支持 tag / reason 归因标签
            def f(security, style=None, side="long", pindex=0, close_today=False, tag="", reason="", **k):
                if len(k) != 1 or first not in k:
                    raise ScriptError(f"下单要写股票和{'股数' if first == 'amount' else '金额'}")
                return self._order(how, security, k[first], style, side, pindex, close_today, tag=tag, reason=reason)
            return lambda security, *a, **k: f(security, **k) if not a else self._order(how, security, *a, **k)

        def absent(text):
            def f(*a, **k):
                raise ScriptError(text)
            return f

        def set_option(name, value):
            if name == "use_real_price":
                if not value:
                    self.write("warn", "use_real_price 写的是 False，这里总是按真实价格成交")
            elif name == "order_volume_ratio":
                self.volume_ratio = float(value)
            elif name != "avoid_future_data":
                self.write("warn", f"set_option 的 {name} 没有用到，已跳过")

        def set_order_cost(cost, type, ref=None):
            if ref is not None or cost.open_tax:
                raise ScriptError("set_order_cost 这一版不支持 ref 和买入时的税")
            self.own_costs[type] = cost

        def set_commission(object):
            if not isinstance(object, PerTrade):
                raise ScriptError("set_commission 里要写 PerTrade(…)，也可以改用 set_order_cost")
            self.own_costs["stock"] = self.own_costs["fund"] = OrderCost(
                open_commission=object.buy_cost, close_commission=object.sell_cost, min_commission=object.min_cost)

        def set_slippage(object, type=None, ref=None):
            if ref is not None:
                raise ScriptError("set_slippage 这一版不支持 ref")
            self.own_slip[type] = object

        def set_benchmark(security):
            if not isinstance(security, str):
                raise ScriptError("set_benchmark 这一版只支持写一个代码")
            self.asked = security
            self.benchmark = self.norm(security, None)
            if self.benchmark is None:
                self.write("warn", f"数据里没有 {security}，结果页不和它比")

        def set_universe(security_list):
            self.universe = self.need(security_list)

        def record(**kw):
            for k, v in kw.items():
                self.records.setdefault(k, []).append((self.today, float(v)))

        def query(*what):
            return _Query(*what)

        ns = {
            "__name__": "__main__", "g": SimpleNamespace(), "log": _Log(self), "pd": pd, "np": np,
            "print": lambda *a, sep=" ", **k: self.write("info", sep.join(str(x) for x in a)),
            "run_daily": lambda func, time="9:30", reference_security=None: self._timer("daily", func, 1, time, True),
            "run_weekly": lambda func, weekday, time="9:30", reference_security=None, force=True: self._timer("weekly", func, weekday, time, force),
            "run_monthly": lambda func, monthday, time="9:30", reference_security=None, force=True: self._timer("monthly", func, monthday, time, force),
            "unschedule_all": self.timers.clear,
            "order": named("amount", "order"), "order_target": named("amount", "target"),
            "order_value": named("value", "value"), "order_target_value": named("value", "target_value"),
            "get_open_orders": lambda: {}, "get_orders": lambda: dict(enumerate(self.orders)),
            "get_trades": lambda: {k: o for k, o in enumerate(self.orders) if o.filled},
            "attribute_history": self.attribute_history, "history": self.history, "get_price": self.get_price,
            "get_bars": self.get_bars, "get_current_data": lambda: _CurrentData(self),
            "get_all_securities": self.get_all_securities, "get_security_info": self.get_security_info,
            "get_extras": self.get_extras, "get_trade_days": self.get_trade_days,
            "get_all_trade_days": lambda: np.array(self.panel.calendar),
            "get_valuation": self.get_valuation, "get_fundamentals": self.get_fundamentals, "query": query,
            "valuation": _Valuation(), "or_": _join("__or__"), "and_": _join("__and__"),
            "normalize_code": lambda c: self.out(self.norm(c)) if isinstance(c, str) else [self.out(self.norm(x)) for x in c],
            "set_benchmark": set_benchmark, "set_order_cost": set_order_cost, "set_slippage": set_slippage,
            "set_option": set_option, "set_universe": set_universe, "record": record,
            "set_commission": set_commission, "PerTrade": PerTrade, "OrderCost": OrderCost, "PriceRelatedSlippage": PriceRelatedSlippage, "FixedSlippage": FixedSlippage,
            "MarketOrderStyle": MarketOrderStyle,
            # 很多脚本不写 import 就直接用这几个
            "datetime": datetime_module, "timedelta": timedelta, "math": math, "isnan": np.isnan, "mean": np.mean,
            "enable_profile": lambda: self.write("warn", "enable_profile 是平台的性能分析，这里没有，已跳过"),
        }
        ns.update({n: absent(lint.no_data(n)) for n in lint.NO_DATA})
        ns.update({n: absent(lint.not_yet(n)) for n in lint.NOT_YET})
        return ns

    def _call(self, f, *a) -> None:
        try:
            f(*a)
        except Stopped:
            raise
        except Exception as e:
            raise _explain(e) from e

    def run(self) -> Result:
        ns = self._names()
        jq = types.ModuleType("jqdata")
        jq.__dict__.update({k: v for k, v in ns.items() if not k.startswith("__") and k != "print"})
        kuanke = types.ModuleType("kuanke")
        kuanke.user_space_api = jq  # 公开文档里的另一种导入写法，里面是同样的函数
        mine = {"jqdata": jq, "kuanke": kuanke, "kuanke.user_space_api": jq}
        old = {k: sys.modules.get(k) for k in mine}
        sys.modules.update(mine)
        try:
            code = compile(self.src, FILE, "exec")
            self._call(lambda: exec(code, ns))
            for k, v in self.strategy.params.items():  # 体检改参数：在 initialize 之前换掉开头的数字
                ns[k] = v
            if "initialize" in ns:
                self._call(ns["initialize"], self.context)
            if self.benchmark is None and self.default_benchmark and self.default_benchmark != "hold":
                self.benchmark = self.norm(self.default_benchmark, None)
            rank = {"monthly": 0, "weekly": 1, "daily": 2}
            extra = {"before": [("before_trading_start", 1)], "open": [("on_bar", 2), ("handle_data", 2)], "after": [("after_trading_end", 1)]}
            for k, t in enumerate(self.times):
                self.today, self.i, self.orders = t, self.panel.day_ix[t], []
                self._corporate(t)
                self._delisted(t)
                for ph in ("before", "open", "after"):
                    self.phase = ph
                    if ph == "open":
                        waiting, self.queue = self.queue, []
                        for o, how, c, x, line, tag_s, reason_s in waiting:
                            self._deal(how, c, float(x), line, o, tag=tag_s, reason=reason_s)
                    for kind, f, nth, at, force in sorted(self.timers, key=lambda x: rank[x[0]]):
                        if at == ph and self._due(kind, nth, force):
                            self._call(f, self.context)
                    for name, n in extra[ph]:
                        if name in ns:
                            self._call(ns[name], self.context, *([_Data(self)] if n == 2 else []))
                self.equity.append((t, self._value(t)[0]))
                if self.on_step and self.on_step(k + 1, len(self.times), t) is False:
                    raise Stopped()
            if "on_strategy_end" in ns:
                self._call(ns["on_strategy_end"], self.context)
        finally:
            for k, v in old.items():
                if v is None:
                    sys.modules.pop(k, None)
                else:
                    sys.modules[k] = v
        return Result(self.trades, self.equity, self.cash0, self.times[0], self.times[-1], dict(self.strategy.params))


class _Data(dict):
    def __init__(self, run):
        super().__init__()
        self._r = run

    def __missing__(self, k):
        self[k] = v = _BarData(self._r, self._r.need([k])[0])
        return v


_FAR = date(2200, 1, 1)
