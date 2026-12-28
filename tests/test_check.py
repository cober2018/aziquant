"""引擎和独立核对程序逐笔、逐日对比；偷看未来能被测出来。"""
from datetime import date

import pytest

from zsbt import check, market, rules, script, strategies
from zsbt.engine import Engine
from zsbt.rules import Costs

CASES = [
    ("DEMOA", "ma_cross", {}), ("DEMOB", "ma_cross", {"short": 3, "long": 30, "max_days": 15}),
    ("DEMOA", "grid", {"step": 2, "units": 8}), ("DEMOB", "grid", {}), ("DEMOA", "buy_hold", {}),
    ("DEMOIDX", "ma_cross", {}), ("DEMOIDX", "grid", {}),
    ("DEMOETF", "ma_cross", {}), ("DEMOETF", "grid", {"step": 1}),
    ("DEMOCB", "ma_cross", {"short": 10, "long": 40}), ("DEMOCB", "grid", {"step": 1}),
    ("DEMOF", "ma_cross", {}), ("DEMOF", "ma_cross", {"direction": "short", "max_days": 30}), ("DEMOF", "buy_hold", {}),
    ("DEMOA", "donchian", {}), ("DEMOF", "donchian", {"buy_days": 15, "sell_days": 8}),
    ("DEMOA", "price_ma", {}), ("DEMOETF", "price_ma", {"days": 15}),
    ("DEMOA", "rsi", {}), ("DEMOB", "rsi", {"days": 10, "low": 35, "high": 65}),
    ("DEMOA", "boll", {}), ("DEMOCB", "boll", {"days": 15, "width": 2}),
    ("DEMOA", "momentum", {}), ("DEMOB", "momentum", {"days": 10, "up": 3, "down": 3}),
    ("DEMOA", "streak", {}), ("DEMOB", "streak", {"down_days": 2, "up_days": 2}),
    ("DEMOA", "dca", {}), ("DEMOB", "dca", {"every": 15, "times": 8}),
]


def cash_for(code):
    return 3_000_000 if code == "DEMOF" else 1_000_000


@pytest.mark.parametrize("code,tpl,extra", CASES)
@pytest.mark.parametrize("window", [(None, None), (date(2022, 3, 1), date(2024, 9, 30))])
def test_engine_matches_independent_check(con, code, tpl, extra, window):
    params = {"code": code, **extra}
    m = market.load(con, code)
    res = Engine(m, strategies.make(tpl)(params), cash=cash_for(code), start=window[0], end=window[1]).run()
    ck = check.verify(con, code, tpl, params, cash=cash_for(code), start=window[0], end=window[1])
    assert check.compare(res, ck) == []
    if tpl != "grid":  # 网格在价格一直没跌到第一格时本来就不成交
        assert any(t.status == "filled" for t in res.trades)


@pytest.mark.parametrize("code", ["DEMOA", "DEMOF"])
def test_doubled_costs_match(con, code):
    kind = "future" if code == "DEMOF" else "stock"
    c = rules.DEFAULT_COSTS[kind]
    params = {"code": code}
    m = market.load(con, code)
    res = Engine(m, strategies.make("ma_cross")(params), cash=cash_for(code), costs=c.doubled()).run()
    ck = check.verify(con, code, "ma_cross", params, cash=cash_for(code), scale=2.0)
    assert check.compare(res, ck) == []


def test_check_defaults_agree_with_rules():
    # 两套程序的默认费用、品种规则各自写了一遍，这里防止改了一边忘了另一边
    for kind, c in rules.DEFAULT_COSTS.items():
        assert check.DEFAULT[kind] == (c.commission_rate, c.min_commission, c.slippage)
    for kind, spec in {"stock": rules.STOCK, "etf": rules.ETF, "cb": rules.CB, "index": rules.INDEX}.items():
        assert check.KIND[kind] == (spec.lot, spec.multiplier, spec.margin, spec.t_plus, spec.short, spec.stamp, spec.tick)
    assert check.CUT == rules.STAMP_CUT_DATE


def test_rejections_are_exercised(con):
    """示例数据里故意放了开盘涨停、开盘跌停、连续停牌，要确认引擎和核对程序都按规则拒单。"""
    from zsbt import sample
    cal = sample.calendar()
    m = market.load(con, "DEMOB")
    stop_day = next(d for d in cal if m.bars["DEMOB"].get(d) is None)  # DEMOB 有一段停牌

    class OneShot(strategies.BuyAndHold):
        def on_start(self, ctx):
            pass

        def on_bar(self, ctx):
            if ctx.now == cal[cal.index(stop_day) - 1]:
                ctx.buy(self.code, "停牌前一天下单")

    res = Engine(m, OneShot({"code": "DEMOB"})).run()
    assert [t.note for t in res.trades if t.status == "rejected"] == ["停牌，当天作废"]
    notes = set()
    for code in ("DEMOA", "DEMOB"):
        m = market.load(con, code)
        for p in ({"short": 2, "long": 5}, {"short": 3, "long": 8}):
            res = Engine(m, strategies.make("ma_cross")({"code": code, **p}), costs=Costs(0.00025, 5.0, 0.0)).run()
            notes |= {t.note for t in res.trades if t.status == "rejected"}
            assert check.compare(res, check.verify(con, code, "ma_cross", {"code": code, **p},
                                                   costs=(0.00025, 5.0, 0.0))) == []
    assert {"开盘在涨停价，买不进", "开盘在跌停价，卖不出"} & notes


