"""写 Python：和填空逐笔一致、账本独立核对、偷看不到未来、报错带行号。"""
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import date
from pathlib import Path

import duckdb
import pytest

from zsbt import check, importer, lint, market, notes, rules, runner, sample, script
from zsbt.engine import Engine
from zsbt.market import load
from zsbt.metrics import round_trips
from zsbt.strategies import make
from zsbt.tocode import to_code

A, B = date(2021, 1, 4), date(2025, 12, 31)
CODES = ("DEMOA", "DEMOB", "DEMOC", "DEMOD")
EX = Path(script.__file__).parent / "examples"


@pytest.fixture(scope="module")
def con(tmp_path_factory):
    d = tmp_path_factory.mktemp("script")
    c = importer.connect(d / "x.duckdb")
    assert not importer.import_zip(c, sample.stock_pack(d, codes=CODES)).error
    c.execute("ALTER TABLE daily ADD COLUMN is_st INTEGER DEFAULT 0")
    for col in ("total_mv", "circ_mv", "pe", "pe_ttm", "pb", "ps_ttm", "turnover_rate", "total_share", "float_share"):
        c.execute(f"ALTER TABLE daily ADD COLUMN {col} DOUBLE")
    c.execute("UPDATE daily SET total_mv = close * 1e5 * (ascii(right(ts_code, 1)) - 64), pe_ttm = 10")
    yield c
    c.close()


def example(name):
    return (EX / f"{name}.py").read_text(encoding="utf-8").replace("'DEMOETF'", "'DEMOC', 'DEMOD'").replace("COUNT = 20", "COUNT = 2 ")


def go(con, src, start=A, end=B, cash=200_000, **kw):
    r = script.Runner(con, src, start, end, cash=cash, **kw)
    return r, r.run()


def row(t):
    return (t.t, t.code, t.side, t.status, t.qty, t.price, t.commission, t.stamp)


def ledger(con, res, costs=None):
    return check.check_ledger(con, [row(t) for t in res.trades], res.equity, res.cash0, costs)


BODY = "def initialize(context):\n    run_daily(f, time='{at}')\n\ndef f(context):\n{body}"


def one(body, at="09:30"):
    return BODY.format(at=at, body="".join("    " + x + "\n" for x in body.strip().split("\n")))


def fails(con, src, **kw):
    with pytest.raises(script.ScriptError) as e:
        go(con, src, **kw)
    return e.value


# ---- 填空变代码 ----
@pytest.mark.parametrize("code", CODES)
@pytest.mark.parametrize("tpl,params", [
    ("ma_cross", {"short": 5, "long": 20, "max_days": 30}), ("ma_cross", {"short": 3, "long": 10}),
    ("ma_cross", {"short": 2, "long": 60, "max_days": 1}), ("grid", {"step": 3, "units": 10}),
    ("grid", {"step": 1.5, "units": 4}), ("buy_hold", {}),
    ("donchian", {"buy_days": 20, "sell_days": 10}), ("price_ma", {"days": 20}),
    ("rsi", {"days": 14, "low": 30, "high": 70}), ("boll", {"days": 20, "width": 2}),
    ("momentum", {"days": 20, "up": 5, "down": 5}), ("streak", {"down_days": 3, "up_days": 3}),
    ("dca", {"every": 20, "times": 12})])
@pytest.mark.parametrize("start", [A, date(2022, 3, 15)])
def test_code_gives_same_trades_as_blanks(con, code, tpl, params, start):
    params = {"code": code, **params}
    src = to_code(tpl, params)
    assert lint.check(src) == []
    old = Engine(load(con, code), make(tpl)(params), cash=100_000, start=start, end=B).run()
    _, new = go(con, src, start=start, cash=100_000)
    pick = lambda r: [(t.t, t.side, t.status, round(t.qty, 6), round(t.price, 6), t.commission, t.stamp)
                      for t in r.trades if t.status in ("filled", "rejected")]
    assert pick(new) == pick(old)
    assert [d for d, _ in new.equity] == [d for d, _ in old.equity]
    assert all(abs(x - y) < 1e-4 for (_, x), (_, y) in zip(new.equity, old.equity))


# ---- 账本 ----
@pytest.mark.parametrize("name", ["equal", "rise", "fall"])
def test_examples_pass_independent_ledger_check(con, name):
    r, res = go(con, example(name))
    assert sum(t.status == "filled" for t in res.trades) > 50
    assert ledger(con, res) == []


def test_ledger_check_catches_mistakes(con):
    _, res = go(con, example("equal"))
    rows = [row(t) for t in res.trades]
    k = next(i for i, t in enumerate(rows) if t[3] == "filled")
    wrong = rows[:k] + [rows[k][:5] + (rows[k][5] + 0.02,) + rows[k][6:]] + rows[k + 1:]
    assert any("成交价" in x for x in check.check_ledger(con, wrong, res.equity, res.cash0))
    assert check.check_ledger(con, rows[:k] + rows[k + 1:], res.equity, res.cash0)


def test_costs_written_in_script_are_used(con):
    src = one("order_target_value('DEMOA', 50000 if context.current_dt.day % 2 else 0)").replace(
        "    run_daily", "    set_order_cost(OrderCost(close_tax=0.001, open_commission=0.0003, close_commission=0.0006, min_commission=1), type='stock')\n"
        "    set_slippage(FixedSlippage(0.02))\n    run_daily", 1)
    _, res = go(con, src)
    assert ledger(con, res, {"stock": (0.0003, 0.0006, 1.0, 0.0, 0.01, 0.001)}) == []


