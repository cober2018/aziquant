"""体检脚本的回归用例：该查出来的要查出来，正常写法不能误报。"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1] / "strategy_checkup"
sys.path.insert(0, str(ROOT))
import check

HEAD = "def initialize(context):\n    set_option('avoid_future_data', %s)\n    run_daily(trade, time='%s')\n"


def found(src, tips=False):
    return {(r, lv) for r, lv, _ in check.Checkup(src).run() if tips or lv != check.TIP}


def jq(body, guard=False, at="9:35"):
    return HEAD % (guard, at) + "def trade(context):\n" + "".join("    %s\n" % x for x in body.split("\n"))


TODAY = "p = get_price('000001.XSHE', end_date=context.current_dt, count=5, frequency='daily', fields=['close'])"


@pytest.mark.parametrize("src, rule, level", [
    (jq(TODAY), "F4", check.MUST),
    (jq("today = context.current_dt.date()\n" + TODAY.replace("context.current_dt", "today")), "F4", check.MUST),
    (jq("pick(context.current_dt)") + "def pick(d):\n    return get_price('000001.XSHE', end_date=d, count=5)\n", "F4", check.MUST),
    (jq("s = get_index_stocks('000300.XSHG', date=datetime.now())"), "S1", check.MUST),
    (jq("s = get_index_stocks('000300.XSHG', '2023-01-03')"), "S3", check.ASK),
    (jq("q = get_fundamentals(query(income), statDate='2020q1')"), "F6", check.ASK),
    ("def initialize(c):\n    set_order_cost(OrderCost(close_tax=0, open_commission=0, close_commission=0), type='fund')\n    run_daily(f)\n", "C1", check.MUST),
    ("import backtrader as bt\nc = bt.Cerebro()\nc.run()\n", "C2", check.MUST),
    ("from backtesting import Backtest\nBacktest(d, S, cash=1000)\n", "C2", check.MUST),
    ("import vectorbt as vbt\nvbt.Portfolio.from_signals(p, e, x)\n", "C2", check.MUST),
    ("cash = 1e5\nfor i in range(9):\n    if p[i] > 1:\n        cash -= p[i] * 100\n", "C2", check.MUST),
    ("fee = 0.001\ndf['ret'] = df.close.pct_change()\nnav = (1 + df.ret * df.pos).cumprod()\n", "C5", check.MUST),
    ("fee = 0\ndf['ret'] = df.close.pct_change()\nnav = (1 + df.ret * df.pos - fee).cumprod()\n", "C1", check.MUST),
    ("df['ret'] = df.close / df.close.shift(1) - 1\ndf.loc[df.close > df.ma5, 'pos'] = 1\nnav = (1 + df.pos * df.ret - fee).cumprod()\n", "F8", check.MUST),
    ("m = s.rolling(5, center=True).mean()\n", "F2", check.MUST),
    ("for i in range(9):\n    if close[i + 1] > close[i]:\n        buy()\n", "F7", check.ASK),
    ("import akshare as ak\ns = ak.stock_zh_a_spot_em()\nnav = (1 + ret).cumprod()\n", "S1", check.MUST),
    ("pool = ['600519.SH', '000858.SZ', '300750.SZ', '601318.SH', '000333.SZ']\n", "S4", check.ASK),
    # 1.0.1 补的写法
    ("class A:\n    def buy(self, p, n):\n        amt = p * n\n        fee = amt * self.rate\n        self.cash -= amt\n        self.log.append([p, round(fee, 2)])\n    def sell(self, p, n):\n        self.cash += p * n\n", "C5", check.ASK),
    ("P = {'commission': 0.0003}\nr = pos.shift(1) * df.close.pct_change()\nnav = (1 + r).cumprod()\nprint(P['commission'])\n", "C5", check.ASK),
    ("def cut(df):\n    out = df.copy()\n    out['r'] = out['r'] - out['t'] * FEE\n    return out\ncut(df)\nnav = (1 + df['r']).cumprod()\nret = nav\n", "C8", check.ASK),
    ("turn = pos.diff().sum(axis=1).abs()\nnet = ret - turn * FEE\nnav = (1 + net).cumprod()\n", "C9", check.ASK),
    ("def cost(t, fee):\n    return t * fee / 10000\nnet = ret - cost(t, 0.0003)\nnav = (1 + net).cumprod()\n", "C10", check.ASK),
    ("for i in d:\n    bar = k.loc[i]\n    px = bar['open']\n    if bar['high'] > bar['top']:\n        cash -= px * n\n", "F14", check.ASK),
    (jq("df = get_price('000300.XSHG', start_date='2014-01-01', end_date='2023-12-29', fields=['close'])"), "F17", check.ASK),
    (jq("df = get_fundamentals(q, date='2024-03-29')"), "S3", check.ASK),
    ("m = c.groupby(c.index.to_period('M')).last()\nsig = (m > m.rolling(6).mean()).astype(int)\npos = pd.Series(c.index.to_period('M'), index=c.index).map(sig).shift(1)\n", "F18", check.ASK),
    ("F = os.path.join('data', 'zz500_cons_20240628.csv')\ndef rd(p):\n    return pd.read_csv(p)['code'].tolist()\ncodes = rd(F)\n", "S7", check.ASK),
    ("x = pd.merge_asof(a, b, on='date', direction='nearest')\n", "F3", check.ASK),
    ("p = find_peaks(close)\n", "F2", check.ASK),
    ("buy_price = row['low']\n", "F16", check.ASK),
    ("m.fit(X, y)\np = m.predict(X)\n", "F9", check.ASK),
    ("best = (px.iloc[-1] / px.iloc[0]).nlargest(10)\n", "F9", check.ASK),
    ("big = total_mv.iloc[-1].nlargest(300)\n", "S8", check.ASK),
    ("pool = '600519,000858,300750,601318,000333'.split(',')\n", "S4", check.ASK),
    ("ok = px.count() == len(px)\n", "S5", check.ASK),
    ("nav = 1\nfor d in days:\n    nav *= 1 + r[d]\n", "C2", check.ASK),
    ("cash = 1e5\nfor i in d:\n    fee = p[i] * 100 * rate\n    total_fee += fee\n    cash -= p[i] * 100\n", "C5", check.ASK),
    ("wk = s.resample('W-FRI', label='left').last()\n", "F11", check.ASK),
    (jq("p = get_price('000001.XSHE', end_date=context.current_dt + timedelta(days=5), count=9)"), "F12", check.ASK),
    (jq("d = calendar.monthrange(y, m)[1]\np = get_price('000001.XSHE', end_date=date(y, m, d), count=9)"), "F12", check.ASK),
    (jq("p = get_price('000001.XSHE', end_date=context.run_params.end_date, count=9)"), "F13", check.ASK),
    (jq("s = get_index_stocks('000300.XSHG', date=context.run_params.end_date)"), "S8", check.ASK),
    ("for i in range(9):\n    r = df.iloc[i]\n    if r['close'] > r['up']:\n        px = r['open']\n", "F14", check.ASK),
    ("df['m'] = df.groupby(['year', 'month'])['close'].transform('last')\n", "F15", check.ASK),
    ("x = pd.merge_asof(px, fin, left_on='trade_date', right_on='report_date')\ny = x[x.roe > 10]\n", "F6", check.ASK),
    ("def pos(close):\n    return (close > close.rolling(5).mean()).astype(int)\ndef run(close, w):\n    r = close.pct_change()\n    return (w * r - fee).cumsum()\nw = pos(close)\nrun(close, w)\n", "F8", check.ASK),
    ("def bt(ret, pos, fee=0):\n    net = ret * pos - pos.diff().abs() * fee\n    return (1 + net).cumprod()\nbt(r, p)\n", "C7", check.ASK),
    ("ret = c.pct_change()\ndf['net'] = ret * pos.shift(1) - fee * 0.5\nnav = (1 + ret * pos.shift(1)).cumprod()\n", "C8", check.ASK),
    ("turn = w.sum(axis=1).diff().abs()\nnet = ret - turn * fee\nnav = (1 + net).cumprod()\n", "C9", check.ASK),
    ("W = 10000\nFEE = 3 // W\ndf['ret'] = df.close.pct_change()\nnav = (1 + df.ret * df.pos.shift(1) - FEE).cumprod()\n", "C1", check.MUST),
    ("m = m[m['out_date'].isna()]\n", "S6", check.ASK),
    ("m = m[m['list_status'] == 'L']\n", "S6", check.ASK),
    ("ok = px.iloc[-1].notna()\n", "S5", check.ASK),
    ("codes = pd.read_csv('hs300成分.csv')['code'].tolist()\n", "S7", check.ASK),
])
def test_catches(src, rule, level):
    assert (rule, level) in found(src)


@pytest.mark.parametrize("src", [
    "ok = m['out_date'].isna() | (m['out_date'] > day)\n",
    "@dataclass\nclass C:\n    buy: float = 0.0003\ndef bt(c):\n    d = pos.diff().fillna(0)\n    x = d.clip(lower=0).sum(axis=1) * c.buy\n    return (pos * ret).sum(axis=1) - x\nnav = (1 + bt(C())).cumprod()\n",
    "m = c.groupby(c.index.to_period('M')).last()\nsig = (m > m.rolling(6).mean()).astype(int).shift(1)\npos = pd.Series(c.index.to_period('M'), index=c.index).map(sig)\n",
    "for i in d:\n    b = k.loc[i]\n    if b['high'] == b['low']:\n        px = b['open']\n",
    "lot = int(cash / (px * (1 + FEE_RATE)) / 100) * 100\nFEE_RATE = 0.0003\n",
    "nav = (1 + (w.shift(1) * r).sum(axis=1) - chg * buy).cumprod()\nbuy = 0.0003\n",
    "def one(r, chg, buy=0.0003, sell=0.0013):\n    r -= chg * buy + chg * sell\n    return r\nport = one(ret, c)\nnav = (1 + port).cumprod()\n",
    "def pos(close):\n    w = (close > close.rolling(5).mean()).astype(int)\n    return w.shift(1)\nw = pos(close)\nr = close.pct_change()\nnav = (1 + w * r - fee).cumprod()\n",
    "wk = s.resample('W-FRI').last()\n",
    jq("p = get_price('000001.XSHE', end_date=context.current_dt + timedelta(days=-1), count=9)"),
    jq(TODAY, guard=True),                                      # 平台会报错，不会悄悄用到
    jq(TODAY, at="15:30"),                                      # 收盘后运行
    jq(TODAY, at="after_close"),
    jq(TODAY.replace("context.current_dt", "context.previous_date")),
    jq(TODAY.replace("'close'", "'open'")),                     # 开盘价当时已知
    jq(TODAY.replace("daily", "1m")),
    jq("d = get_trade_days(end_date=context.current_dt, count=2)[0]\n" + TODAY.replace("context.current_dt", "d")),
    jq("s = get_index_stocks('000300.XSHG')\ns = get_index_stocks('000300.XSHG', date=None)"),  # 默认就是当时
    "df['label'] = df.close.shift(-5) / df.close - 1\n" "# 未来函数 shift(-1)\n",
    "fee = 0.001\ndf['ret'] = df.close.pct_change()\ndf['pos'] = (df.close > df.ma5).shift(1)\n"
    "nav = (1 + df.pos * df.ret - fee * df.pos.diff().abs()).cumprod()\n",
    "fee = 0.001\ndf['sig'] = np.where(df.close > df.ma5, 1, 0)\ndf['sig'] = df['sig'].shift(1)\ndf['ret'] = df.close.pct_change()\n"
    "nav = (1 + df.sig * df.ret - fee).cumprod()\n",
    "blacklist = ['600519.SH', '000858.SZ', '300750.SZ', '601318.SH', '000333.SZ']\n",
    "pool = ['510300.SH', '159915.SZ', '518880.SH', '513100.SH', '511010.SH', '000300.SH']\n",
    "for i in range(9):\n    if stock_list[i + 1] == 'x':\n        pass\n",
])
def test_no_false_alarm(src):
    assert not {x for x in found(src) if x[0] != "F1" or x[1] == check.MUST}


def test_examples():
    got = {p.name[0]: {r for r, lv, _ in check.check_file(p)["found"] if lv == check.MUST}
           for p in (ROOT / "examples").glob("*.py")}
    assert got == {"1": {"F1", "F8"}, "2": {"C2"}, "3": {"S1"}, "4": set()}
    assert check.check_file(next((ROOT / "examples").glob("4*")))["found"] == []


def test_files(tmp_path):
    (tmp_path / "gbk.py").write_bytes("# 中文\nx = 1\n".encode("gbk"))
    (tmp_path / "py2.py").write_text("print 'a'\n")
    (tmp_path / "bad.ipynb").write_text("{")
    (tmp_path / "n.ipynb").write_text('{"cells":[{"cell_type":"code","source":["%matplotlib inline\\n","m = s.rolling(3, center=True).mean()"]}]}')
    r = {p.name: check.check_file(p) for p in tmp_path.iterdir()}
    assert r["gbk.py"]["error"] is None and "第 1 行" in r["py2.py"]["error"] and r["bad.ipynb"]["error"]
    assert r["n.ipynb"]["found"] == [("F2", check.MUST, 2)]


def test_shift_named_column():
    assert ("F1", check.MUST) in found("df['x'] = df.close.shift(-1)\nbuy = df['x'] > df.close\n")
    assert ("F1", check.ASK) in found("m = df['mark'].shift(-1)\nchanged = m != df['mark']\n")


def result(path, text, enc="utf-8"):
    path.write_bytes(text.encode(enc))
    return check.summary(check.check_file(path))


def test_not_a_backtest(tmp_path):
    assert result(tmp_path / "a.py", "") == check.NOT_CHECKED
    assert result(tmp_path / "b.py", "import os\nprint(os.getcwd())\n") == check.NOT_CHECKED
    assert result(tmp_path / "c.ipynb", '{"cells": []}') == check.NOT_CHECKED
    assert check.summary(check.check_file(next((ROOT / "examples").glob("4*")))) == "没发现问题"


def test_gbk_file(tmp_path):
    """Windows 上旧编辑器存的文件：能读，中文原样进报告。"""
    src = "# 编码是 GBK\ndf['均线'] = df['收盘'].rolling(5, center=True).mean()  # 居中\n"
    path = tmp_path / "老策略.py"
    assert result(path, src, "gbk") == "确定有问题 1 项"
    page = check.write_report([check.check_file(path)], tmp_path / "报告").read_text(encoding="utf-8")
    assert "居中" in page and "收盘" in page


def test_summary_lists_skipped(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "s").mkdir()
    (tmp_path / "s" / "empty.py").write_text("")
    (tmp_path / "s" / "ok.py").write_bytes(next((ROOT / "examples").glob("4*")).read_bytes())
    check.main([str(tmp_path / "s")])
    out = capsys.readouterr().out
    assert out.index("ok.py：没发现问题") < out.index("下面这些没有检查") < out.index("empty.py：" + check.NOT_CHECKED)
