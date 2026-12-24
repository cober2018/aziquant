"""用手写的几根 K 线逐条验证 A 股规则。"""
from datetime import date, datetime

import pytest

from zsbt import rules
from zsbt.engine import Bar, Engine, Market, Strategy
from zsbt.rules import Costs

NOSLIP = Costs(0.00025, 5.0, 0.0)
D = [date(2023, 8, 24), date(2023, 8, 25), date(2023, 8, 28), date(2023, 8, 29), date(2023, 8, 30)]


class Script(Strategy):
    """按剧本下单：plan[i] 是第 i 根 K 线收盘后要下的单。"""

    def __init__(self, code, plan, start=None):
        self.code, self.plan, self.start, self.i = code, plan, start, 0

    def on_start(self, ctx):
        for side, kw in self.start or []:
            getattr(ctx, side)(self.code, "剧本", **kw)

    def on_bar(self, ctx):
        for side, kw in self.plan.get(self.i, []):
            getattr(ctx, side)(self.code, "剧本", **kw)
        self.i += 1


def mk(bars, spec=rules.STOCK, times=None):
    times = times or sorted(bars)
    return Market(times, {"X": bars}, {"X": spec})


def flat(px=10.0, **kw):
    return Bar(px, px, px, px, up_limit=round(px * 1.1, 2), down_limit=round(px * 0.9, 2), **kw)


def fills(res):
    return [t for t in res.trades if t.status == "filled"]


def rejects(res):
    return [t.note for t in res.trades if t.status == "rejected"]


def test_next_open_fill_lot_and_min_commission():
    bars = {d: flat(10.0 + i) for i, d in enumerate(D)}
    res = Engine(mk(bars), Script("X", {0: [("buy", {"value": 10_000})]}), cash=100_000, costs=NOSLIP).run()
    f = fills(res)[0]
    assert f.t == D[1] and f.price == 11.0  # 第二天开盘价
    assert f.qty == 900  # 10000 / 11 = 909 股，按 100 股一手取整
    assert f.commission == 5.0  # 9900 × 万 2.5 = 2.475，按最低 5 元收


def test_stamp_tax_by_sell_date():
    bars = {d: flat() for d in D}
    plan = {0: [("buy", {})], 1: [("sell", {})], 2: [("buy", {})], 3: [("sell", {})]}
    res = Engine(mk(bars), Script("X", plan), cash=100_000, costs=NOSLIP).run()
    sells = [t for t in fills(res) if t.side == "sell"]
    assert sells[0].t == D[2] and sells[0].stamp == round(sells[0].amount * 0.0005, 2)  # 2023-08-28 当天起 0.05%
    bars2 = {d: flat() for d in [date(2023, 8, 23), date(2023, 8, 24), date(2023, 8, 25)]}
    res2 = Engine(mk(bars2), Script("X", {0: [("buy", {})], 1: [("sell", {})]}), cash=100_000, costs=NOSLIP).run()
    s2 = [t for t in fills(res2) if t.side == "sell"][0]
    assert s2.t == date(2023, 8, 25) and s2.stamp == round(s2.amount * 0.001, 2)


def test_limit_up_open_cannot_buy_limit_down_cannot_sell():
    bars = {d: flat() for d in D}
    bars[D[1]] = Bar(11.0, 11.0, 11.0, 11.0, up_limit=11.0, down_limit=9.0)
    res = Engine(mk(bars), Script("X", {0: [("buy", {})]}), cash=100_000, costs=NOSLIP).run()
    assert rejects(res) == ["开盘在涨停价，买不进"] and not fills(res)
    bars[D[1]] = flat()
    bars[D[3]] = Bar(9.0, 9.0, 9.0, 9.0, up_limit=11.0, down_limit=9.0)
    res = Engine(mk(bars), Script("X", {0: [("buy", {})], 2: [("sell", {})]}), cash=100_000, costs=NOSLIP).run()
    assert rejects(res) == ["开盘在跌停价，卖不出"]


def test_suspended_day_no_fill_and_order_not_carried():
    bars = {d: flat() for d in D}
    bars[D[1]] = flat(suspended=True)
    res = Engine(mk(bars, times=D), Script("X", {0: [("buy", {})]}), cash=100_000, costs=NOSLIP).run()
    assert rejects(res) == ["停牌，当天作废"] and not fills(res)