def test_t_plus_1_and_volume_limit(con):
    src = one("order('DEMOA', 1000)\norder_target('DEMOA', 0)")
    _, res = go(con, src, end=date(2021, 1, 4))
    assert [t.status for t in res.trades] == ["filled", "rejected"] and "T+1" in res.trades[1].note
    src = "def initialize(context):\n    set_option('order_volume_ratio', 0.0001)\n    run_daily(f)\n\ndef f(context):\n    order('DEMOA', 100000)\n"
    _, res = go(con, src, end=date(2021, 1, 4), cash=1e8)
    vol = con.execute("SELECT vol * 100 FROM daily WHERE ts_code = 'DEMOA' AND trade_date = '2021-01-04'").fetchone()[0]
    assert res.trades[0].qty == int(vol * 0.0001 / 100) * 100


def test_order_before_open_fills_at_open_and_after_close_does_not(con):
    _, res = go(con, one("order('DEMOA', 100)", "09:00"), end=date(2021, 1, 4))
    assert res.trades[0].status == "filled"
    r, res = go(con, one("order('DEMOA', 100)", "15:30"), end=date(2021, 1, 4))
    assert res.trades == [] and "收盘后" in r.logs[0][2]


# ---- 看不到未来 ----
def test_history_stops_yesterday_at_open_and_today_after_close(con):
    body = "d = attribute_history('DEMOA', 3)\nlog.info(d.index[-1].date() if len(d) else '')\n"
    for at, col in (("09:30", 1), ("15:30", 0)):
        r, _ = go(con, one(body, at), start=date(2021, 3, 1), end=date(2021, 3, 31))
        for day, _, text in r.logs:
            days = [x[0] for x in con.execute("SELECT trade_date FROM trade_calendar WHERE trade_date <= ? ORDER BY 1 DESC LIMIT 2", [day]).fetchall()]
            assert text == str(days[col])


def test_asking_for_the_future_is_an_error_with_line(con):
    e = fails(con, one("x = 1\nget_price('DEMOA', count=5, end_date=context.current_dt)"))
    assert e.line == 6 and "还不知道" in e.text
    assert "还不知道" in fails(con, one("get_price('DEMOA', start_date='2021-01-04', end_date='2024-01-01')")).text


@pytest.mark.parametrize("name", ["equal", "rise", "fall"])
def test_cutting_off_the_future_does_not_change_the_past(con, name):
    cut = date(2023, 5, 17)
    _, full = go(con, example(name))
    _, part = go(con, example(name), end=cut)
    con2 = con.cursor()
    con2.execute("CREATE OR REPLACE TEMP TABLE daily AS SELECT * FROM daily WHERE trade_date <= ?", [cut])
    _, gone = go(con2, example(name), end=cut)
    con2.close()
    want = [row(t) for t in full.trades if t.t <= cut]
    assert [row(t) for t in part.trades] == want == [row(t) for t in gone.trades]


# ---- 取数据 ----
def test_prices_are_adjusted_to_today_and_suspension_is_filled(con):
    r = script.Runner(con, one("pass"), A, B)
    r.panel.add(["DEMOA", "DEMOB"])
    jump = [d for d, f, p in con.execute("SELECT trade_date, adj_factor, lag(adj_factor) OVER (ORDER BY trade_date) FROM daily WHERE ts_code='DEMOA'").fetchall() if p and f != p][0]
    r.today, r.i, r.phase = jump, r.panel.day_ix[jump], "open"
    raw = con.execute("SELECT close, adj_factor FROM daily WHERE ts_code='DEMOA' AND trade_date < ? ORDER BY 1 LIMIT 0", [jump]).fetchall()
    close, f0 = con.execute("SELECT close, adj_factor FROM daily WHERE ts_code='DEMOA' AND trade_date < ? ORDER BY trade_date DESC LIMIT 1", [jump]).fetchone()
    f1 = con.execute("SELECT adj_factor FROM daily WHERE ts_code='DEMOA' AND trade_date = ?", [jump]).fetchone()[0]
    assert raw == [] and r.attribute_history("DEMOA", 1)["close"].iloc[0] == pytest.approx(close * f0 / f1)
    assert r.attribute_history("DEMOA", 1, fq=None)["close"].iloc[0] == close
    stop = [x[0] for x in con.execute("SELECT trade_date FROM suspend WHERE ts_code='DEMOB' ORDER BY 1").fetchall()]
    r.today, r.i = stop[-1], r.panel.day_ix[stop[-1]]
    before = con.execute("SELECT close FROM daily WHERE ts_code='DEMOB' AND trade_date < ? ORDER BY trade_date DESC LIMIT 1", [stop[0]]).fetchone()[0]
    d = r.get_price("DEMOB", count=3, fields=["open", "close", "volume", "paused"])
    assert (d["open"] == before).all() and (d["close"] == before).all() and (d["volume"] == 0).all() and (d["paused"] == 1).all()
    assert r.get_price("DEMOB", count=3, fields=["close"], fill_paused=False)["close"].isna().all()
    assert not (set(d.index.date) & set(r.attribute_history("DEMOB", 3).index.date))
    h = r.history(3, "1d", "close", ["DEMOA", "DEMOB"])
    assert list(h.columns) == ["DEMOA", "DEMOB"] and (h["DEMOB"] == before).all()
    five = r.get_price("DEMOA", count=2, frequency="5d")
    ten = r.get_price("DEMOA", count=10)
    assert five["high"].iloc[-1] == ten["high"].iloc[5:].max() and five["volume"].iloc[0] == pytest.approx(ten["volume"].iloc[:5].sum())


