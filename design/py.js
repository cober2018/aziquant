/* 「写 Python」：现成例子、填空变代码、上色、运行前检查。代码和行号检查都是示意，正式版在 Python 里做。 */
window.ZSPY = (function () {
  'use strict';
  const CODE = { '示例股票 A': 'DEMOA.SH', '示例股票 B': 'DEMOB.SZ', '示例股票 C': 'DEMOC.SH', '示例股票 D': 'DEMOD.SZ', '示例 ETF': 'DEMOE.SH', '示例可转债': 'DEMOK.SH' };

  // ---------- 填空变代码 ----------
  const CLOSE = (n) => "    close = attribute_history(STOCK, " + n + ", '1d', ['close'])['close']\n    if len(close) < " + n + ':\n        return\n';
  const HELD = '    pos = context.portfolio.positions\n    held = STOCK in pos and pos[STOCK].total_amount > 0\n';
  const DAYS = '    g.days = g.days + 1 if held else 0        # 拿了几个交易日\n';
  const SIDE = { up: '向上穿过', down: '向下穿过' };
  const GEN = {
    maCross: (p) => ({
      params: [['FAST', p.fast, '短均线的天数'], ['SLOW', p.slow, '长均线的天数'], ['MAX_DAYS', p.hold, '最多拿几个交易日']],
      init: '    g.days = 0\n',
      body: HELD + DAYS + CLOSE('SLOW + 1') +
        '    fast, fast_before = close.iloc[-FAST:].mean(), close.iloc[-FAST-1:-1].mean()\n    slow, slow_before = close.iloc[-SLOW:].mean(), close.iloc[-SLOW-1:-1].mean()\n' +
        '    up = fast_before <= slow_before and fast > slow      # 向上穿过\n    down = fast_before >= slow_before and fast < slow    # 向下穿过\n\n' +
        '    if not held and ' + p.buyDir + ':\n        order_value(STOCK, context.portfolio.available_cash)\n        log.info(\'短均线' + SIDE[p.buyDir] + '长均线，买入\')\n' +
        '    elif held and (' + p.sellDir + ' or g.days >= MAX_DAYS):\n        order_target(STOCK, 0)\n        log.info(\'短均线' + SIDE[p.sellDir] + '长均线，或者拿满了天数，卖出\')\n' }),
    grid: (p) => ({
      params: [['DOWN', p.down, '跌百分之几买一份'], ['UP', p.up, '涨百分之几卖一份'], ['PARTS', p.max, '最多几份']],
      init: '    g.last = None       # 上一次成交价\n    g.parts = []        # 手里每一份的股数，先买的在前\n    g.money = context.portfolio.starting_cash / PARTS\n',
      body: CLOSE('1') + '    price = close.iloc[-1]\n    if g.last is None:\n        g.last = price\n    elif len(g.parts) < PARTS and price <= g.last * (1 - DOWN / 100):\n        o = order_value(STOCK, g.money)\n        if o and o.filled:\n            g.parts.append(o.filled)\n            g.last = o.price\n' +
        '    elif g.parts and price >= g.last * (1 + UP / 100):\n        o = order(STOCK, -g.parts[0])\n        if o and o.filled:\n            g.parts.pop(0)\n            g.last = o.price\n' }),
    dca: (p) => ({
      params: [['EVERY', p.every, '每隔几个交易日买一次'], ['MONEY', p.money, '每次花多少元']],
      init: '    g.n = 0\n', body: '    if g.n % EVERY == 0:\n        order_value(STOCK, MONEY)\n    g.n += 1\n' }),
    breakout: (p) => ({
      params: [['HIGH', p.high, '比前几天都高就买'], ['LOW', p.low, '比前几天都低就卖']],
      body: HELD + CLOSE('max(HIGH, LOW) + 1') + '    now, before = close.iloc[-1], close.iloc[:-1]\n    if not held and now > before.iloc[-HIGH:].max():\n        order_value(STOCK, context.portfolio.available_cash)\n    elif held and now < before.iloc[-LOW:].min():\n        order_target(STOCK, 0)\n' }),
    aboveMa: (p) => ({
      params: [['DAYS', p.w, '均线的天数']],
      body: HELD + CLOSE('DAYS') + '    line = close.mean()\n    if not held and close.iloc[-1] > line:\n        order_value(STOCK, context.portfolio.available_cash)\n    elif held and close.iloc[-1] < line:\n        order_target(STOCK, 0)\n' }),
    meanRevert: (p) => ({
      params: [['DAYS', p.w, '均线的天数'], ['BELOW', p.pct, '低百分之几才买']],
      body: HELD + CLOSE('DAYS') + '    line = close.mean()\n    if not held and close.iloc[-1] < line * (1 - BELOW / 100):\n        order_value(STOCK, context.portfolio.available_cash)\n    elif held and close.iloc[-1] >= line:\n        order_target(STOCK, 0)\n' }),
    dip: (p) => ({
      params: [['FALLS', p.n, '连跌几天'], ['HOLD_DAYS', p.hold, '拿几个交易日']], init: '    g.days = 0\n',
      body: HELD + DAYS + CLOSE('FALLS + 1') + '    if not held and (close.diff().iloc[1:] < 0).all():\n        order_value(STOCK, context.portfolio.available_cash)\n    elif held and g.days >= HOLD_DAYS:\n        order_target(STOCK, 0)\n' }),
    volume: (p) => ({
      params: [['DAYS', p.w, '和前几天的平均成交量比'], ['TIMES', p.x, '大几倍算放量'], ['HOLD_DAYS', p.hold, '拿几个交易日']], init: '    g.days = 0\n',
      body: HELD + DAYS + "    bars = attribute_history(STOCK, DAYS + 1, '1d', ['close', 'volume'])\n    if len(bars) < DAYS + 1:\n        return\n    close, volume = bars['close'], bars['volume']\n    big = volume.iloc[-1] >= volume.iloc[:-1].mean() * TIMES\n" +
        '    if not held and big and close.iloc[-1] > close.iloc[-2]:\n        order_value(STOCK, context.portfolio.available_cash)\n    elif held and g.days >= HOLD_DAYS:\n        order_target(STOCK, 0)\n' }),
    stopTp: (p) => ({
      params: [['GAIN', p.tp, '赚百分之几就卖'], ['LOSS', p.sl, '亏百分之几也卖'], ['WAIT', p.wait, '卖出后等几个交易日']], init: '    g.idle = WAIT       # 第一天就可以买\n',
      body: HELD + '    if not held:\n        g.idle += 1\n        if g.idle >= WAIT:\n            order_value(STOCK, context.portfolio.available_cash)\n        return\n    g.idle = 0\n' + CLOSE('1') +
        '    change = (close.iloc[-1] / pos[STOCK].avg_cost - 1) * 100\n    if change >= GAIN or change <= -LOSS:\n        order_target(STOCK, 0)\n' }),
    buyHold: () => ({ params: [], init: '    g.done = False\n', body: '    if not g.done:\n        order_value(STOCK, context.portfolio.available_cash)\n        g.done = True\n' }),
  };
  function fromRule(name, series, tpl, p) {
    const o = GEN[tpl](p);
    return '# ' + name + '：由填空规则变成的代码，可以直接改\n\n' + "STOCK = '" + CODE[series] + "'     # " + series + '\n' +
      (o.params.length ? '\n# 参数：体检时，会把下面这些数字改一点点再跑\n' + o.params.map((x) => (x[0] + ' = ' + x[1]).padEnd(18) + '# ' + x[2]).join('\n') + '\n' : '') +
      '\n\ndef initialize(context):\n' + (o.init || '') + "    set_option('use_real_price', True)\n    run_daily(trade, time='09:30')\n" +
      '\n\ndef trade(context):\n    # 每天开盘时运行。这时只看得到昨天为止的价格\n' + o.body;
  }

  // ---------- 例子 ----------
  const EQ = `# 多只等权换仓：每月第一个交易日，把每只都调到一样多的钱

STOCKS = ['DEMOA.SH', 'DEMOB.SZ', 'DEMOC.SH', 'DEMOD.SZ']


def initialize(context):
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
`;
  const PICK = `# 每月追涨 20 只：每月第一个交易日，换成最近 20 天涨得最多的 20 只
# 这个例子用来看追涨会怎样，不是推荐

from datetime import timedelta

# 参数：体检时，会把下面这些数字改一点点再跑
COUNT = 20        # 拿几只
DAYS = 20         # 看最近几个交易日的涨幅
NEW_DAYS = 90     # 上市不满几天的不要


def initialize(context):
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
`;
  // 出错示意：?state=pyerr
  const BAD = `# 从别处拿来的脚本：每周从一批股票里选几只

COUNT = 10


def initialize(context):
    set_benchmark('000300.XSHG')
    set_option('use_real_price', True)
    run_weekly(rebalance, weekday=1, time='14:50')


def rebalance(context):
    codes = get_index_stocks('000300.XSHG')
    close = history(21, '1d', 'close', codes)
    score = close.iloc[-1] / base - 1
    chosen = list(score.sort_values().index[:COUNT])
    for stock in chosen:
        order_target_value(stock, context.portfolio.total_value / COUNT)
`;
  const EXAMPLES = {
    ma: { name: '单只均线', blurb: '一只股票，看两条均线买卖', capital: 10000, codes: 1 },
    equal: { name: '多只等权换仓', blurb: '几只股票，每月调到一样多的钱', capital: 200000, codes: 4, src: EQ },
    pick: { name: '每月追涨 20 只', blurb: '看追涨会怎样，不是推荐', capital: 1000000, codes: 5000, src: PICK },
    fall: { name: '每月买跌得最多的 20 只', blurb: '和追涨对照，不是推荐', capital: 1000000, codes: 5000, src: PICK.replace(/^.*\n.*\n/, '# 每月买跌得最多的 20 只：和「每月追涨 20 只」写法一样，只把排序反过来\n# 这个例子用来对照，不是推荐\n').replace('ascending=False', 'ascending=True') },
  };

  // ---------- 函数表 ----------
  const OK = [
    ['什么时候运行', [['initialize(context)', '开始时运行一次，在这里做设置'], ["run_daily(函数, time='09:30')", '每个交易日运行'], ['run_weekly(函数, weekday=1)', '每周第几个交易日运行'], ['run_monthly(函数, monthday=1)', '每月第几个交易日运行'], ['handle_data(context, data)', '每个交易日开盘时运行']]],
    ['下单', [['order(股票, 股数)', '买这么多股；负数是卖'], ['order_target(股票, 股数)', '调到这么多股；0 是全卖掉'], ['order_value(股票, 金额)', '买这么多钱的'], ['order_target_value(股票, 金额)', '调到这么多钱']]],
    ['取数据', [['attribute_history(股票, 天数)', '一只股票最近几天的价格'], ['history(天数, 单位, 字段, 股票列表)', '多只股票的同一个字段'], ['get_price(股票, …)', '一段时间的价格'], ['get_current_data()', '今天的开盘价、涨跌停价、是否停牌'], ["get_all_securities(['stock'])", '当时全部股票的名单'], ['get_valuation(股票, …)', '市值、市盈率、市净率']]],
    ['账户和记录', [['context.portfolio', '现金、总资产、手里有什么'], ['g', '自己存东西的地方'], ['log.info(文字)', '写一行日志'], ['record(名字=数字)', '在结果页多画一条线']]],
  ];
  const NO = {
    get_index_stocks: '指数成分股', get_index_weights: '指数成分股权重', get_concept_stocks: '概念股名单', get_concepts: '概念列表', get_factor_values: '因子数据',
    get_history_fundamentals: '财务报表', get_ticks: '逐笔数据', get_current_tick: '逐笔数据', get_call_auction: '集合竞价数据', run_query: '财务和宏观数据库',
  };
  const NOT_YET = { get_money_flow: '资金流', get_mtss: '两融', get_billboard_list: '龙虎榜', get_industry_stocks: '行业', get_industry: '行业', LimitOrderStyle: '限价单', cancel_order: '撤单', margincash_open: '融资买入', marginsec_open: '融券卖出', portfolio_optimizer: '组合优化' };

  // ---------- 运行前检查 ----------
  const bare = (l) => l.replace(/#.*$/, '');
  function check(src) {
    const out = [], lines = src.split('\n');
    lines.forEach((l, i) => {
      const t = bare(l), n = i + 1;
      Object.keys(NO).forEach((f) => { if (new RegExp('\\b' + f + '\\s*\\(').test(t)) out.push({ n, msg: '用了 ' + f + '（' + NO[f] + '）。软件里没有这项数据，不能运行。' }); });
      Object.keys(NOT_YET).forEach((f) => { if (new RegExp('\\b' + f + '\\s*\\(').test(t)) out.push({ n, msg: '用了 ' + f + '（' + NOT_YET[f] + '）。这一版还不支持。' }); });
      const m = /\brun_(?:daily|weekly|monthly)\b.*['"](\d{1,2}):(\d{2})['"]/.exec(t);
      if (m) { const at = +m[1] * 60 + +m[2]; if (at > 570 && at < 900) out.push({ n, time: m[1] + ':' + m[2], msg: '要在 ' + m[1] + ':' + m[2] + ' 运行，需要 1 分钟线，现在只有日线。' }); }
      if (/^\s*(def|if|elif|else|for|while|class|with|try|except)\b[^:]*$/.test(t) && !/[([{,\\]\s*$/.test(t)) out.push({ n, msg: '这一行末尾少了一个冒号「:」。' });
      if (/\.ix\[|pd\.Panel/.test(t)) out.push({ n, msg: '用了旧版 pandas 的写法。.ix 请改成 .loc 或 .iloc；Panel 已经取消。' });
    });
    if (!/^def\s+(initialize|handle_data)\b/m.test(src)) out.push({ n: 1, msg: '没找到 initialize 或 handle_data，软件不知道从哪里开始运行。' });
    return out;
  }
  function paramsOf(src) { return src.split('\n').map((l) => /^([A-Z][A-Z0-9_]*)\s*=\s*(-?\d+(?:\.\d+)?)\s*(?:#\s*(.*))?$/.exec(l)).filter(Boolean).map((m) => ({ k: m[1], v: m[2], note: m[3] || '' })); }

  // ---------- 上色 ----------
  const esc = (s) => s.replace(/[&<>]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;' }[c]));
  const TOK = /(#[^\n]*)|('(?:[^'\\\n]|\\.)*'|"(?:[^"\\\n]|\\.)*")|\b(def|return|if|elif|else|for|while|in|not|and|or|is|None|True|False|import|from|as|lambda|class|try|except|with|pass|break|continue|global)\b|\b(initialize|handle_data|before_trading_start|after_trading_end|run_daily|run_weekly|run_monthly|order|order_target|order_value|order_target_value|attribute_history|history|get_\w+|set_\w+|record|log|context|g)\b/g;
  function paint(line) {
    let out = '', at = 0;
    line.replace(TOK, (m, c, s, k, f, pos) => { out += esc(line.slice(at, pos)) + '<span class="' + (c ? 'c' : s ? 's' : k ? 'k' : 'f') + '">' + esc(m) + '</span>'; at = pos + m.length; return m; });
    return out + esc(line.slice(at));
  }
  return { CODE, EXAMPLES, BAD, OK, NO, NOT_YET, fromRule, check, paramsOf, paint };
})();
