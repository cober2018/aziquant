"""自定义 Python 策略脚本标准架构契约（API Spec）与高质量内置示范策略。"""
from __future__ import annotations

API_SPEC: dict = {
    "version": "AziQuant Strategy Contract v2.0",
    "required_hooks": [
        {
            "signature": "def initialize(context: StrategyContext) -> None",
            "required": True,
            "phase": "回测启动时执行 1 次",
            "duty": "注册回测基准（set_benchmark）、初始化全局状态（g.*）、配置股票池或定时重平衡钩子。",
            "params": "context.portfolio（账户净值/持仓/可用现金）、context.run_params（start_date / end_date）。",
            "returns": "None",
        },
        {
            "signature": "def on_bar(context: StrategyContext, data: BarDict) -> None",
            "required": True,
            "phase": "每根 K 线撮合时点触发（亦可由 run_daily / run_weekly / run_monthly 替代）",
            "duty": "读取截至当前时点的无未来函数历史序列（fq='post' 后复权），计算信号并发出携带 tag / reason 的买卖指令。",
            "params": "context: StrategyContext；data[symbol]: 上一完结 Bar 快照（close / open / high / low / volume / paused）。",
            "returns": "None",
        },
    ],
    "optional_hooks": [
        {
            "signature": "def before_trading_start(context) -> None",
            "phase": "09:00 盘前",
            "duty": "盘前候选池筛选与状态重置（仅可见昨日及更早收盘数据）。",
        },
        {
            "signature": "def after_trading_end(context) -> None",
            "phase": "15:30 盘后",
            "duty": "盘后风险统计与 record(**metrics) 指标线记录（盘后不可下单）。",
        },
        {
            "signature": "def on_strategy_end(context) -> None",
            "phase": "回测结束时",
            "duty": "输出汇总诊断日志。",
        },
    ],
    "order_api": [
        {
            "signature": "order_target_value(security, value, *, tag='', reason='') -> Order | None",
            "duty": "将目标标的持仓市值调整至 value（元）；平仓传 value=0。",
        },
        {
            "signature": "order_target(security, amount, *, tag='', reason='') -> Order | None",
            "duty": "将目标标的持仓股数调整至 amount（股）；清仓传 amount=0。",
        },
        {
            "signature": "order_value(security, value, *, tag='', reason='') -> Order | None",
            "duty": "按指定金额买入（正数）或卖出（负数），自动按主板/科创板/北交所申报步长取整。",
        },
        {
            "signature": "order(security, amount, *, tag='', reason='') -> Order | None",
            "duty": "按指定股数增量买入（+amount）或卖出（-amount）。",
        },
    ],
    "attribution_contract": {
        "fields": [
            {"name": "tag", "type": "str", "desc": "归因分类短标签（如 '唐奇安突破'、'ATR动态止损'、'最大持仓期满'），用于买卖归因面板聚合胜率与盈亏比。"},
            {"name": "reason", "type": "str", "desc": "逐笔触发详情（如 'HFQ收盘突破20日高点且ATR波动正常'），展示于 K 线 B/S 悬浮卡片与交割单。"},
        ],
        "example": "order_target_value(g.symbol, cash * 0.95, tag='唐奇安20日突破', reason='HFQ收盘价突破20日通道上轨')",
    },
    "data_api": [
        {
            "signature": "attribute_history(security, count, unit='1d', fields=['open','high','low','close','volume'], skip_paused=True, fq='post')",
            "duty": "读取单标的历史 DataFrame（默认推荐 fq='post' 后复权口径消除除权断层）。",
        },
        {
            "signature": "history(count, unit='1d', field='close', security_list=[...], df=True, fq='post')",
            "duty": "批量读取多标的横截面历史矩阵（行=日期，列=标的代码）。",
        },
        {
            "signature": "get_current_data()[security]",
            "duty": "获取当日开盘已知状态：day_open / high_limit / low_limit / paused / is_st / is_delisting。",
        },
        {
            "signature": "record(KEY=value, ...)",
            "duty": "输出与 K 线同轴叠加的策略指标序列（如通道上下轨、均线、止损线）。",
        },
    ],
}

SCRIPT_SKELETON = '''"""自定义量化策略模板（遵循 AziQuant Strategy Contract v2.0）"""

SYMBOL = 'DEMOA'
FAST_WIN = 5
SLOW_WIN = 20


def initialize(context):
    set_benchmark('DEMOIDX')
    g.symbol = SYMBOL


def on_bar(context, data):
    df = attribute_history(g.symbol, SLOW_WIN + 2, '1d', ['open', 'high', 'low', 'close'], fq='post')
    if len(df) < SLOW_WIN + 1:
        return
    close = df['close']
    ma_fast = close.iloc[-FAST_WIN:].mean()
    ma_slow = close.iloc[-SLOW_WIN:].mean()
    record(MA_FAST=ma_fast, MA_SLOW=ma_slow)

    pos = context.portfolio.positions.get(g.symbol)
    has_pos = bool(pos and pos.total_amount > 0)

    if not has_pos and ma_fast > ma_slow:
        order_target_value(
            g.symbol,
            context.portfolio.available_cash * 0.95,
            tag='均线金叉突破',
            reason=f'MA{FAST_WIN}({ma_fast:.2f})上穿MA{SLOW_WIN}({ma_slow:.2f})',
        )
    elif has_pos and ma_fast < ma_slow:
        order_target(
            g.symbol,
            0,
            tag='均线死叉平仓',
            reason=f'MA{FAST_WIN}({ma_fast:.2f})下穿MA{SLOW_WIN}({ma_slow:.2f})',
        )
'''

