"""回测体检：五项检查，说明结果有多可靠，不说该不该买。

状态只有四种：pass 通过、fail 没通过、na 不适用、few 样本不足。
「赚钱」指总收益大于 0。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from . import rules, strategies
from .engine import Engine, Market, day_of
from .metrics import round_trips, summarize
from .rules import Costs

PASS, FAIL, NA, FEW = "pass", "fail", "na", "few"
MIN_TRIPS_TOP3 = 10
MIN_TRIPS_HALF = 3
MIN_DAYS_SPLIT = 480
PARAM_STEP = 0.2
MAX_DELIST_LOSS = 0.1  # 退市的股票按 0 算，期末少了 10% 以上算没通过


@dataclass
class Item:
    key: str
    title: str
    status: str
    text: str
    numbers: dict = field(default_factory=dict)


@dataclass
class Health:
    profitable: bool
    items: list[Item]

    @property
    def checked(self) -> int:
        return sum(i.status in (PASS, FAIL) for i in self.items)

    @property
    def passed(self) -> int:
        return sum(i.status == PASS for i in self.items)

    def headline(self) -> str:
        head = f"能检查的 {self.checked} 项里通过 {self.passed} 项"
        return head if self.profitable else "这个规则在这段时间没赚钱。" + head


def _pct(x: float) -> str:
    return f"{x * 100:.1f}%"


def _costs_for(market: Market, costs) -> dict:
    kind = next(iter(market.specs.values())).kind
    base = costs if isinstance(costs, Costs) else (costs or {}).get(kind, rules.DEFAULT_COSTS[kind])
    return base


def _run(market, template, params, cash, costs, start, end, lots):
    res = Engine(market, strategies.make(template)(params), cash=cash, costs=costs, start=start, end=end, lots=lots).run()
    return res, summarize(res, market)


def check(market: Market, template: str, params: dict, cash: float | None = None,
          costs: Costs | None = None, start: date | None = None, end: date | None = None,
          lots: int = rules.DEFAULT_LOTS) -> Health:
    costs = _costs_for(market, costs)
    code = params["code"]
    spec = market.specs[code]

    def run(change=None, a=start, b=end, doubled=False):
        r, sm = _run(market, template, {**params, **(change or {})}, cash, costs.doubled() if doubled else costs, a, b, lots)
        return r, sm, round_trips(r, market)

    first = run()
    s = first[1]

    # 1 跑赢一直拿着不动了吗
    _, bh = _run(market, "buy_hold", {"code": code}, cash, costs, start, end, lots)
    how = f"同样最多 {lots} 手、名义金额不超过本金，一直做多主力连续" if spec.kind == "future" else "第一天开盘买入一直拿到最后"
    same = template == "buy_hold"
    hold = Item("hold", "跑赢一直拿着不动了吗", NA if same else PASS if s.total_return >= bh.total_return else FAIL,
                      "这个规则就是一直拿着，不用和自己比。" if same else
                      f"这个规则总收益 {_pct(s.total_return)}，最多回落 {_pct(s.max_drawdown)}；"
                      f"{how}总收益 {_pct(bh.total_return)}，最多回落 {_pct(bh.max_drawdown)}。",
                      {"rule": s.total_return, "hold": bh.total_return,
                       "rule_dd": s.max_drawdown, "hold_dd": bh.max_drawdown})
    cls = strategies.TEMPLATES[template]
    numbers = {n: params.get(n, getattr(cls, "defaults", {}).get(n)) for n in getattr(cls, "numeric", ())}
    return _judge(run, first, hold, numbers, spec.stamp, "这个规则没有可以改的数字。")


def check_script(run, first, numbers: dict, bench: tuple[str, float, float] | None,
                 zero: tuple[int, float] | None = None, asked: str | None = None) -> Health:
    """写 Python 的体检。run(改动的参数, 开始, 结束, 成本翻倍) → (结果, 汇总, 完整交易)；bench：(名称, 总收益, 最多回落)；
    zero：(碰到几次退市, 退市的股票按 0 算的期末)，没碰到是 None；asked：脚本里写的比较对象。"""
    s = first[1]
    title = "跑赢你写的那个比较对象了吗"
    if bench is None:
        hold = Item("hold", title, NA, f"脚本里写了和 {asked} 比，可是数据里没有它，或者回测开始时它还没有行情。" if asked else
                    "脚本里没写和谁比。写上 set_benchmark('代码')，这里就会比。",
                    {"rule": s.total_return, "hold": None, "rule_dd": s.max_drawdown, "hold_dd": None})
    else:
        name, ret, dd = bench
        hold = Item("hold", title, PASS if s.total_return >= ret else FAIL,
                    f"这个脚本总收益 {_pct(s.total_return)}，最多回落 {_pct(s.max_drawdown)}；"
                    f"同一段时间{name}涨跌 {_pct(ret)}，最多回落 {_pct(dd)}。",
                    {"rule": s.total_return, "hold": ret, "rule_dd": s.max_drawdown, "hold_dd": dd})
    h = _judge(run, first, hold, numbers, True, "脚本开头没有写成「大写名字 = 数字」的参数，没有可以改的数字。")
    if zero is None:
        st, text, nums = NA, "手里的股票没有碰到退市。", {"times": 0, "final": None}
    else:
        times, final = zero
        st = PASS if final >= s.final * (1 - MAX_DELIST_LOSS) else FAIL
        text = f"碰到 {times} 次退市。这些股票按最后收盘价算，期末 {s.final:,.0f} 元；按 0 算，期末 {final:,.0f} 元。"
        nums = {"times": times, "final": final}
    h.items.append(Item("delist", "手里的股票退市", st, text, nums))
    return h


def _judge(run, first, hold: Item, numbers: dict, stamp: bool, no_numbers: str) -> Health:
    res, s, trips = first
    ok = s.total_return > 0
    items = [hold]

    # 2 去掉赚得最多的三笔，还剩多少
    if len(trips) < MIN_TRIPS_TOP3:
        st, text = FEW, f"一共 {len(trips)} 笔完整交易，少于 {MIN_TRIPS_TOP3} 笔，看不出来。"
        rest = None
    elif not ok:
        st, text, rest = NA, "原结果没赚钱，这项不用看。", None
    else:
        top = sorted(trips, key=lambda r: r.pnl, reverse=True)[:3]
        rest = sum(r.pnl for r in trips) - sum(r.pnl for r in top)
        st = PASS if rest > 0 else FAIL
        text = f"{len(trips)} 笔完整交易，去掉盈利最多的 3 笔，剩下合计 {rest:,.0f} 元。"
    items.append(Item("top3", "去掉赚得最多的三笔，还剩多少", st, text, {"trips": len(trips), "rest": rest}))

    # 3 参数改一点点，结果还在吗
    variants = []
    for name, v in numbers.items():
        if not v:
            continue  # 0 表示这一项没用上
        d = max(1, round(abs(v) * PARAM_STEP))
        for nv in (v - d, v + d):
            if nv > 0:
                variants.append((name, nv, run({name: nv})[1].total_return))
    if not ok:
        st, text = NA, "原结果没赚钱，这项不用看。"
    elif not variants:
        st, text = NA, no_numbers
    else:
        lo, hi = min(v[2] for v in variants), max(v[2] for v in variants)
        st = PASS if lo > 0 else FAIL
        text = f"每个数字分别加减 {int(PARAM_STEP * 100)}%，一共重跑 {len(variants)} 次，总收益在 {_pct(lo)} 到 {_pct(hi)} 之间。"
    items.append(Item("params", "参数改一点点，结果还在吗", st, text,
                      {"variants": [{"param": n, "value": v, "return": r} for n, v, r in variants]}))

    # 4 换一段时间，还行吗
    days = sorted({day_of(t) for t, _ in res.equity})  # 分钟线也按交易日分
    if len(days) < MIN_DAYS_SPLIT:
        st, text, halves = FEW, f"这段时间只有 {len(days)} 个交易日，不到 2 年，不分两半看。", []
    else:
        mid = len(days) // 2
        halves = []
        for a, b in ((days[0], days[mid - 1]), (days[mid], days[-1])):
            _, hs, ts = run(None, a, b)
            halves.append((a, b, hs.total_return, len(ts)))
        if any(h[3] < MIN_TRIPS_HALF for h in halves):
            st = FEW
            text = f"前后两半的完整交易分别是 {halves[0][3]} 笔和 {halves[1][3]} 笔，有一半少于 {MIN_TRIPS_HALF} 笔，看不出来。"
        else:
            st = PASS if all(h[2] > 0 for h in halves) else FAIL
            text = (f"前一半（{halves[0][0]} 到 {halves[0][1]}）总收益 {_pct(halves[0][2])}；"
                    f"后一半（{halves[1][0]} 到 {halves[1][1]}）总收益 {_pct(halves[1][2])}。")
    items.append(Item("split", "换一段时间，还行吗", st, text,
                      {"halves": [{"from": str(a), "to": str(b), "return": r, "trips": n} for a, b, r, n in halves]}))

    # 5 交易成本翻倍
    dbl = run(doubled=True)[1]
    if not ok:
        st, text = NA, "原结果没赚钱，这项不用看。"
    else:
        st = PASS if dbl.total_return > 0 else FAIL
        text = f"佣金{'、印花税' if stamp else ''}、滑点都翻倍后，总收益从 {_pct(s.total_return)} 变成 {_pct(dbl.total_return)}。"
    items.append(Item("costs", "交易成本翻倍，还剩多少", st, text, {"doubled": dbl.total_return}))
    return Health(ok, items)
