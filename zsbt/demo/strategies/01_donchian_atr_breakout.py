"""唐奇安通道趋势突破 + ATR 动态追踪止损策略（AziQuant Strategy Contract v2.0）

内置开箱示范策略 #1：
- 运行标的：300750.SZ（内置 ODS->HFQ 合成成长股样本，创业板 ±20% 涨跌停规则）
- 对比基准：000300.SH（内置合成基准指数）
- 复权口径：fq='post'（DuckDB ODS -> HFQ 后复权连续价格序列）
- 归因契约：全部 5 处下单指令均显式携带 tag 与 reason，100% 参与 FIFO 回合盈亏归因对账
"""

SYMBOL = '300750.SZ'
ENTRY_WIN = 20
EXIT_WIN = 10
ATR_WIN = 14
ATR_MULT = 2.2
MAX_HOLD_BARS = 35


def initialize(context):
    set_benchmark('000300.SH')
    g.symbol = SYMBOL
    g.peak_hfq = 0.0
    g.hold_bars = 0


def on_bar(context, data):
    need = max(ENTRY_WIN, EXIT_WIN, ATR_WIN) + 2
    df = attribute_history(g.symbol, need, '1d', ['high', 'low', 'close'], fq='post')
    if len(df) < need:
        return

    close = df['close']
    high = df['high']
    low = df['low']
    px = float(close.iloc[-1])

    upper = float(high.iloc[-ENTRY_WIN - 1:-1].max())
    lower = float(low.iloc[-EXIT_WIN - 1:-1].min())
    tr = (high - low).combine((high - close.shift(1)).abs(), max).combine((low - close.shift(1)).abs(), max)
    atr = float(tr.iloc[-ATR_WIN:].mean())
    ma20 = float(close.iloc[-20:].mean())
    record(UPPER_20=upper, LOWER_10=lower, MA_20=ma20)

    pos = context.portfolio.positions.get(g.symbol)
    has_pos = bool(pos and pos.total_amount > 0)

    if not has_pos:
        if px > upper:
            g.peak_hfq = px
            g.hold_bars = 0
            order_target_value(
                g.symbol,
                context.portfolio.available_cash * 0.95,
                tag='唐奇安通道突破',
                reason=f'HFQ收盘({px:.2f})突破{ENTRY_WIN}日高点({upper:.2f})',
            )
        elif px > ma20 and float(close.iloc[-2]) <= ma20 and px > float(close.iloc[-5]):
            g.peak_hfq = px
            g.hold_bars = 0
            order_target_value(
                g.symbol,
                context.portfolio.available_cash * 0.85,
                tag='均线趋势回踩上穿',
                reason=f'HFQ收盘({px:.2f})重新站上MA20({ma20:.2f})且5日动量为正',
            )
    else:
        g.hold_bars += 1
        g.peak_hfq = max(g.peak_hfq, px)
        atr_stop = g.peak_hfq - ATR_MULT * atr

        if px < atr_stop:
            order_target(
                g.symbol,
                0,
                tag='ATR动态止损',
                reason=f'HFQ收盘({px:.2f})跌破峰值ATR止损线({atr_stop:.2f})',
            )
        elif px < lower:
            order_target(
                g.symbol,
                0,
                tag='跌破通道下轨止盈',
                reason=f'HFQ收盘({px:.2f})跌破{EXIT_WIN}日低点({lower:.2f})趋势兑现',
            )
        elif g.hold_bars >= MAX_HOLD_BARS:
            order_target(
                g.symbol,
                0,
                tag='最大持仓期满',
                reason=f'连续持仓达{g.hold_bars}个交易日触发时间退出',
            )