def test_etf_limits_are_used_when_the_pack_has_them(con):
    """数据包有 ETF 涨跌停价时，填空回测和独立核对都要用。"""
    c = con.cursor()
    c.execute("""CREATE OR REPLACE TEMP TABLE fund_daily AS SELECT *,
        CASE WHEN day(trade_date) % 2 = 0 THEN open ELSE open * 1.1 END up_limit,
        CASE WHEN day(trade_date) % 3 = 0 THEN open ELSE open * 0.9 END down_limit FROM fund_daily""")
    for tpl, p in (("ma_cross", {"short": 2, "long": 5}), ("grid", {"step": 1})):
        res = Engine(market.load(c, "DEMOETF"), strategies.make(tpl)({"code": "DEMOETF", **p})).run()
        assert {"开盘在涨停价，买不进", "开盘在跌停价，卖不出"} <= {t.note for t in res.trades if t.status == "rejected"}
        assert check.compare(res, check.verify(c, "DEMOETF", tpl, {"code": "DEMOETF", **p}, cash=1_000_000)) == []


def test_etf_limit_down_at_open_is_checked(con):
    """ETF 开盘跌停没卖出：有涨跌停价时核账认得出来；没有这两列时写核不了，不算对也不算错。"""
    days = [r[0] for r in con.execute("SELECT trade_date FROM fund_daily WHERE ts_code = 'DEMOETF' AND trade_date >= '2021-02-01' ORDER BY 1 LIMIT 8").fetchall()]
    buy, sell = days[1], days[4]
    src = f"""def initialize(context):
    run_daily(f, time='09:30')

def f(context):
    day = str(context.current_dt.date())
    if day == '{buy}':
        order_target_value('DEMOETF', 100000)
    if day in ('{sell}', '{days[5]}'):
        order_target('DEMOETF', 0)
"""
    c = con.cursor()
    c.execute(f"""CREATE OR REPLACE TEMP TABLE fund_daily AS SELECT *, round(open * 1.1, 3) up_limit,
        CASE WHEN trade_date = DATE '{sell}' THEN open ELSE round(open * 0.9, 3) END down_limit FROM fund_daily""")
    res = script.Runner(c, src, days[0], days[-1], cash=200_000).run()
    assert [(t.t, t.side, t.status) for t in res.trades] == [(buy, "buy", "filled"), (sell, "sell", "rejected"), (days[5], "sell", "filled")]
    rows, unsure = [(t.t, t.code, t.side, t.status, t.qty, t.price, t.commission, t.stamp) for t in res.trades], []
    assert check.check_ledger(c, rows, res.equity, res.cash0, unsure=unsure) == [] and unsure == []
    forged = [r[:3] + ("filled",) + r[4:] if r[0] == sell else r for r in rows]
    assert any("不该成交" in x for x in check.check_ledger(c, forged, res.equity, res.cash0))
    c.execute("ALTER TABLE fund_daily DROP COLUMN up_limit")
    c.execute("ALTER TABLE fund_daily DROP COLUMN down_limit")
    assert check.check_ledger(c, rows, res.equity, res.cash0, unsure=unsure) == []
    assert len(unsure) == 3 and all("没有涨跌停价，核不了" in x for x in unsure)


class PeekMA(strategies.MACross):
    """故意偷看未来：用下一个交易日的收盘价算均线。"""

    def on_bar(self, ctx):
        m = ctx._e.market
        ts = m._ts[self.code]
        import bisect
        i = bisect.bisect_right(ts, ctx.now)
        px = m._adj[self.code][max(0, i + 1 - 21):i + 1]  # 多拿了一天
        if len(px) < 21:
            return
        up = sum(px[-6:-1]) / 5 <= sum(px[-21:-1]) / 20 and sum(px[-5:]) / 5 > sum(px[-20:]) / 20
        down = sum(px[-6:-1]) / 5 >= sum(px[-21:-1]) / 20 and sum(px[-5:]) / 5 < sum(px[-20:]) / 20
        if ctx.position(self.code) == 0 and up:
            ctx.buy(self.code, "偷看")
        elif ctx.position(self.code) > 0 and down:
            ctx.sell(self.code, "偷看")


def _runner(con, code, make):
    def run(cut):
        m = market.load(con, code, end=cut)
        return Engine(m, make({"code": code})).run()
    return run


CUTS = [date(2021, 9, 30), date(2022, 6, 30), date(2023, 3, 31), date(2024, 1, 31), date(2025, 6, 30)]


def test_lookahead_probe_passes_honest_strategies(con):
    for code in ("DEMOA", "DEMOF"):
        for tpl in ("ma_cross", "grid"):
            assert check.lookahead_probe(_runner(con, code, strategies.make(tpl))) == []
    for tpl in ("donchian", "price_ma", "rsi", "boll", "momentum", "streak", "dca"):
        assert check.lookahead_probe(_runner(con, "DEMOA", strategies.make(tpl)), CUTS[:3]) == []
    assert check.lookahead_probe(_runner(con, "DEMOA", strategies.make("ma_cross")), CUTS) == []


def test_lookahead_probe_catches_peeking(con):
    assert check.lookahead_probe(_runner(con, "DEMOA", PeekMA)) != []


def test_independent_check_catches_peeking(con):
    m = market.load(con, "DEMOA")
    res = Engine(m, PeekMA({"code": "DEMOA"})).run()
    assert check.compare(res, check.verify(con, "DEMOA", "ma_cross", {"code": "DEMOA"})) != []


def test_check_does_not_import_engine():
    import ast
    import inspect
    tree = ast.parse(inspect.getsource(check))
    mods = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)} | \
        {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    assert not any(m and (m.startswith("zsbt") or m.startswith(".")) for m in mods)
    assert all(n.level == 0 for n in ast.walk(tree) if isinstance(n, ast.ImportFrom))
