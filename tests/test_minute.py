"""1 分钟线：加载、回测和独立核对一致、停牌和没有成交的分钟、按年份和代码选择导入。"""
from collections import Counter
from datetime import date, datetime, time

import pytest

from zsbt import check, health, importer, market, notes, sample, strategies
from zsbt.engine import Engine, day_of


@pytest.fixture(scope="module")
def mpacks(tmp_path_factory):
    return sample.minute_packs(tmp_path_factory.mktemp("mpacks"))


@pytest.fixture(scope="module")
def mcon(tmp_path_factory, packs, mpacks):
    c = importer.connect(tmp_path_factory.mktemp("mdb") / "db.duckdb")
    for p in [packs[0], packs[4], *mpacks]:
        assert not importer.import_zip(c, p).error
    yield c
    c.close()


CASES = [("DEMOA", "ma_cross", {}), ("DEMOB", "ma_cross", {"short": 10, "long": 60, "max_days": 90}),
         ("DEMOB", "grid", {"step": 1, "units": 5}), ("DEMOA", "buy_hold", {}),
         ("DEMOA", "donchian", {"buy_days": 30, "sell_days": 15}), ("DEMOA", "price_ma", {"days": 30}),
         ("DEMOA", "rsi", {"days": 14, "low": 30, "high": 70}), ("DEMOA", "dca", {"every": 240, "times": 5}),
         ("DEMOF", "ma_cross", {}), ("DEMOF", "ma_cross", {"direction": "short", "long": 60}), ("DEMOF", "buy_hold", {})]


@pytest.mark.parametrize("code,tpl,extra", CASES)
def test_engine_matches_independent_check(mcon, code, tpl, extra):
    params = {"code": code, **extra}
    m = market.load(mcon, code, period="1m")
    days = sorted({day_of(t) for t in m.times})
    for a, b in ((None, None), (days[20], days[-15])):
        res = Engine(m, strategies.make(tpl)(params), start=a, end=b).run()
        ck = check.verify(mcon, code, tpl, params, start=a, end=b, period="1m")
        assert check.compare(res, ck) == []
        assert tpl == "grid" or any(t.status == "filled" for t in res.trades)


def test_sample_covers_the_hard_cases(mcon):
    """上面的对比要有意义，示例里得真的出现除权、停牌、T+1、没有成交的分钟和换月。"""
    seen = Counter()
    for code in ("DEMOA", "DEMOB"):
        m = market.load(mcon, code, period="1m")
        for tpl in ("ma_cross", "buy_hold"):
            for t in Engine(m, strategies.make(tpl)({"code": code})).run().trades:
                seen[t.note if t.status == "rejected" else t.action] += 1
    f = market.load(mcon, "DEMOF", period="1m")
    rolls = [t for t in Engine(f, strategies.make("buy_hold")({"code": "DEMOF"})).run().trades if t.action == "换月"]
    assert seen["除权"] and seen["T+1，当天买的不能卖"] and seen["这一分钟没有人成交，没买卖到"]
    assert len(rolls) == 2 and all(t.t.time() == time(9, 31) for t in rolls)


def test_suspended_day_voids_pending_order(mcon):
    m = market.load(mcon, "DEMOB", period="1m")
    stop = [t for t in m.times if t not in m.bars["DEMOB"]]
    assert len(stop) == 6 and all(t.time() == time(9, 31) for t in stop)
    last = m.times[m.times.index(stop[0]) - 1]

    class OneShot(strategies.BuyAndHold):
        def on_start(self, ctx):
            pass

        def on_bar(self, ctx):
            if ctx.now == last:
                ctx.buy(self.code, "停牌前最后一分钟下单")

    res = Engine(m, OneShot({"code": "DEMOB"})).run()
    assert [(t.t, t.note) for t in res.trades] == [(stop[0], "停牌，当天作废")]


def test_limits_and_prices_come_from_daily(mcon):
    m = market.load(mcon, "DEMOA", period="1m")
    d = date(2021, 12, 1)
    up, dn, f = mcon.execute("SELECT up_limit, down_limit, adj_factor FROM daily WHERE ts_code='DEMOA' AND trade_date=?", [d]).fetchone()
    b = m.bars["DEMOA"][datetime(2021, 12, 1, 10, 0)]
    assert (b.up_limit, b.down_limit, b.factor) == (up, dn, f)
    f = market.load(mcon, "DEMOF", period="1m").bars["DEMOF"]
    assert all(abs(b.open * 10 - round(b.open * 10)) < 1e-6 for b in f.values())  # 单精度的尾巴去掉了


def test_start_only_loads_what_is_needed(mcon):
    full = market.load(mcon, "DEMOA", period="1m")
    start = date(2022, 2, 15)
    part = market.load(mcon, "DEMOA", period="1m", start=start)
    assert len(part.times) < len(full.times)
    run = [Engine(m, strategies.make("ma_cross")({"code": "DEMOA"}), start=start).run() for m in (full, part)]
    assert run[0].trades == run[1].trades and run[0].equity == run[1].equity