def test_t_plus_one_stock_vs_t_plus_zero_cb():
    t = [datetime(2024, 1, 2, 9, 31), datetime(2024, 1, 2, 9, 32), datetime(2024, 1, 2, 9, 33)]
    bars = {x: flat() for x in t}
    plan = {0: [("buy", {})], 1: [("sell", {})]}
    res = Engine(mk(bars), Script("X", plan), cash=100_000, costs=NOSLIP).run()
    assert rejects(res) == ["T+1，当天买的不能卖"]
    res = Engine(mk(bars, spec=rules.CB), Script("X", plan), cash=100_000, costs=NOSLIP).run()
    assert [f.side for f in fills(res)] == ["buy", "sell"]
    assert fills(res)[0].qty % 10 == 0  # 可转债 10 张一手


def test_ex_dividend_adjusts_shares_as_reinvestment():
    bars = {d: flat() for d in D}
    bars[D[3]] = Bar(9.0, 9.0, 9.0, 9.0, factor=10 / 9, up_limit=9.9, down_limit=8.1)
    bars[D[4]] = Bar(9.0, 9.0, 9.0, 9.0, factor=10 / 9, up_limit=9.9, down_limit=8.1)
    res = Engine(mk(bars), Script("X", {0: [("buy", {})]}), cash=100_000, costs=NOSLIP).run()
    held = fills(res)[0].qty
    adj = [t for t in res.trades if t.action == "除权"][0]
    assert adj.t == D[3] and held + adj.qty == pytest.approx(held * 10 / 9)
    # 除权前后市值不变（价格 10 → 9，股数 × 10/9）
    assert res.equity[2][1] == pytest.approx(res.equity[3][1])


def test_slippage_buy_higher_sell_lower():
    bars = {d: flat() for d in D}
    res = Engine(mk(bars), Script("X", {0: [("buy", {})], 2: [("sell", {})]}), cash=100_000,
                 costs=Costs(0.00025, 5.0, 0.001)).run()
    b, s = fills(res)
    assert b.price == pytest.approx(10.01) and s.price == pytest.approx(9.99)


def test_future_short_margin_and_multiplier():
    spec = rules.future(300.0, margin=0.12)
    bars = {d: Bar(4000.0 - 100 * i, 0, 0, 4000.0 - 100 * i, up_limit=None, down_limit=None) for i, d in enumerate(D)}
    res = Engine(mk(bars, spec=spec), Script("X", {0: [("sell", {"qty": 1})], 2: [("buy", {})]}), cash=2_000_000,
                 costs=Costs(0.0, 0.0, 0.0)).run()
    o, c = fills(res)
    assert (o.action, c.action) == ("开空", "平空")
    assert res.equity[-1][1] == pytest.approx(2_000_000 + (3900 - 3700) * 300)


def test_future_notional_limits_size():
    spec = rules.future(300.0, margin=0.12)
    bars = {d: Bar(4000.0, 0, 0, 4000.0) for d in D}
    res = Engine(mk(bars, spec=spec), Script("X", {0: [("buy", {"qty": 5})]}), cash=5_000_000,
                 costs=Costs(0.0, 0.0, 0.0)).run()
    assert fills(res)[0].qty == 4  # 每手名义金额 120 万，不超过本金 500 万，最多 4 手


def test_future_roll_keeps_pnl_continuous_and_charges_fee():
    spec = rules.future(300.0)
    bars = {D[0]: Bar(4000, 0, 0, 4000), D[1]: Bar(4000, 0, 0, 4000),
            D[2]: Bar(3950, 0, 0, 3950, offset=50.0, contract="B"), D[3]: Bar(3950, 0, 0, 3950, offset=50.0, contract="B")}
    res = Engine(Market(D[:4], {"X": bars}, {"X": spec}), Script("X", {0: [("buy", {"qty": 1})]}), cash=2_000_000,
                 costs=Costs(0.0001, 0.0, 0.0)).run()
    roll = [t for t in res.trades if t.action == "换月"][0]
    assert roll.commission > 0
    # 新合约便宜 50 点是换月价差，不算亏损；只差换月佣金
    assert res.equity[2][1] == pytest.approx(res.equity[1][1] - roll.commission)