def test_valuation_query(con):
    body = ("q = query(valuation.code, valuation.market_cap).filter(valuation.market_cap > 0, valuation.code.in_(['DEMOA', 'DEMOB', 'DEMOC']))"
            ".order_by(valuation.market_cap.desc()).limit(2)\ndf = get_fundamentals(q)\nlog.info(list(df['code']), df['market_cap'].iloc[0])\n"
            "log.info(get_valuation('DEMOA', count=1)['pe_ratio'].iloc[0])")
    r, _ = go(con, one(body), start=date(2023, 6, 1), end=date(2023, 6, 1))
    want = con.execute("SELECT ts_code, total_mv / 1e4 FROM daily WHERE trade_date = '2023-05-31' AND ts_code <> 'DEMOD' ORDER BY 2 DESC LIMIT 2").fetchall()
    assert r.logs[0][2] == f"{[w[0] for w in want]} {want[0][1]}" and r.logs[1][2] == "10.0"


# ---- 定时 ----
def test_weekly_and_monthly_days(con):
    src = "def initialize(context):\n    run_monthly(a, 1)\n    run_monthly(b, -1)\n    run_weekly(c, 1)\n" + "".join(
        f"\ndef {x}(context):\n    log.info('{x}')\n" for x in "abc")
    r, _ = go(con, src, start=date(2021, 3, 10), end=date(2021, 5, 14))
    got = {x: [d for d, _, t in r.logs if t == x] for x in "abc"}
    cal = [x[0] for x in con.execute("SELECT trade_date FROM trade_calendar WHERE trade_date BETWEEN '2021-03-10' AND '2021-05-31' ORDER BY 1").fetchall()]
    month = lambda m: [d for d in cal if d.month == m]
    assert got["a"] == [month(3)[0], month(4)[0], month(5)[0]]  # 第一个月从开始那天数起
    assert got["b"] == [month(3)[-1], month(4)[-1]]  # 5 月最后一个交易日在回测结束以后，不会提前运行
    weeks = {}
    for d in cal:
        weeks.setdefault(d.isocalendar()[:2], d)
    assert got["c"] == [d for d in weeks.values() if d <= date(2021, 5, 14)]


# ---- 报错 ----
def test_lint_lists_everything_with_lines():
    src = "def initialize(context):\n    run_weekly(f, 1, '14:50')\n\ndef f(context):\n    get_index_stocks('000300.XSHG')\n    x = get_money_flow('a')\n"
    got = [(i.line, i.time) for i in lint.check(src)]
    assert got == [(2, "14:50"), (5, ""), (6, "")]
    assert lint.check("def initialize(context)\n    pass\n")[0].text == "末尾少了一个冒号「:」"
    assert "没找到 initialize" in lint.check("x = 1")[0].text
    for f in EX.glob("*.py"):
        assert lint.check(f.read_text(encoding="utf-8")) == []


@pytest.mark.parametrize("body,text", [
    ("x = 1\ny = x / base", "base 这个名字没有定义过"), ("a = {}\na['q']", "找不到 'q' 这一项"), ("a = 0\n1 / a", "除数是 0"),
    ("a = 1\norder('NOPE', 100)", "数据里没有 NOPE"), ("a = 1\norder('DEMOA', float('nan'))", "下单数量是空的"),
    ("import pandas as pd\npd.DataFrame().append(1)", "pd.concat"), ("a = 1\nhistory(5, '1m', 'close', ['DEMOA'])", "需要 1 分钟线")])
def test_runtime_errors_point_to_the_line(con, body, text):
    e = fails(con, one(body))
    assert e.line == 6 and text in e.text


def test_params_can_be_changed_and_run_can_be_stopped(con):
    src = to_code("ma_cross", {"code": "DEMOA", "short": 5, "long": 20})
    assert lint.constants(src) == {"FAST": 5, "SLOW": 20}
    _, x = go(con, src, params={"FAST": 3})
    _, y = go(con, to_code("ma_cross", {"code": "DEMOA", "short": 3, "long": 20}))
    assert [row(t) for t in x.trades] == [row(t) for t in y.trades]
    with pytest.raises(script.Stopped):
        go(con, src, on_step=lambda k, n, d: k < 5)


# ---- 没定义过的名字 ----
def test_undefined_names_are_found_before_running(con):
    assert set(script.Runner(con, one("pass"), A, B)._names()) - set(lint.NO_DATA) - set(lint.NOT_YET) - {"__name__"} == lint.API
    got = lint.check(one("x = [i for i in range(3)]\nx[0] = base * 2\nfor k, v in {}.items():\n    lost(k)"))
    assert [(i.line, i.text, i.warn) for i in got] == [(6, "base 这个名字没有定义过", False), (8, "lost 这个名字没有定义过", False)]
    ok = "from jqdata import *\nimport math as m\nN = 3\n\ndef initialize(context):\n    global k\n    k = N\n    run_daily(f)\n\ndef f(context):\n    def h(a, *b, **c):\n        return a, b, c, k, m.pi, z\n    z = 1\n    log.info(sorted([1], key=lambda q: -q), h(1), __name__)\n"
    assert lint.check(ok) == []
    maybe = "def initialize(context):\n    try:\n        a = xx\n    except NameError:\n        a = 1\n\ndef never(context):\n    return yy\n"
    assert [(i.line, i.warn) for i in lint.check(maybe)] == [(3, True), (8, True)]
    assert [(i.line, i.warn) for i in lint.check("from not_a_lib import *\ndef initialize(context):\n    SMA(1)\n")] == [(1, False), (3, True)]
    go(con, maybe, end=date(2021, 1, 8))