def test_no_lookahead(mcon):
    def run(cut):
        return Engine(market.load(mcon, "DEMOF", end=cut, period="1m"), strategies.make("ma_cross")({"code": "DEMOF"})).run()
    assert check.lookahead_probe(run, max_cuts=6) == []


def test_missing_daily_is_said_out_loud(tmp_path, mpacks):
    """只导了分钟包、没导日线：股票有因子没有涨跌停价，期货不知道换月，结果页都要写明，两套程序仍然一致。"""
    c = importer.connect(tmp_path / "db.duckdb")
    for p in mpacks:
        importer.import_zip(c, p)
    m = market.load(c, "DEMOA", period="1m")
    res = Engine(m, strategies.make("ma_cross")({"code": "DEMOA"})).run()
    assert check.compare(res, check.verify(c, "DEMOA", "ma_cross", {"code": "DEMOA"}, period="1m")) == []
    assert any("没有涨跌停价" in n for n in notes.notes(res, m)) and not m.warnings
    c.execute("DELETE FROM adj_factor WHERE trade_date = DATE '2021-12-01'")
    m = market.load(c, "DEMOA", period="1m")
    assert "有 1 个交易日没有复权因子" in m.warnings[0]
    res = Engine(m, strategies.make("buy_hold")({"code": "DEMOA"})).run()
    assert not [t for t in res.trades if t.action == "除权" and t.t.date() >= date(2021, 12, 1)]  # 缺一天不会变成假除权
    assert check.compare(res, check.verify(c, "DEMOA", "buy_hold", {"code": "DEMOA"}, period="1m")) == []
    with pytest.raises(KeyError, match="合约乘数"):
        market.load(c, "DEMOF", period="1m")


def test_health_splits_by_trading_day(mcon):
    h = health.check(market.load(mcon, "DEMOF", period="1m"), "ma_cross", {"code": "DEMOF"})
    split = next(i for i in h.items if i.key == "split")
    assert split.status == health.FEW and "80 个交易日" in split.text


def test_reason_says_minutes(mcon):
    m = market.load(mcon, "DEMOF", period="1m")
    res = Engine(m, strategies.make("ma_cross")({"code": "DEMOF"})).run()
    assert res.trades[0].reason == "5 分钟均线向上穿过 20 分钟均线"


# ---- 选择导入
def count(c, where="TRUE"):
    return c.execute(f"SELECT count(*) FROM minute_1m WHERE {where}").fetchone()[0]


def test_import_selected_then_the_rest(tmp_path, mpacks, mcon):
    c = importer.connect(tmp_path / "db.duckdb")
    r = importer.import_zip(c, mpacks[0], years={2022}, codes={"DEMOA"})
    assert r.partial and not r.skipped
    want = "ts_code = 'DEMOA' AND year(bar_time) = 2022"
    assert count(c) == count(mcon, want) == r.tables["minute_1m"].rows_added > 0
    assert set(r.tables) == {"minute_1m", "adj_factor"}  # 年包里「2021至2022」的因子也进同一张 adj_factor
    assert importer.import_zip(c, mpacks[0], years={2022}, codes={"DEMOA"}).tables["minute_1m"].rows_added == 0
    importer.import_zip(c, mpacks[0], years={2021}, codes={"DEMOB"})
    assert count(c) == count(mcon, want) + count(mcon, "ts_code = 'DEMOB' AND year(bar_time) = 2021")
    importer.import_zip(c, mpacks[0])  # 后来要全部：前面选过的不挡路，也不重复
    assert count(c) == count(mcon)
    assert c.execute("SELECT count(*) FROM _conflicts").fetchone()[0] == 0


def test_inspect_before_import(mpacks, mcon):
    info = importer.inspect_zip(mpacks[0])
    assert info.years == [2021, 2022] and info.codes == ["DEMOA", "DEMOB"] and info.rows == count(mcon)
    part = importer.inspect_zip(mpacks[0], years={2022}, codes={"DEMOA"})
    assert part.rows == count(mcon, "ts_code = 'DEMOA' AND year(bar_time) = 2022")
    assert part.bytes == part.rows * importer.BYTES_PER_ROW
    fut = importer.inspect_zip(mpacks[1])  # 没有因子文件，分不出代码
    assert fut.codes == [] and fut.rows == 80 * 240


def test_table_name_half_year():
    assert importer.table_name("data/adj_factor_2026上半年.parquet") == "adj_factor"


def test_dataset_with_product_suffix_goes_to_one_table():
    # 真实期货包的 manifest 把品种写进了 dataset
    assert importer.table_name("main_continuous_1m_IF") == "main_continuous_1m"
    assert importer.table_name("data/moneyflow_2010-2015.parquet") == "moneyflow"
