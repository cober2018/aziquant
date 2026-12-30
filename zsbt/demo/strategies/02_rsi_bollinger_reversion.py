"""RSI 极值超卖 + 布林带下轨共振均值回归策略（AziQuant Strategy Contract v2.0）

内置开箱示范策略 #2：
- 运行标的：600519.SH（内置 ODS->HFQ 合成主板样本，主板 ±10% 涨跌停 + 100 股整数手规则）
- 对比基准：000300.SH（内置合成基准指数）
- 复权口径：fq='post'（消除现金分红与送转股除权跳空伪信号）
- 归因契约：全部 5 处入场/止盈/硬风控指令均携带显式 tag 与 reason
"""

SYMBOL = '600519.SH'
RSI_WIN = 14
RSI_LOW = 34
RSI_HIGH = 67
BOLL_WIN = 20
BOLL_STD = 1.8
STOP_LOSS_PCT = 0.065


def initialize(context):
    set_benchmark('000300.SH')
    g.symbol = SYMBOL
    g.entry_hfq = 0.0


def on_bar(context, data):
    need = max(RSI_WIN, BOLL_WIN) + 2
    df = attribute_history(g.symbol, need, '1d', ['close'], fq='post')
    if len(df) < need:
        return

    close = df['close']
    px = float(close.iloc[-1])

    diff = close.diff().iloc[-RSI_WIN:]
    up = float(diff[diff > 0].sum()) / RSI_WIN
    dn = float((-diff[diff < 0]).sum()) / RSI_WIN
    rsi = 50.0 if (up + dn) <= 1e-12 else 100.0 * up / (up + dn)

    mid = float(close.iloc[-BOLL_WIN:].mean())
    sd = float(close.iloc[-BOLL_WIN:].std(ddof=0))
    boll_up = mid + BOLL_STD * sd
    boll_dn = mid - BOLL_STD * sd
    record(BOLL_MID=mid, BOLL_UP=boll_up, BOLL_DN=boll_dn)

    pos = context.portfolio.positions.get(g.symbol)
    has_pos = bool(pos and pos.total_amount > 0)

    if not has_pos:
        if rsi < RSI_LOW and px <= boll_dn:
            g.entry_hfq = px
            order_target_value(
                g.symbol,
                context.portfolio.available_cash * 0.95,
                tag='RSI超卖破下轨',
                reason=f'RSI({rsi:.1f}<{RSI_LOW})且触及布林下轨({boll_dn:.2f})',
            )
        elif rsi < RSI_LOW - 6:
            g.entry_hfq = px
            order_target_value(
                g.symbol,
                context.portfolio.available_cash * 0.70,
                tag='极端超卖反转',
                reason=f'RSI深度超卖({rsi:.1f})触发左侧均值回归',
            )
    else:
        if g.entry_hfq > 0 and px < g.entry_hfq * (1.0 - STOP_LOSS_PCT):
            order_target(
                g.symbol,
                0,
                tag='硬风控止损',
                reason=f'单笔回撤超{STOP_LOSS_PCT * 100:.1f}%触发硬止损保护',
            )
        elif rsi > RSI_HIGH:
            order_target(
                g.symbol,
                0,
                tag='RSI超买止盈',
                reason=f'RSI({rsi:.1f}>{RSI_HIGH})动能过热兑现平仓',
            )
        elif px >= boll_up:
            order_target(
                g.symbol,
                0,
                tag='回归布林上轨',
                reason=f'HFQ收盘({px:.2f})上穿布林上轨({boll_up:.2f})止盈',
            )