def test_names_that_need_no_import(con):
    src = """from kuanke.user_space_api import *

def initialize(context):
    enable_profile()
    set_commission(PerTrade(buy_cost=0.001, sell_cost=0.002, min_cost=7))
    g.n = 0
    run_daily(f)

def f(context):
    day: datetime.date = context.current_dt.date() + timedelta(days=1)
    assert isinstance(day, datetime.date) and math.floor(1.5) == mean([1, 1]) and isnan(float('nan'))
    g.n += 1
    if g.n == 1:
        order('DEMOA', 1000)
    if g.n == 5:
        order_target('DEMOA', 0)
"""
    assert lint.check("x: int = 1\n" + src) == []
    _, r = go(con, src, end=date(2021, 1, 29))
    buy, sell = r.trades
    assert buy.commission == pytest.approx(max(7, buy.qty * buy.price * 0.001), abs=0.011)
    assert sell.commission == pytest.approx(max(7, abs(sell.qty) * sell.price * 0.002), abs=0.011) and sell.stamp == 0


def test_written_number_decides_how_far_back_to_read(con):
    """脚本里写明 600，第一天就能取到 600 个交易日，体检上调 20% 也够。"""
    src = one("log.info(len(attribute_history('DEMOA', N, '1d', ['close'])))").replace("def initialize", "N = 600\n\ndef initialize", 1)
    for n in (600, 720):
        r = script.Runner(con, src, date(2024, 6, 3), date(2024, 6, 5), params={"N": n})
        r.run()
        assert r.logs[0][2] == str(n)


def test_missing_library_and_minute_data_are_told_before_running():
    src = """import numpy, json
import not_a_lib.x
from kuanke.wizard import *
try:
    import not_a_lib
except ImportError:
    pass

def initialize(context):
    attribute_history('DEMOA', 5, '1m')
    get_price('DEMOA', count=5, frequency='minute')
    history(5, unit='1d')
"""
    got = [(i.line, i.warn) for i in lint.check(src)]
    assert got == [(2, False), (3, False), (5, True), (10, False), (11, False)]
    assert "软件里没有这个库" in lint.check(src)[0].text and "需要 1 分钟线" in lint.check(src)[-1].text


# ---- 单独的进程 ----
@pytest.fixture(scope="module")
def db(con, tmp_path_factory):
    path = tmp_path_factory.mktemp("run") / "y.duckdb"
    con.execute(f"ATTACH '{path}' AS y")
    con.execute("COPY FROM DATABASE x TO y")
    con.execute("DETACH y")
    return str(path)


def spec(db, src, end=B):
    return {"db": db, "src": src, "start": str(A), "end": str(end), "cash": 200_000}


def test_separate_process_gives_same_result(con, db):
    src = example("equal") + "\nimport os\nos.write(1, b'junk\\n')\n"
    p = runner.start(spec(db, src))
    msgs = [json.loads(x) for x in p.stdout]
    assert p.wait() == 0 and msgs[-1]["type"] == "done" and any(m["type"] == "step" for m in msgs)
    _, res = go(con, example("equal"))
    assert msgs[-1]["equity"] == [[str(d), v] for d, v in res.equity]
    assert [(t["code"], t["qty"], t["price"]) for t in msgs[-1]["trades"]] == [(t.code, t.qty, t.price) for t in res.trades]


def test_process_reports_error_line_and_can_be_killed(db):
    p = runner.start(spec(db, one("a = 0\n1 / a")))
    last = json.loads(p.stdout.read().splitlines()[-1])
    assert (last["type"], last["line"], last["text"]) == ("error", 6, "除数是 0")
    p = runner.start(spec(db, one("log.info('go')\nwhile True:\n    pass")))
    assert json.loads(p.stdout.readline())["type"] == "open"
    assert json.loads(p.stdout.readline())["text"] == "go"
    p.kill()
    assert p.wait(5) != 0


def test_low_memory_suggests_three_years():
    first, last, pick = date(2009, 1, 5), date(2026, 12, 23), runner.whole_market(example("rise"))
    assert runner.suggest(first, last, pick, int(1e9)) == (date(2023, 12, 23), "现在可用内存只有 1.0 GB，先跑最近 3 年，免得电脑卡住")
    assert runner.suggest(first, last, pick, int(8e9)) == (date(2016, 12, 23), "")
    assert runner.suggest(first, last, runner.whole_market(example("equal")), int(1e9))[1] == ""
    assert runner.free_memory() > 0


def test_fetching_one_by_one_is_only_a_reminder():
    slow = "def initialize(context):\n    run_daily(f)\n\ndef f(context):\n    codes = %s\n    for s in codes:\n        attribute_history(s, 5)\n    x = [get_price(s, count=5) for s in codes]\n"
    got = lint.check(slow % "list(get_all_securities().index)")
    assert [(i.line, i.warn) for i in got] == [(7, True), (8, True)] and "一次取多只会快很多" in got[0].text
    assert lint.check(slow % "['DEMOA', 'DEMOB']") == []


PICKS = one("""now = get_current_data()
log.info([s for s in get_all_securities().index if not now[s].is_delisting])""")