PRESET_SCRIPTS: list[dict] = [
    {
        "id": "trend_atr_breakout",
        "name": "trend_atr_breakout.py",
        "title": "趋势突破 + ATR 动态止损",
        "category": "CTA / 趋势跟踪",
        "cash": 500_000,
        "sample": True,
        "src": '''"""唐奇安通道趋势突破 + ATR 动态追踪止损策略
必写契约模块：initialize(context) + on_bar(context, data)
买卖归因标签：唐奇安通道突破 / 均线多头加仓 / ATR动态止损 / 跌破通道下轨止盈 / 最大持仓期满
"""

SYMBOL = 'DEMOA'
ENTRY_WIN = 20
EXIT_WIN = 10
ATR_WIN = 14
ATR_MULT = 2.2
MAX_HOLD_BARS = 35


def initialize(context):
    set_benchmark('DEMOIDX')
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
''',
    },
    {
        "id": "rsi_bollinger_reversion",
        "name": "rsi_bollinger_reversion.py",
        "title": "RSI + 布林带均值回归",
        "category": "统计套利 / 均值回归",
        "cash": 500_000,
        "sample": True,
        "src": '''"""RSI 极值超卖 + 布林带下轨共振均值回归策略
必写契约模块：initialize(context) + on_bar(context, data)
买卖归因标签：RSI超卖破下轨 / 极端超卖反转 / RSI超买止盈 / 回归布林上轨 / 硬风控止损
"""

SYMBOL = 'DEMOA'
RSI_WIN = 14
RSI_LOW = 34
RSI_HIGH = 67
BOLL_WIN = 20
BOLL_STD = 1.8
STOP_LOSS_PCT = 0.065


def initialize(context):
    set_benchmark('DEMOIDX')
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
''',
    },
    {
        "id": "dual_ma_momentum",
        "name": "dual_ma_momentum.py",
        "title": "双均线趋势 + 动量回撤风控",
        "category": "多因子择时 / 动量",
        "cash": 500_000,
        "sample": True,
        "src": '''"""双均线金叉趋势 + 动量过滤与高点回撤止盈策略
必写契约模块：initialize(context) + on_bar(context, data)
买卖归因标签：均线金叉+正动量 / 均线死叉平仓 / 移动高点回撤止盈
"""

SYMBOL = 'DEMOB'
FAST = 5
SLOW = 20
MOM_WIN = 12
TRAIL_DD = 0.08


def initialize(context):
    set_benchmark('DEMOIDX')
    g.symbol = SYMBOL
    g.high_water = 0.0


def on_bar(context, data):
    need = max(SLOW, MOM_WIN) + 2
    df = attribute_history(g.symbol, need, '1d', ['close'], fq='post')
    if len(df) < need:
        return

    c = df['close']
    px = float(c.iloc[-1])
    ma_f = float(c.iloc[-FAST:].mean())
    ma_s = float(c.iloc[-SLOW:].mean())
    prev_f = float(c.iloc[-FAST - 1:-1].mean())
    prev_s = float(c.iloc[-SLOW - 1:-1].mean())
    mom = px / float(c.iloc[-MOM_WIN - 1]) - 1.0
    record(MA_FAST=ma_f, MA_SLOW=ma_s)

    pos = context.portfolio.positions.get(g.symbol)
    has_pos = bool(pos and pos.total_amount > 0)

    if not has_pos:
        if prev_f <= prev_s and ma_f > ma_s and mom > 0:
            g.high_water = px
            order_target_value(
                g.symbol,
                context.portfolio.available_cash * 0.95,
                tag='均线金叉+正动量',
                reason=f'MA{FAST}上穿MA{SLOW}且{MOM_WIN}日动量+{mom * 100:.1f}%',
            )
    else:
        g.high_water = max(g.high_water, px)
        if g.high_water > 0 and px < g.high_water * (1.0 - TRAIL_DD):
            order_target(
                g.symbol,
                0,
                tag='移动高点回撤止盈',
                reason=f'自持仓峰值({g.high_water:.2f})回落超{TRAIL_DD * 100:.1f}%锁定利润',
            )
        elif prev_f >= prev_s and ma_f < ma_s:
            order_target(
                g.symbol,
                0,
                tag='均线死叉平仓',
                reason=f'MA{FAST}({ma_f:.2f})下穿MA{SLOW}({ma_s:.2f})趋势转弱',
            )
''',
    },
]
