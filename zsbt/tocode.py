"""把填空规则变成 Python 代码。变出来的代码和填空引擎逐笔一致，由 tests/test_script.py 保证。"""
from __future__ import annotations

NAMES = {
    "ma_cross": "均线交叉", "grid": "网格", "buy_hold": "一直拿着",
    "donchian": "突破新高", "price_ma": "站上均线", "rsi": "超跌反弹",
    "boll": "布林带", "momentum": "顺势追涨", "streak": "连跌连涨", "dca": "定期定投",
}

HEAD = '''# {name}：由填空规则变成的代码，可以直接改

STOCK = '{code}'
{params}

def initialize(context):
{init}    set_option('use_real_price', True)
    run_daily(trade, time='09:30')


def trade(context):
    # 每天开盘时运行。这时只看得到昨天为止的价格
'''
WAIT = '''    if context.previous_date < context.run_params.start_date:
        return      # 第一天先看，第二天开始买卖
    if get_price(STOCK, end_date=context.previous_date, count=1, fields=['paused'])['paused'].iloc[-1]:
        return      # 昨天停牌，没有新的价格
'''
MA = WAIT + '''    close = attribute_history(STOCK, max(FAST, SLOW) + 1, '1d', ['close'])['close']
    if len(close) < max(FAST, SLOW) + 1:
        return      # 上市不久，天数还不够
    # 短均线减长均线。取 6 位小数，免得把「相等」算成「穿过」
    gap = round(close.iloc[-FAST:].mean() - close.iloc[-SLOW:].mean(), 6)
    gap_before = round(close.iloc[-FAST-1:-1].mean() - close.iloc[-SLOW-1:-1].mean(), 6)
    up = gap_before <= 0 and gap > 0        # 向上穿过
    down = gap_before >= 0 and gap < 0      # 向下穿过

    if STOCK not in context.portfolio.positions:
        if up:
            order_value(STOCK, context.portfolio.available_cash)
        return
'''
MA_CAP = '''    bought = context.portfolio.positions[STOCK].init_time
    held_days = len(get_trade_days(bought, context.previous_date)) - 1
    if down or held_days >= MAX_DAYS:
        order_target(STOCK, 0)
'''
MA_NO_CAP = '''    if down:
        order_target(STOCK, 0)
'''
GRID = WAIT + '''    price = attribute_history(STOCK, 1, '1d', ['close', 'factor'], fq='post')
    price = price['close'].iloc[-1]
    if g.start is None:
        g.start = price     # 从这个价格开始数格子
        return
    # 比起点低几格，就拿几份
    down = math.floor(math.log(g.start / price) / math.log(1 + STEP / 100) + 1e-12)
    want = min(max(down, 0), PARTS)
    if want > g.parts:
        done = order_value(STOCK, g.money)      # 一天最多加一份
        if done and done.filled:
            g.parts += 1
    elif want < g.parts and STOCK in context.portfolio.positions:
        if want == 0:
            done = order_target(STOCK, 0)
        else:
            have = context.portfolio.positions[STOCK].total_amount
            done = order(STOCK, -have * (g.parts - want) / g.parts)
        if done and done.filled:
            g.parts = want
'''
HOLD = '''    if get_security_info(STOCK).start_date > context.current_dt.date():
        return      # 还没上市
    if not g.done:
        order_value(STOCK, context.portfolio.available_cash)
        g.done = True
'''
DONCHIAN = WAIT + '''    close = attribute_history(STOCK, max(BUY_DAYS, SELL_DAYS) + 1, '1d', ['close'], fq='post')['close']
    if len(close) < max(BUY_DAYS, SELL_DAYS) + 1:
        return
    p = close.iloc[-1]
    hi = close.iloc[-BUY_DAYS - 1:-1].max()
    lo = close.iloc[-SELL_DAYS - 1:-1].min()
    if STOCK not in context.portfolio.positions:
        if p - hi > 1e-9 * max(abs(p), abs(hi), 1.0):
            order_value(STOCK, context.portfolio.available_cash)
    elif lo - p > 1e-9 * max(abs(p), abs(lo), 1.0):
        order_target(STOCK, 0)
'''
PRICE_MA = WAIT + '''    close = attribute_history(STOCK, DAYS, '1d', ['close'], fq='post')['close']
    if len(close) < DAYS:
        return
    p, ma = close.iloc[-1], close.mean()
    if STOCK not in context.portfolio.positions:
        if p - ma > 1e-9 * max(abs(p), abs(ma), 1.0):
            order_value(STOCK, context.portfolio.available_cash)
    elif ma - p > 1e-9 * max(abs(p), abs(ma), 1.0):
        order_target(STOCK, 0)
'''
RSI = WAIT + '''    close = attribute_history(STOCK, DAYS + 1, '1d', ['close'], fq='post')['close']
    if len(close) < DAYS + 1 or LOW >= HIGH:
        return
    diff = close.diff().iloc[1:]
    up = diff[diff > 0].sum() / DAYS
    dn = (-diff[diff < 0]).sum() / DAYS
    rsi = 50.0 if up + dn <= 1e-12 else 100.0 * up / (up + dn)
    if STOCK not in context.portfolio.positions:
        if LOW - rsi > 1e-9 * max(abs(rsi), abs(LOW), 1.0):
            order_value(STOCK, context.portfolio.available_cash)
    elif rsi - HIGH > 1e-9 * max(abs(rsi), abs(HIGH), 1.0):
        order_target(STOCK, 0)
'''
BOLL = WAIT + '''    close = attribute_history(STOCK, DAYS, '1d', ['close'], fq='post')['close']
    if len(close) < DAYS or DAYS <= 1 or WIDTH <= 0:
        return
    p, ma, sd = close.iloc[-1], close.mean(), close.std(ddof=0)
    if sd <= 1e-12:
        return
    lo, hi = ma - WIDTH * sd, ma + WIDTH * sd
    if STOCK not in context.portfolio.positions:
        if lo - p > 1e-9 * max(abs(p), abs(lo), 1.0):
            order_value(STOCK, context.portfolio.available_cash)
    elif p - hi > 1e-9 * max(abs(p), abs(hi), 1.0):
        order_target(STOCK, 0)
'''
MOMENTUM = WAIT + '''    close = attribute_history(STOCK, DAYS + 1, '1d', ['close'], fq='post')['close']
    if len(close) < DAYS + 1 or close.iloc[0] <= 0:
        return
    ret = (close.iloc[-1] / close.iloc[0] - 1.0) * 100.0
    if STOCK not in context.portfolio.positions:
        if ret - UP > 1e-9 * max(abs(ret), abs(UP), 1.0):
            order_value(STOCK, context.portfolio.available_cash)
    elif (-DOWN) - ret > 1e-9 * max(abs(ret), abs(DOWN), 1.0):
        order_target(STOCK, 0)
'''
STREAK = WAIT + '''    close = attribute_history(STOCK, max(DOWN_DAYS, UP_DAYS) + 1, '1d', ['close'], fq='post')['close']
    if len(close) < max(DOWN_DAYS, UP_DAYS) + 1:
        return
    def _cmp(a, b):
        d = a - b
        return 0.0 if abs(d) <= 1e-9 * max(abs(a), abs(b), 1.0) else d
    if STOCK not in context.portfolio.positions:
        if all(_cmp(close.iloc[-k], close.iloc[-k - 1]) < 0 for k in range(1, DOWN_DAYS + 1)):
            order_value(STOCK, context.portfolio.available_cash)
    elif all(_cmp(close.iloc[-k], close.iloc[-k - 1]) > 0 for k in range(1, UP_DAYS + 1)):
        order_target(STOCK, 0)
'''
DCA = WAIT + '''    if g.seen % EVERY == 0 and g.bought < TIMES:
        done = order_value(STOCK, g.money)
        if done and done.filled:
            g.bought += 1
    g.seen += 1
'''