def test_delisting_period_can_be_filtered_and_missing_mark_is_told(tmp_path):
    c = importer.connect(tmp_path / "d.duckdb")
    codes = ("DEMOA", "DEMOB")
    assert not importer.import_zip(c, sample.stock_pack(tmp_path, codes=codes)).error  # 旧包：没有这一列
    r, res = go(c, PICKS, end=date(2021, 3, 31))
    assert r.logs[-1][2] == "['DEMOA', 'DEMOB']" and r.unmarked_days() == len(res.equity)
    assert any("没有退市整理期标记" in x for x in notes.script_notes(res, r.unmarked_days()))
    new = tmp_path / "new"
    new.mkdir()
    pack = sample.stock_pack(new, codes=codes, version="v20260201", delisting={"DEMOB": date(2021, 3, 10)})
    assert not importer.import_zip(c, pack).error  # 新包盖上去，旧行也要有标记
    r, res = go(c, PICKS, end=date(2021, 3, 31))
    assert r.unmarked_days() == 0 and notes.script_notes(res, 0) == []
    assert {d: t for d, _, t in r.logs}[date(2021, 3, 9)] == "['DEMOA', 'DEMOB']"
    assert {d: t for d, _, t in r.logs}[date(2021, 3, 10)] == "['DEMOA']"
    c.close()


def test_script_never_sees_a_future_delisting_date(con):
    """退市日期是事后才知道的，只能用来算账：改掉它，退市以前脚本看到的东西和买卖都不能变。"""
    src = one("info = get_all_securities()\nx = get_security_info('DEMOA')\nlog.info(info.to_csv(), x.end_date, x.display_name)\norder_target('DEMOA', 100 if context.current_dt.day % 2 else 0)")
    seen = []
    for gone, name in (("NULL", "示例"), ("DATE '2021-03-17'", "示例退")):
        c = con.cursor()
        c.execute(f"CREATE OR REPLACE TEMP TABLE stock_basic AS SELECT ts_code, '{name}' AS name, DATE '2010-01-04' list_date, "
                  f"CASE WHEN ts_code = 'DEMOA' THEN {gone} END delist_date FROM (SELECT DISTINCT ts_code FROM daily)")
        r, res = go(c, src, end=date(2021, 3, 16))
        seen.append((r.logs, [row(t) for t in res.trades]))
        c.close()
    assert seen[0] == seen[1] and len(seen[0][1]) > 10


def test_long_suspension_is_not_taken_as_delisting(con):
    c = con.cursor()
    c.execute("CREATE OR REPLACE TEMP TABLE daily AS SELECT * FROM daily WHERE ts_code <> 'DEMOA' OR trade_date <= '2025-03-10'")
    c.execute("CREATE OR REPLACE TEMP TABLE stock_basic AS SELECT 'DEMOB' ts_code, '示例' AS name, DATE '2010-01-04' list_date, NULL::DATE delist_date")
    src = one("if context.current_dt.date().isoformat() == '2025-03-03':\n    order('DEMOA', 1000)")
    r, res = go(c, src, start=date(2025, 1, 2))
    assert "DEMOA" in r.pos and not [t for t in res.trades if t.status == "delisted"]
    c.close()


def test_delisted_holding_becomes_cash_at_last_close(con):
    c = con.cursor()
    c.execute("CREATE OR REPLACE TEMP TABLE daily AS SELECT * FROM daily WHERE ts_code <> 'DEMOA' OR trade_date <= '2021-03-10'")
    c.execute("CREATE OR REPLACE TEMP TABLE stock_basic AS SELECT 'DEMOB' ts_code, '示例' AS name, DATE '2010-01-04' list_date, NULL::DATE delist_date")
    src = one("if context.current_dt.date().isoformat() == '2021-03-01':\n    order('DEMOA', 1000)")
    r, res = go(c, src, end=date(2021, 3, 31))
    buy, out = [t for t in res.trades if t.status != "adjust"]
    close = c.execute("SELECT close FROM daily WHERE ts_code = 'DEMOA' AND trade_date = '2021-03-10'").fetchone()[0]
    assert (out.t, out.status, out.qty, out.price) == (date(2021, 3, 11), "delisted", 1000, close)
    assert not r.pos and res.equity[-1][1] == pytest.approx(200_000 - buy.amount - buy.commission + 1000 * close)
    assert ledger(c, res) == [] and round_trips(res, r.market)[0].closed == date(2021, 3, 11)
    c.close()


# ---- 各板块的申报数量，用独立核对程序再查一遍 ----
@pytest.fixture(scope="module")
def boards(tmp_path_factory):
    d = tmp_path_factory.mktemp("boards")
    c = importer.connect(d / "b.duckdb")
    assert not importer.import_zip(c, sample.stock_pack(d, codes=("600001.SH", "688001.SH", "920001.BJ", "300001.SZ"))).error
    yield c
    c.close()


@pytest.mark.parametrize("code", ["600001.SH", "688001.SH", "920001.BJ", "300001.SZ"])
@pytest.mark.parametrize("tpl,params,cash", [("ma_cross", {"short": 5, "long": 20}, 20_000), ("grid", {"step": 2, "units": 5}, 60_000)])
def test_boards_agree_with_checker_and_script(boards, code, tpl, params, cash):
    params = {"code": code, **params}
    old = Engine(load(boards, code), make(tpl)(params), cash=cash, start=A, end=B).run()
    assert check.compare(old, check.verify(boards, code, tpl, params, cash=cash, start=A, end=B)) == []
    _, new = go(boards, to_code(tpl, params), cash=cash)
    assert ledger(boards, new) == []
    pick = lambda r: [(t.t, t.side, t.status, round(t.qty, 6), t.note) for t in r.trades if t.status in ("filled", "rejected")]
    assert pick(new) == pick(old)


