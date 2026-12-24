"""把填空规则变成 Python 代码。变出来的代码和填空引擎逐笔一致，由 tests/test_script.py 保证。"""
from __future__ import annotations

NAMES = {"ma_cross": "均线交叉", "grid": "网格", "buy_hold": "一直拿着"}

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
    else:
        raise ValueError(f"{template} 还不能变成代码")
    lines = "".join(f"{k + ' = ' + _num(v):<18}# {why}\n" for k, v, why in ps)
    text = HEAD.format(name=NAMES[template], code=code, init=init,
                       params=f"\n# 参数：体检时，会把下面这些数字改一点点再跑\n{lines}" if ps else "") + body
    return text.replace("\nSTOCK =", "\nimport math\n\nSTOCK =", 1) if template == "grid" else text