def _num(x) -> str:
    return str(int(x)) if float(x) == int(x) else str(x)


def to_code(template: str, params: dict) -> str:
    code, p = params["code"], params
    if p.get("direction", "long") != "long":
        raise ValueError("做空的规则，这一版还不能变成代码")
    if template == "ma_cross":
        cap = int(p.get("max_days", 0))
        ps = [("FAST", p.get("short", 5), "短均线的天数"), ("SLOW", p.get("long", 20), "长均线的天数")]
        if cap:
            ps.append(("MAX_DAYS", cap, "最多拿几个交易日"))
        init, body = "", MA + (MA_CAP if cap else MA_NO_CAP)
    elif template == "grid":
        ps = [("STEP", p.get("step", 3), "每格百分之几"), ("PARTS", p.get("units", 10), "最多几份")]
        init = ("    g.start = None      # 起点价格\n    g.parts = 0         # 手里有几份\n"
                "    g.money = context.portfolio.starting_cash / PARTS\n")
        body = GRID
    elif template == "buy_hold":
        ps, init, body = [], "    g.done = False\n", HOLD
    elif template == "donchian":
        ps = [("BUY_DAYS", p.get("buy_days", 20), "创几天新高时买入"), ("SELL_DAYS", p.get("sell_days", 10), "跌破几天新低时卖出")]
        init, body = "", DONCHIAN
    elif template == "price_ma":
        ps, init, body = [("DAYS", p.get("days", 20), "均线的天数")], "", PRICE_MA
    elif template == "rsi":
        ps = [("DAYS", p.get("days", 14), "强弱指标的天数"), ("LOW", p.get("low", 30), "低于多少买入"), ("HIGH", p.get("high", 70), "高于多少卖出")]
        init, body = "", RSI
    elif template == "boll":
        ps = [("DAYS", p.get("days", 20), "均线的天数"), ("WIDTH", p.get("width", 2), "上下轨几倍波动")]
        init, body = "", BOLL
    elif template == "momentum":
        ps = [("DAYS", p.get("days", 20), "看最近几天"), ("UP", p.get("up", 5), "涨超过百分之几买入"), ("DOWN", p.get("down", 5), "跌超过百分之几卖出")]
        init, body = "", MOMENTUM
    elif template == "streak":
        ps = [("DOWN_DAYS", p.get("down_days", 3), "连续跌几天买入"), ("UP_DAYS", p.get("up_days", 3), "连续涨几天卖出")]
        init, body = "", STREAK
    elif template == "dca":
        ps = [("EVERY", p.get("every", 20), "每隔几个交易日买一份"), ("TIMES", p.get("times", 12), "最多买几份")]
        init = ("    g.seen = 0          # 经过了几个交易日\n    g.bought = 0        # 已经买了几份\n"
                "    g.money = context.portfolio.starting_cash / TIMES\n")
        body = DCA
    else:
        raise ValueError(f"{template} 还不能变成代码")
    lines = "".join(f"{k + ' = ' + _num(v):<18}# {why}\n" for k, v, why in ps)
    text = HEAD.format(name=NAMES[template], code=code, init=init,
                       params=f"\n# 参数：体检时，会把下面这些数字改一点点再跑\n{lines}" if ps else "") + body
    return text.replace("\nSTOCK =", "\nimport math\n\nSTOCK =", 1) if template == "grid" else text