def test_checker_rejects_100_star_shares(boards):
    _, res = go(boards, one("order_target_value('688001.SH', 5000 if context.current_dt.day % 2 else 0)"))
    rows = [row(t) for t in res.trades]
    k = next(i for i, t in enumerate(rows) if t[2:4] == ("buy", "filled"))
    wrong = rows[:k] + [rows[k][:4] + (100,) + rows[k][5:]] + rows[k + 1:]
    assert ledger(boards, res) == []
    assert any("买入数量不合规定" in x for x in check.check_ledger(boards, wrong, res.equity, res.cash0))


EVERYTHING = one("""now, info = get_current_data(), get_all_securities()
for s in ['DEMOA', 'DEMOB', 'DEMOD']:
    x, y = now[s], get_security_info(s)
    log.info(s, x.name, x.is_st, x.is_delisting, x.paused, x.day_open, x.high_limit, x.low_limit, x.last_price, vars(y))
    for fq in ('pre', 'post', None):
        log.info(get_price(s, end_date=context.previous_date, count=9, fields=['open', 'close', 'volume', 'factor', 'high_limit', 'paused'], fq=fq).to_csv())
    log.info(attribute_history(s, 5).to_csv())
log.info(info.to_csv(), get_extras('is_st', ['DEMOA'], end_date=context.previous_date, count=3).to_csv())
log.info(get_fundamentals(query(valuation)).to_csv(), get_valuation(['DEMOA'], end_date=context.previous_date, count=2).to_csv())
order_target('DEMOA', 1000 if context.current_dt.day % 2 else 0)
order_target_value('DEMOB', 30000)""")


@pytest.mark.parametrize("history", [False, True])
def test_nothing_from_the_future_reaches_the_script(con, history):
    """把某一天以后的价格、因子、ST、退市标记、名称、退市日期全改掉，那天以前脚本看到的和买卖的都不能变。"""
    cut, seen = date(2021, 6, 30), []
    for later in (False, True):
        c = con.cursor()
        x = f"(trade_date > '{cut}' AND {later})"
        k = f"CASE WHEN {x} THEN 1.7 ELSE 1 END"
        cols = {r[0] for r in c.execute("DESCRIBE daily").fetchall()}
        swap = [f"{n} * {k} AS {n}" for n in ("open", "high", "low", "close", "pre_close", "up_limit", "down_limit", "adj_factor", "vol", "amount") if n in cols]
        c.execute(f"CREATE OR REPLACE TEMP TABLE daily AS SELECT * REPLACE ({', '.join(swap)}), {x}::INT is_st, {x}::INT is_delisting, "
                  f"10.0 * {k} AS pe_ttm, (trade_date - DATE '2015-01-05') AS listed_days FROM daily")
        c.execute(f"CREATE OR REPLACE TEMP TABLE stock_basic AS SELECT DISTINCT ts_code, '{'*ST新名退' if later else '原名'}' AS name, DATE '2015-01-05' list_date, "
                  f"{'DATE' if later else 'NULL::DATE --'} '2021-07-20' \n AS delist_date FROM daily" + (" WHERE ts_code <> 'DEMOB'" if later else ""))
        if history:
            c.execute(f"CREATE OR REPLACE TEMP TABLE name_history AS SELECT * FROM (VALUES ('DEMOA', '老名字', DATE '2015-01-05'), ('DEMOA', 'ST老名字', DATE '2021-03-01'), "
                      f"('DEMOB', '{'后来的名字' if later else '别的名字'}', DATE '2021-07-15')) t(ts_code, name, start_date)")
        r, res = go(c, EVERYTHING, start=date(2021, 1, 20), end=date(2021, 8, 31))
        seen.append(([x for x in r.logs if x[0] <= cut and x[1] == "info"], [row(t) for t in res.trades if t.t <= cut], [v for t, v in res.equity if t <= cut]))
        after = [x for x in r.logs if x[0] > cut]
        seen[-1] += (after,)
        c.close()
    assert len(seen[0][0]) > 1000 and len(seen[0][1]) > 50
    assert seen[0][:3] == seen[1][:3]
    assert seen[0][3] != seen[1][3]  # 改动确实生效了


def test_renamed_code_is_one_stock_not_a_delisting(con):
    """换过代码的（真实的有 3 只）：旧代码那份行情是重复的，只算一只；脚本写旧代码时换成新代码，持仓不会变成退市。"""
    c = con.cursor()
    c.execute("CREATE OR REPLACE TEMP TABLE daily AS SELECT * FROM daily UNION ALL "
              "SELECT * REPLACE ('OLD' AS ts_code) FROM daily WHERE ts_code = 'DEMOA' AND trade_date <= '2021-03-10'")
    c.execute("CREATE OR REPLACE TEMP TABLE stock_basic AS SELECT DISTINCT ts_code, '示例' AS name, DATE '2010-01-04' list_date, NULL::DATE delist_date FROM daily WHERE ts_code <> 'OLD'")
    r, res = go(c, one("log.info(len(get_all_securities()), 'OLD' in get_all_securities().index)\norder_target('OLD', 1000)"), end=date(2021, 5, 31))
    n = con.execute("SELECT count(DISTINCT ts_code) FROM daily").fetchone()[0]
    assert {x[2] for x in r.logs if x[1] == "info"} == {f"{n} False"}
    assert any("后来改成了 DEMOA" in x[2] for x in r.logs)
    assert {t.code for t in res.trades} == {"DEMOA"} and not [t for t in res.trades if t.status == "delisted"]
    c.close()


