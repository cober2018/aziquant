"""期指默认本金和手数、本金不够一手的说明、涨跌停「估算／未判断」的说明。"""
import re
from dataclasses import replace

import pytest

from zsbt import check, health, market, notes, strategies
from zsbt.engine import Engine


def run(con, code, tpl="buy_hold", m=None, **kw):
    m = m or market.load(con, code)
    return m, Engine(m, strategies.make(tpl)({"code": code}), **kw).run()


def test_future_defaults_two_million_one_lot(con):
    m, res = run(con, "DEMOF")
    f = [t for t in res.trades if t.status == "filled"]
    assert res.cash0 == 2_000_000 and f[0].qty == 1 and f[0].amount <= res.cash0
    assert run(con, "DEMOA")[1].cash0 == 1_000_000
    assert check.compare(res, check.verify(con, "DEMOF", "buy_hold", {"code": "DEMOF"})) == []


def test_future_lots_capped_by_notional(con):
    for lots, want in ((2, 2), (9, 4)):  # 一手约 120 万，500 万最多 4 手
        m, res = run(con, "DEMOF", cash=5_000_000, lots=lots)
        assert [t.qty for t in res.trades if t.status == "filled"] == [want]
        ck = check.verify(con, "DEMOF", "buy_hold", {"code": "DEMOF"}, cash=5_000_000, lots=lots)
        assert check.compare(res, ck) == []


@pytest.mark.parametrize("code,tpl,cash", [("DEMOF", "buy_hold", 500_000), ("DEMOF", "ma_cross", 500_000),
                                           ("DEMOA", "buy_hold", 500), ("DEMOF", "grid", 2_000_000)])
def test_not_enough_for_one_lot_says_how_much_and_that_amount_works(con, code, tpl, cash):
    m, res = run(con, code, tpl, cash=cash)
    assert not [t for t in res.trades if t.status == "filled"]
    text = notes.notes(res, m)[0]
    need = int(re.search(r"请把本金调到 (\d+) 万以上", text).group(1)) * 10_000
    assert need > cash
    _, again = run(con, code, tpl, cash=need)
    assert [t for t in again.trades if t.status == "filled"]
    assert again.trades[0].status == "filled" or tpl != "buy_hold"


def test_limit_notes_per_kind(con):
    def text(code):
        m, res = run(con, code)
        return "\n".join(x for x in notes.notes(res, m) if "除权" not in x)
    assert text("DEMOETF") == "ETF 未判断涨跌停成交限制"
    assert "估算" in text("DEMOCB") and "2022-08-01" in text("DEMOCB")
    assert "估算" in text("DEMOF") and "保证金按 12%" in text("DEMOF")
    assert text("DEMOA") == notes.ORDER_SIZE  # 数据里有涨跌停价，不用说明


def test_dividend_note_only_when_held_through(con):
    m, res = run(con, "DEMOA", "buy_hold")
    n = sum(t.status == "adjust" for t in res.trades)
    assert n and f"持有期间有 {n} 次除权" in "\n".join(notes.notes(res, m))
    res.trades = [t for t in res.trades if t.status != "adjust"]
    assert "除权" not in "\n".join(notes.notes(res, m))


def test_stock_days_without_limit_prices_are_counted(con):
    m = market.load(con, "DEMOA")
    days = sorted(m.bars["DEMOA"])[-3:]
    for d in days:
        m.bars["DEMOA"][d] = replace(m.bars["DEMOA"][d], up_limit=None, down_limit=None)
    m, res = run(con, "DEMOA", m=m)
    assert any(x.startswith("有 3 个交易日的数据没有涨跌停价") for x in notes.notes(res, m))
    _, early = run(con, "DEMOA", m=m, end=days[0].replace(day=1))
    assert not any("涨跌停" in x for x in notes.notes(early, m))  # 只算回测时间段里的


def test_health_uses_same_lots_for_hold(con):
    h = health.check(market.load(con, "DEMOF"), "ma_cross", {"code": "DEMOF"})
    assert "最多 1 手" in h.items[0].text and "名义金额不超过本金" in h.items[0].text
