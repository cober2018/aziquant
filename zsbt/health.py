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
    res, s = _run(market, template, params, cash, costs, start, end, lots)
    trips = round_trips(res, market)
    ok = s.total_return > 0
    items: list[Item] = []

    # 1 跑赢一直拿着不动了吗
    _, bh = _run(market, "buy_hold", {"code": code}, cash, costs, start, end, lots)
    how = f"同样最多 {lots} 手、名义金额不超过本金，一直做多主力连续" if spec.kind == "future" else "第一天开盘买入一直拿到最后"
    same = template == "buy_hold"
    items.append(Item("hold", "跑赢一直拿着不动了吗", NA if same else PASS if s.total_return >= bh.total_return else FAIL,
                      "这个规则就是一直拿着，不用和自己比。" if same else
                      f"这个规则总收益 {_pct(s.total_return)}，最多回落 {_pct(s.max_drawdown)}；"
                      f"{how}总收益 {_pct(bh.total_return)}，最多回落 {_pct(bh.max_drawdown)}。",
                      {"rule": s.total_return, "hold": bh.total_return,
                       "rule_dd": s.max_drawdown, "hold_dd": bh.max_drawdown}))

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
    cls = strategies.TEMPLATES[template]
    variants = []
    for name in getattr(cls, "numeric", ()):
        v = params.get(name, getattr(cls, "defaults", {}).get(name))
        if not v:
            continue  # 0 表示这一项没用上
        d = max(1, round(abs(v) * PARAM_STEP))
        for nv in (v - d, v + d):
            if nv > 0:
                variants.append((name, nv, _run(market, template, {**params, name: nv}, cash, costs, start, end, lots)[1].total_return))
    if not ok:
        st, text = NA, "原结果没赚钱，这项不用看。"
    elif not variants:
        st, text = NA, "这个规则没有可以改的数字。"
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
            r, hs = _run(market, template, params, cash, costs, a, b, lots)
            halves.append((a, b, hs.total_return, len(round_trips(r, market))))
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
    _, dbl = _run(market, template, params, cash, costs.doubled(), start, end, lots)
    if not ok:
        st, text = NA, "原结果没赚钱，这项不用看。"
    else:
        st = PASS if dbl.total_return > 0 else FAIL
        text = f"佣金{'、印花税' if spec.stamp else ''}、滑点都翻倍后，总收益从 {_pct(s.total_return)} 变成 {_pct(dbl.total_return)}。"
    items.append(Item("costs", "交易成本翻倍，还剩多少", st, text, {"doubled": dbl.total_return}))
    return Health(ok, items)