def test_costs_doubled_scales_everything():
    c = Costs(0.00025, 5.0, 0.001).doubled()
    assert rules.commission(c, 100_000) == 50.0
    assert rules.commission(c, 1000) == 10.0
    assert rules.stamp_tax(rules.STOCK, c, date(2024, 1, 2), 100_000) == 100.0
    assert rules.slipped(rules.STOCK, c, 10.0, "buy") == pytest.approx(10.02)


def test_sell_quantity_follows_ex_dividend():
    """昨天决定卖 1000 股里的 500 股，今天 1 股变 2 股：应当卖 1000 股，而不是还卖 500 股。"""
    bars = {D[0]: flat(), D[1]: flat(), D[2]: flat(5.0, factor=2.0), D[3]: flat(5.0, factor=2.0)}
    res = Engine(mk(bars), Script("X", {0: [("buy", {"qty": 1000})], 1: [("sell", {"qty": 500})]}), costs=NOSLIP).run()
    assert [(t.side, t.qty) for t in fills(res)] == [("buy", 1000), ("sell", 1000)]


# 申报数量：上交所交易规则 3.3.8、6.7，深交所 3.3.8，北交所 3.3.8
@pytest.mark.parametrize("code,want,got", [
    ("600001.SH", 99, 0), ("600001.SH", 100, 100), ("600001.SH", 299, 200), ("300001.SZ", 299, 200),
    ("688001.SH", 199, 0), ("688001.SH", 200, 200), ("688001.SH", 201, 201), ("689009.SH", 100, 0),
    ("920001.BJ", 99, 0), ("920001.BJ", 100, 100), ("920001.BJ", 101, 101)])
def test_order_size_by_board(code, want, got):
    spec = rules.stock(code)
    res = Engine(mk({D[0]: flat(), D[1]: flat()}, spec), Script("X", {0: [("buy", {"qty": want})]}), costs=NOSLIP).run()
    assert sum(t.qty for t in fills(res)) == got


def test_star_needs_money_for_200_shares():
    bars = {D[0]: flat(), D[1]: flat()}
    res = Engine(mk(bars, rules.stock("688001.SH")), Script("X", {0: [("buy", {})]}), cash=1500, costs=NOSLIP).run()
    assert not fills(res) and rejects(res) == ["钱不够：科创板一次至少买 200 股，约需 2,005 元"]
    res = Engine(mk(bars, rules.stock("688001.SH")), Script("X", {0: [("buy", {})]}), cash=2345, costs=NOSLIP).run()
    assert fills(res)[0].qty == 234
    res = Engine(mk(bars), Script("X", {0: [("buy", {})]}), cash=1500, costs=NOSLIP).run()
    assert fills(res)[0].qty == 100


@pytest.mark.parametrize("code,held,want,got", [
    ("600001.SH", 300, 150, 100), ("600001.SH", 300, 50, 0), ("688001.SH", 500, 250, 250), ("688001.SH", 500, 150, 0),
    ("688001.SH", 350, 350, 350), ("920001.BJ", 500, 150, 150), ("920001.BJ", 500, 50, 0)])
def test_partial_sell_by_board(code, held, want, got):
    bars = {d: flat() for d in D[:4]}
    res = Engine(mk(bars, rules.stock(code)), Script("X", {0: [("buy", {"qty": held})], 1: [("sell", {"qty": want})]}), costs=NOSLIP).run()
    assert sum(t.qty for t in fills(res) if t.side == "sell") == got


@pytest.mark.parametrize("code,first", [("600001.SH", 200), ("688001.SH", 250), ("920001.BJ", 150)])
def test_odd_lot_is_sold_at_once(code, first):
    """买进后 1 股变 1.05 股，再卖掉一部分，剩下的零股一次卖完。"""
    bars = {D[0]: flat(), D[1]: flat(), D[2]: flat(factor=1.05), D[3]: flat(factor=1.05), D[4]: flat(factor=1.05)}
    res = Engine(mk(bars, rules.stock(code)), Script("X", {0: [("buy", {"qty": first + 100})], 1: [("sell", {"qty": first / 1.05})], 2: [("sell", {})]}), costs=NOSLIP).run()
    a, b = [t.qty for t in fills(res) if t.side == "sell"]
    assert a == first and b == pytest.approx((first + 100) * 1.05 - first) and b < 200