def test_renamed_code_without_old_rows(con, monkeypatch):
    """新的数据包里没有旧代码的行情：靠写在规则里的对照表。"""
    monkeypatch.setitem(rules.RENAMED, "OLD", "DEMOA")
    monkeypatch.setitem(rules.RENAMED, "OLD2", "NOTHERE")
    r, res = go(con, one("order_target('OLD', 1000)"), end=date(2021, 5, 31))
    assert {t.code for t in res.trades} == {"DEMOA"} and r.panel.renamed == {"OLD": "DEMOA"}


def test_real_name_of_the_day(con):
    """有改名记录时给当天的真名，记录开始以前给代码；没有记录的给代码。"""
    c = con.cursor()
    c.execute("CREATE OR REPLACE TEMP TABLE name_history AS SELECT * FROM (VALUES ('DEMOA', '原名', DATE '2021-01-06'), ('DEMOA', 'ST原名', DATE '2021-01-08')) t(ts_code, name, start_date)")
    r, _ = go(c, one("n = get_current_data()\nlog.info(n['DEMOA'].name, get_security_info('DEMOA').display_name, n['DEMOB'].name, get_all_securities().display_name['DEMOA'])"), start=date(2021, 1, 5), end=date(2021, 1, 8))
    assert [x[2] for x in r.logs] == ["DEMOA DEMOA DEMOB DEMOA"] + ["原名 原名 DEMOB DEMOA", "原名 原名 DEMOB 原名", "ST原名 ST原名 DEMOB 原名"]  # 名单默认是昨天的
    c.close()


def test_name_use_is_reminded():
    assert [i.warn for i in lint.check(one("x = [s for s in ['A'] if '银行' in get_current_data()[s].name]"))] == [True]
    assert lint.check(one("x = [s for s in ['A'] if 'ST' not in get_current_data()[s].name and '退' not in get_current_data()[s].name]")) == []


# ---- 换代码记录 ----
def with_old(con, only_after=None):
    """DEMOA 在 2021-03-10 之后由 OLD 换来：旧包的样子，旧代码那份是重复的。"""
    c = con.cursor()
    less = f"WHERE NOT (ts_code = 'DEMOA' AND trade_date <= '{only_after}')" if only_after else ""
    c.execute(f"CREATE OR REPLACE TEMP TABLE daily AS SELECT * FROM daily {less} UNION ALL "
              "SELECT * REPLACE ('OLD' AS ts_code) FROM daily WHERE ts_code = 'DEMOA' AND trade_date <= '2021-03-10'")
    c.execute("CREATE OR REPLACE TEMP TABLE code_change AS SELECT 'OLD' old_code, 'DEMOA' new_code, DATE '2021-03-11' change_date")
    return c


ACROSS = one("""p = context.portfolio.positions['%s']
log.info(p.total_amount, p.closeable_amount, p.avg_cost)
order_target('%s', {8: 1000, 9: 1500, 10: 2100, 11: 700, 12: 900}.get(context.current_dt.day, 1200))""")


def test_holding_cost_and_orders_go_on_across_a_code_change(con):
    c = with_old(con)
    span = dict(start=date(2021, 3, 1), end=date(2021, 3, 31))
    (ra, a), (rb, b) = go(c, ACROSS % ("OLD", "OLD"), **span), go(con, ACROSS % ("DEMOA", "DEMOA"), **span)
    assert [row(t) for t in a.trades] == [row(t) for t in b.trades] and a.equity == b.equity
    assert [x for x in ra.logs if x[1] == "info"] == [x for x in rb.logs if x[1] == "info"]
    assert {date(2021, 3, d) for d in (10, 11, 12)} <= {t.t for t in a.trades if t.status == "filled"}  # 换代码前后每天都有买卖
    assert ledger(c, a) == []
    c.close()


def test_overnight_order_goes_on_across_a_code_change(con):
    """填空那套今天收盘下单、明天开盘成交：把换代码的日子放在每一次下单和成交之间，结果都要一样。"""
    params = {"code": "DEMOA", "short": 5, "long": 20}
    want = Engine(load(con, "DEMOA"), make("ma_cross")(params), start=A, end=B).run()
    for t in [x.t for x in want.trades if x.status == "filled"][:6]:
        c = con.cursor()
        c.execute(f"CREATE OR REPLACE TEMP TABLE daily AS SELECT * FROM daily UNION ALL SELECT * REPLACE ('OLD' AS ts_code) FROM daily WHERE ts_code = 'DEMOA' AND trade_date < '{t}'")
        c.execute(f"CREATE OR REPLACE TEMP TABLE code_change AS SELECT 'OLD' old_code, 'DEMOA' new_code, DATE '{t}' change_date")
        new = market.renamed(c, "OLD")["OLD"]
        got = Engine(load(c, new), make("ma_cross")({**params, "code": new}), start=A, end=B).run()
        assert (got.trades, got.equity) == (want.trades, want.equity)
        c.close()


def test_history_left_under_the_old_code_is_told(con):
    c = with_old(con, only_after="2021-03-10")
    with pytest.raises(script.ScriptError, match="请重新导入"):
        go(c, one("order('OLD', 100)"), end=date(2021, 3, 31))
    c.close()


