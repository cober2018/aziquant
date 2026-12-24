# 每月追涨 20 只：每月第一个交易日，换成最近 20 天涨得最多的 20 只
# 这个例子用来看追涨会怎样，不是推荐

from datetime import timedelta

# 参数：体检时，会把下面这些数字改一点点再跑
COUNT = 20        # 拿几只
DAYS = 20         # 看最近几个交易日的涨幅
NEW_DAYS = 90     # 上市不满几天的不要


def initialize(context):
    set_benchmark('000300.SH')      # 和沪深 300 比。要先导入指数日线
    set_option('use_real_price', True)
    run_monthly(rebalance, monthday=1, time='09:30')


def pick(context):
    yesterday = context.previous_date
    info = get_all_securities(['stock'], date=yesterday)
    info = info[info['start_date'] <= yesterday - timedelta(days=NEW_DAYS)]
    now = get_current_data()
    codes = [s for s in info.index if not now[s].paused and not now[s].is_st]
    codes = [s for s in codes if not now[s].is_delisting]      # 正在退市的不要
    close = history(DAYS + 1, '1d', 'close', codes)
    if len(close) < DAYS + 1:
        return None      # 数据还不够长，这个月先不动
    change = close.iloc[-1] / close.iloc[0] - 1
    return list(change.dropna().sort_values(ascending=False).index[:COUNT])


def rebalance(context):
    chosen = pick(context)
    if chosen is None:
        return
    for stock in list(context.portfolio.positions):
        if stock not in chosen:
            order_target(stock, 0)
    each = context.portfolio.total_value / COUNT
    for stock in chosen:
        order_target_value(stock, each)
    log.info('换仓完成，手里有 %d 只' % len(context.portfolio.positions))
