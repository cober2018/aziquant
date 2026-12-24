# 多只等权换仓：每月第一个交易日，把每只都调到一样多的钱

STOCKS = ['DEMOA', 'DEMOB', 'DEMOETF']     # 示例数据里的代码，换成你想看的


def initialize(context):
    set_benchmark('DEMOIDX')      # 和示例指数比。换成自己的股票时，这里改成 '000300.SH'（沪深 300）
    set_option('use_real_price', True)
    run_monthly(rebalance, monthday=1, time='09:30')


def value_of(context, stock):
    pos = context.portfolio.positions
    return pos[stock].value if stock in pos else 0


def rebalance(context):
    each = context.portfolio.total_value / len(STOCKS)
    # 钱多的排前面：先卖掉多出来的，后面买的时候才有钱
    for stock in sorted(STOCKS, key=lambda s: -value_of(context, s)):
        order_target_value(stock, each)
    log.info('换仓完成，每只约 %d 元' % each)