def test_code_change_table_replaces_the_built_in_list(tmp_path, monkeypatch):
    """北交所换成 920 开头的，包里只有新代码的行情和一份换代码记录；换过两次的也要认。"""
    c = importer.connect(tmp_path / "n.duckdb")
    assert not importer.import_zip(c, sample.stock_pack(tmp_path, codes=("920001.BJ", "600001.SH"))).error
    pack = sample._write_pack(tmp_path, "示例_换代码", "v20261231", {"code_change": (
        "old_code VARCHAR, new_code VARCHAR, change_date DATE",
        [("430001.BJ", "830001.BJ", date(2021, 2, 1)), ("830001.BJ", "920001.BJ", date(2021, 3, 1)), ("870009.BJ", "920009.BJ", date(2021, 3, 1))])})
    assert not importer.import_zip(c, pack).error
    monkeypatch.setitem(rules.RENAMED, "OLD", "600001.SH")
    assert market.renamed(c) == {"430001.BJ": "920001.BJ", "830001.BJ": "920001.BJ"}  # 有这份就不用程序里的；没有行情的不算
    assert market.renamed(c, "430001.BJ") == {"430001.BJ": "920001.BJ"}
    for code in ("830001.BJ", "830001", "430001"):
        _, res = go(c, one(f"order_target('{code}', 150)"), start=date(2021, 2, 1), end=date(2021, 3, 31), cash=100_000)
        assert [(t.code, t.qty) for t in res.trades if t.status == "filled"] == [("920001.BJ", 150)]
    c.close()


def test_whole_market_run_tells_history_left_under_the_old_code(db, tmp_path):
    """从全市场选股时照常跑完，结果说明里写出是哪一只。"""
    path = tmp_path / "cut.duckdb"
    shutil.copy(db, path)
    c = duckdb.connect(str(path))
    c.execute("CREATE TABLE code_change AS SELECT 'OLD' old_code, 'DEMOA' new_code, DATE '2021-03-11' change_date")
    c.execute("UPDATE daily SET ts_code = 'OLD' WHERE ts_code = 'DEMOA' AND trade_date <= '2021-03-10'")
    c.close()
    p = runner.start(spec(str(path), one("order('DEMOB', 100)\nget_all_securities()")))
    out = [json.loads(x) for x in p.stdout.read().splitlines()]
    done = next(m for m in out if m["type"] == "done")
    assert [n for n in done["notes"] if "OLD 后来改成了 DEMOA" in n and "请重新导入" in n]
    p = runner.start(spec(db, one("order('DEMOB', 100)\nget_all_securities()")))
    done = next(m for m in map(json.loads, p.stdout.read().splitlines()) if m["type"] == "done")
    assert not [n for n in done["notes"] if "后来改成了" in n]


def alive(pid: int) -> bool:
    if sys.platform == "win32":  # 在 Windows 上 os.kill(pid, 0) 不是查询，会真的发信号
        return str(pid) in subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True, errors="replace").stdout
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def test_input_does_not_wait_forever(db):
    p = runner.start(spec(db, one("input()")))
    last = json.loads(p.stdout.read().splitlines()[-1])
    assert last["type"] == "error" and last["line"] == 5


def test_script_process_ends_when_the_software_is_gone(db, tmp_path):
    """开脚本的那个进程没了，跑着死循环的脚本也要自己结束。"""
    (tmp_path / "p.py").write_text(
        "import json, sys, os\nfrom zsbt import runner\np = runner.start(json.loads(sys.argv[1]))\nprint(p.pid, p.stdout.readline(), flush=True)\nos._exit(0)\n", encoding="utf-8")
    root = str(Path(runner.__file__).parent.parent)
    out = subprocess.run([sys.executable, str(tmp_path / "p.py"), json.dumps(spec(db, one("while True:\n    pass")))],
                         capture_output=True, text=True, env={**os.environ, "PYTHONPATH": root}, timeout=20).stdout
    pid = int(out.split()[0])
    for _ in range(100):
        if not alive(pid):
            return
        time.sleep(0.1)
    os.kill(pid, 9)
    raise AssertionError("脚本进程还在")


def test_order_after_delisting_says_so(con):
    c = con.cursor()
    c.execute("CREATE OR REPLACE TEMP TABLE daily AS SELECT * FROM daily WHERE ts_code <> 'DEMOA' OR trade_date <= '2021-03-10'")
    c.execute("CREATE OR REPLACE TEMP TABLE stock_basic AS SELECT DISTINCT ts_code, '示例' AS name, DATE '2010-01-04' list_date, "
              "CASE WHEN ts_code = 'DEMOA' THEN DATE '2021-03-10' END delist_date FROM daily")
    _, res = go(c, one("order('DEMOA', 100)"), start=date(2021, 3, 8), end=date(2021, 3, 12))
    assert [t.note for t in res.trades if t.status == "rejected"] == ["已经退市，不能买卖"] * 2
    c.close()


def test_benchmark_not_in_data_is_told(db):
    p = runner.start({**spec(db, one("pass").replace("def initialize(context):\n", "def initialize(context):\n    set_benchmark('999999.SH')\n"), end=date(2021, 6, 30)), "health": True})
    h = next(m for m in map(json.loads, p.stdout.read().splitlines()) if m["type"] == "health")
    assert "999999.SH" in h["items"][0]["text"] and "没写" not in h["items"][0]["text"]
