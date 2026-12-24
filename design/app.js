/* 知数回测 设计稿：页面渲染与交互。数据和结果全部是示例。 */
(function () {
  'use strict';
  const ZS = window.ZS;
  const DATA = ZS.buildData();
  const $ = (sel, root) => (root || document).querySelector(sel);
  const $$ = (sel, root) => Array.from((root || document).querySelectorAll(sel));
  const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const ic = (id, cls) => '<svg class="icon ' + (cls || '') + '" aria-hidden="true"><use href="#i-' + id + '"/></svg>';
  const nf = ZS.nf0;
  const nf2 = new Intl.NumberFormat('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const nf3 = new Intl.NumberFormat('zh-CN', { minimumFractionDigits: 3, maximumFractionDigits: 3 });
  const pct = ZS.pct, money = ZS.money;
  const ym = (d) => (d.length > 10 ? d.slice(5) : d.slice(0, 7));
  const SAMPLE = '<span class="tag sample" title="页面上的名称和数字都是编出来的">示例数据</span>';
  const feeWord = (s) => (s.kind === '股票' ? '佣金和印花税' : '佣金');
  // 分钟线上，规则里的「天」就是「分钟」
  const unitWord = (t, s) => (s.minute ? t.replace(/(\d+) 日线/g, '$1 分钟均线').replace(/(\d+) [日天]/g, '$1 分钟') : t);
  const yuan = (v) => (v >= 10000 ? Math.ceil(v / 10000) + ' 万元' : nf.format(v) + ' 元');
  const isFut = (s) => s.kind === '股指期货';
  const MOD = /Mac/.test(navigator.platform) ? '⌘' : 'Ctrl';
  const GO_HINT = '大约 1 秒。跑完会自动打开「看结果」。也可以按 <kbd>' + MOD + '</kbd> + <kbd>回车</kbd>。';
  const GLOSS = {
    'ETF': 'ETF：像股票一样在交易所买卖的基金。',
    '可转债': '可转债：一种债券，以后可以换成公司的股票。',
    '股指期货': '主力连续合约：每段时间交易最多的那个合约，按时间接成一条连续的价格。',
  };
  const pxFmt = (s, v) => (s.tick < 0.01 ? nf3 : nf2).format(v);
  const qtyWord = (s) => (isFut(s) ? '手' : s.kind === '可转债' ? '张' : '股');

  // ---------- 状态 ----------
  const params = new URLSearchParams(location.search);
  const firstRun = params.get('state') === 'empty';
  const minuteDemo = params.get('state') === 'minute'; // 1 分钟回测的结果页示意
  const S = {
    key: firstRun ? null : { tail: '3F2A' },
    tables: firstRun ? [] : defaultTables(),
    kinds: defaultKinds(),
    preview: null,
    rule: defaultRule(),
    result: null,
    win: null,
    chart: 'k',
    demo: false,
    sel: null,
    records: [],
    picked: [],
    updating: {},
    mode: 'fill', // 搭规则页：fill 填空，py 写 Python
    py: null,
  };

  function defaultTables() {
    return [
      { id: 't-stock', name: '示例股票', src: '数据包', kind: 'A股日线', series: ['示例股票 A', '示例股票 B', '示例股票 C'] },
      { id: 't-etf', name: '示例 ETF', src: '数据包', kind: 'ETF 日线', series: ['示例 ETF'] },
      { id: 't-cb', name: '示例可转债', src: '数据包', kind: '可转债', series: ['示例可转债'] },
      { id: 't-fut', name: '示例股指期货', src: '数据包', kind: '股指期货日线', series: ['示例股指期货（主力连续）'] },
      { id: 't-own', name: '我的表格.csv', src: '自己的表格', kind: '自己的表格', series: ['示例股票 D'], warn: '有 3 行没有收盘价，已跳过这 3 天' },
    ];
  }
  function defaultKinds() {
    return [
      { id: 'k1', name: 'A股日线', on: true, to: '2025-12-31', size: '1.8 GB' },
      { id: 'k2', name: 'ETF 日线', on: true, to: '2025-12-31', size: '214 MB', gloss: '像股票一样买卖的基金' },
      { id: 'k3', name: '可转债', on: true, to: '2025-12-30', size: '96 MB', stale: '2025-12-31', gloss: '能换成股票的债券' },
      { id: 'k4', name: '股指期货日线', on: true, to: '2025-12-31', size: '12 MB', gloss: '按指数点位买卖的合约，可以做多也可以做空' },
      { id: 'k5', name: 'A股 1 分钟', on: true, to: '2025-12-31', size: '2.4 GB', minute: true, note: '已导入 2025 年、3 只股票' },
      { id: 'k6', name: '股指期货 1 分钟', on: false },
      { id: 'k7', name: 'ETF 期权', on: false, view: true },
      { id: 'k8', name: '资金流和两融', on: true, view: true, to: '2025-12-31', size: '340 MB', gloss: '每天大笔买卖的金额，以及借钱买股票、借股票卖出的余额' },
      { id: 'k9', name: '涨跌停和行业', on: true, to: '2025-12-31', size: '58 MB' },
      { id: 'k10', name: '宏观与利率', on: false, view: true },
    ];
  }
  function defaultRule() {
    const params = {};
    Object.keys(ZS.TEMPLATES).forEach((k) => (params[k] = Object.assign({}, ZS.TEMPLATES[k].defaults)));
    const s = DATA.byName['示例股票 A'];
    return { template: 'maCross', params, series: s.name, side: 'long', from: s.dates[0], to: s.dates[s.dates.length - 1], capital: 10000, fees: feeInputs(s) };
  }
  function feeInputs(s) {
    const f = ZS.FEES[s.kind];
    return { rate: +(f.rate * 10000).toFixed(2), min: f.min, slip: +(f.slip * 100).toFixed(2), ticks: f.slipTicks };
  }
  function feeOf(rule) {
    const s = DATA.byName[rule.series], f = ZS.FEES[s.kind];
    return { rate: rule.fees.rate / 10000, min: rule.fees.min, stamp: f.stamp, slip: isFut(s) ? 0 : rule.fees.slip / 100, slipTicks: isFut(s) ? rule.fees.ticks : 0 };
  }
  function cfgOf(rule) {
    const s = DATA.byName[rule.series];
    return { series: s, template: rule.template, params: Object.assign({}, rule.params[rule.template]), capital: rule.capital,
      side: isFut(s) ? rule.side : 'long', fee: feeOf(rule), from: s.dates.indexOf(rule.from), to: s.dates.indexOf(rule.to) };
  }
  function compute(rule) {
    const cfg = cfgOf(rule);
    const res = ZS.run(cfg);
    const hc = ZS.health(cfg, res);
    if (cfg.series.minute) { // 分钟示例只有几天，分不了两半
      const h = hc.items.find((c) => c.key === 'half');
      h.state = 'few'; h.text = '这段时间只有 5 个交易日，不到 2 年，算不出可靠的结论。';
      const ok = hc.items.filter((c) => c.state === 'pass' || c.state === 'fail');
      hc.n = ok.length; hc.passed = ok.filter((c) => c.state === 'pass').length;
    }
    const slip = res.trades.reduce((a, t) => a + Math.abs(t.px - t.raw) * t.q, 0);
    return { rule: JSON.parse(JSON.stringify(rule)), cfg, res, hc, slip, bh: hc.items[0].bh || ZS.buyHoldRun(cfg) };
  }
  function ruleShort(rule) { return unitWord(ruleText(rule), DATA.byName[rule.series]); }
  function ruleText(rule) {
    const p = rule.params[rule.template];
    const d = {
      maCross: p.fast + ' 日和 ' + p.slow + ' 日，最多拿 ' + p.hold + ' 天',
      grid: '跌 ' + p.down + '% 买、涨 ' + p.up + '% 卖，最多 ' + p.max + ' 份',
      dca: '每 ' + p.every + ' 天买 ' + nf.format(p.money) + ' 元',
      breakout: p.high + ' 天新高买、' + p.low + ' 天新低卖',
      aboveMa: p.w + ' 日均线',
      meanRevert: '比 ' + p.w + ' 日均线低 ' + p.pct + '%',
      dip: '连跌 ' + p.n + ' 天买、拿 ' + p.hold + ' 天',
      volume: p.w + ' 天平均的 ' + p.x + ' 倍、拿 ' + p.hold + ' 天',
      stopTp: '赚 ' + p.tp + '% 或亏 ' + p.sl + '% 就卖',
      buyHold: '',
    }[rule.template];
    return ZS.TEMPLATES[rule.template].name + (d ? '（' + d + '）' : '');
  }
  const TPL_GROUPS = [
    [['跟着走势', ['maCross', 'breakout', 'aboveMa', 'volume']], ['对照', ['buyHold']]],
    [['跌了再买', ['grid', 'meanRevert', 'dip']], ['按时间或按盈亏', ['dca', 'stopTp']]],
  ];
  const TPL_ORDER = TPL_GROUPS.flat().flatMap((g) => g[1]);

  // ---------- 规则句子 ----------
  const DIRS = [['up', '向上穿过'], ['down', '向下穿过']];
  function words(rule) {
    const s = DATA.byName[rule.series];
    if (!isFut(s)) return { buy: '买入', sell: '卖出' };
    return rule.side === 'short' ? { buy: '开空', sell: '平仓' } : { buy: '开多', sell: '平仓' };
  }
  function parts(rule) {
    const w = words(rule);
    const P = {
      maCross: ['当', { k: 'fast', tip: '短均线：最近几天收盘价的平均。天数越少，越贴近每天的价格。', min: 2, max: 60 }, '日均线',
        { k: 'buyDir', opts: DIRS, tip: '「向上穿过」：短均线从长均线下面走到上面。' },
        { k: 'slow', tip: '长均线：更多天收盘价的平均，变得比短均线慢。', min: 3, max: 250 }, '日均线时' + w.buy + '，',
        { k: 'sellDir', opts: DIRS, tip: w.sell + '看的方向。常见的是和' + w.buy + '相反。' }, '时' + w.sell + '，最多拿',
        { k: 'hold', tip: w.buy + '后最多拿几个交易日。到了就' + w.sell + '，不管有没有穿过。', min: 1, max: 999 }, '天。'],
      grid: ['价格每跌', { k: 'down', unit: '%', tip: '和上一次成交价比，收盘价跌了这么多，就买一份。', min: 1, max: 50 }, '买一份，每涨',
        { k: 'up', unit: '%', tip: '和上一次成交价比，收盘价涨了这么多，就卖掉最早买的那一份。', min: 1, max: 50 }, '卖一份，最多',
        { k: 'max', tip: '本金平均分成这么多份。份数越多，每份越少。', min: 2, max: 50 }, '份。'],
      dca: ['每', { k: 'every', tip: '隔多少个交易日买一次。大约 20 个交易日是一个月。', min: 1, max: 250 }, '个交易日买入',
        { k: 'money', unit: '元', tip: '每次花多少钱。按一手取整，不够一手的钱留着。', min: 100, max: 10000000 }, '，一直不卖。'],
      breakout: ['收盘价比前', { k: 'high', tip: '和前面多少天的收盘价比。今天比它们都高，就' + w.buy + '。', min: 2, max: 250 }, '天都高时' + w.buy + '，比前',
        { k: 'low', tip: '和前面多少天的收盘价比。今天比它们都低，就' + w.sell + '。', min: 2, max: 250 }, '天都低时' + w.sell + '。'],
      aboveMa: ['收盘价在', { k: 'w', tip: '多少天收盘价的平均。天数越多，线越平。', min: 2, max: 250 }, '日均线上方时拿着，跌到下方就' + w.sell + '。'],
      meanRevert: ['收盘价比', { k: 'w', tip: '多少天收盘价的平均。', min: 2, max: 250 }, '日均线低',
        { k: 'pct', unit: '%', tip: '低多少才' + w.buy + '。数字越大，机会越少。', min: 1, max: 50 }, '时' + w.buy + '，回到均线时' + w.sell + '。'],
      dip: ['连着跌', { k: 'n', tip: '收盘价连续比前一天低的天数。', min: 1, max: 20 }, '天后' + w.buy + '，拿',
        { k: 'hold', tip: w.buy + '后拿几个交易日就' + w.sell + '。', min: 1, max: 250 }, '天' + w.sell + '。'],
      volume: ['成交量是前', { k: 'w', tip: '和前面多少天的平均成交量比。', min: 2, max: 250 }, '天平均的',
        { k: 'x', tip: '大几倍才算「放量」。', min: 1, max: 20 }, '倍、当天又收涨时' + w.buy + '，拿',
        { k: 'hold', tip: w.buy + '后拿几个交易日就' + w.sell + '。', min: 1, max: 250 }, '天' + w.sell + '。'],
      stopTp: [w.buy + '后赚到', { k: 'tp', unit: '%', tip: '比成交价多赚这么多就' + w.sell + '。', min: 1, max: 100 }, '就' + w.sell + '，亏到',
        { k: 'sl', unit: '%', tip: '比成交价多亏这么多也' + w.sell + '。', min: 1, max: 100 }, '也' + w.sell + '，' + w.sell + '后等',
        { k: 'wait', tip: w.sell + '后等几个交易日再' + w.buy + '。', min: 1, max: 250 }, '天再' + w.buy + '。'],
      buyHold: ['第一天开盘' + w.buy + '，之后一直拿着不动。'],
    };
    return P[rule.template];
  }
  function meaning(rule) {
    const s = DATA.byName[rule.series], p = rule.params[rule.template], w = words(rule);
    const allIn = isFut(s) ? '按 1 手' : '用全部本金';
    const lot = isFut(s) ? '按整手算，钱不够 1 手就不做。' : '按一手 ' + s.lot + ' ' + qtyWord(s) + '取整，钱不够一手就不买。';
    const tail = '都是每天收盘后看一眼，第二天开盘成交。' + lot;
    const dn = (d) => (d === 'up' ? '从下面穿到上面' : '从上面穿到下面');
    const M = {
      maCross: '每天算两条平均价：最近 ' + p.fast + ' 天的和最近 ' + p.slow + ' 天的。' + p.fast + ' 天那条' + dn(p.buyDir) + '，就' + allIn + w.buy + '；' + dn(p.sellDir) + '，就全部' + w.sell + '。' + w.buy + '后拿满 ' + p.hold + ' 个交易日还没' + w.sell + '，也' + w.sell + '。',
      grid: '把本金分成 ' + p.max + ' 份，每份约 ' + nf.format(rule.capital / p.max) + ' 元。收盘价比上一次成交价跌了 ' + p.down + '%，买一份；涨了 ' + p.up + '%，卖掉最早买的一份。手里最多 ' + p.max + ' 份。',
      dca: '从第一天起，每隔 ' + p.every + ' 个交易日买入约 ' + nf.format(p.money) + ' 元，钱花完就停，一直不卖。',
      breakout: '收盘价比前 ' + p.high + ' 天都高，就' + allIn + w.buy + '；拿着的时候，收盘价比前 ' + p.low + ' 天都低，就全部' + w.sell + '。',
      aboveMa: '收盘价在最近 ' + p.w + ' 天平均价的上方，就拿着；跌到下方，就全部' + w.sell + '，等它回到上方再' + w.buy + '。',
      meanRevert: '收盘价比最近 ' + p.w + ' 天平均价低 ' + p.pct + '% 以上，就' + w.buy + '；回到平均价，就' + w.sell + '。',
      dip: '收盘价连续 ' + p.n + ' 天一天比一天低，就' + w.buy + '；拿满 ' + p.hold + ' 个交易日就' + w.sell + '。',
      volume: '当天成交量是前 ' + p.w + ' 天平均的 ' + p.x + ' 倍以上，而且收盘上涨，就' + w.buy + '；拿满 ' + p.hold + ' 个交易日就' + w.sell + '。',
      stopTp: '第一天先' + w.buy + '。之后比成交价多赚 ' + p.tp + '% 或多亏 ' + p.sl + '%，就' + w.sell + '；' + w.sell + '后等 ' + p.wait + ' 个交易日再' + w.buy + '。',
      buyHold: '第一天开盘' + allIn + w.buy + '，之后什么都不做，一直拿到最后一天。常拿来当对照。',
    };
    let extra = '';
    if (isFut(s) && rule.side === 'short') extra = '这里是做空：价格跌了赚钱，涨了亏钱。';
    return M[rule.template] + extra + tail;
  }

  // ---------- 外框 ----------
  const ROUTES = ['data', 'rules', 'results', 'records'];
  const NAMES = { data: '数据', rules: '搭规则', results: '看结果', records: '我的记录' };
  function route() { const r = location.hash.replace('#/', ''); return ROUTES.includes(r) ? r : 'data'; }
  function navSubs() {
    const n = S.tables.length;
    return {
      data: n ? n + ' 张表' : '还没有数据',
      rules: !n ? '先放数据' : S.mode !== 'py' ? ZS.TEMPLATES[S.rule.template].name + ' · ' + S.rule.series : S.py.run ? '正在跑，' + Math.floor(S.py.run.pct) + '%' : 'Python · ' + S.py.name,
      results: S.result ? '总收益 ' + pct((S.result.multi ? S.result.D.sum : S.result.res).ret, true) : '还没跑过',
      records: S.records.length + ' 条',
    };
  }
  function renderNav() {
    const r = route(), sub = navSubs();
    const icons = { data: 'data', rules: 'rule', results: 'chart', records: 'list' };
    $('#nav').innerHTML = ROUTES.map((k, i) =>
      '<a href="#/' + k + '" title="快捷键 ' + MOD + ' + ' + (i + 1) + '"' + (k === r ? ' aria-current="page"' : '') + '><span class="step" aria-hidden="true">' + (i + 1) + '</span><span class="lbl">' + NAMES[k] + '</span><span class="sub">' + esc(sub[k]) + '</span></a>').join('');
    void icons;
    $('#status-left').innerHTML = (S.tables.length ? '示例数据 · ' + S.tables.length + ' 张表 · 数据到 2025-12-31' : '还没有导入数据') + ' · ' + MOD + ' + 1–4 换页';
  }
  function head(title, lead, acts) {
    $('#page-head').innerHTML = '<div class="titles"><h1>' + title + ' ' + (S.tables.length ? SAMPLE : '') + '</h1><p class="lead">' + lead + '</p></div><div class="acts">' + (acts || '') + '</div>';
  }
  function render() {
    const r = route();
    renderNav();
    document.title = NAMES[r] + ' · 知数回测';
    ({ data: renderData, rules: renderRules, results: renderResults, records: renderRecords })[r]();
    $$('#content input:not([type=checkbox]), #content select').forEach((i) => i.setAttribute('autocomplete', 'off'));
  }
  window.addEventListener('hashchange', () => { render(); $('#content').scrollTop = 0; $('#main').focus({ preventScroll: true }); });

  // 主题
  function applyThemeBtn() {
    const dark = document.documentElement.dataset.theme ? document.documentElement.dataset.theme === 'dark' : matchMedia('(prefers-color-scheme: dark)').matches;
    $('#theme-btn').innerHTML = ic(dark ? 'sun' : 'moon') + '<span>' + (dark ? '浅色' : '深色') + '</span>';
    $('#theme-btn').setAttribute('aria-label', dark ? '换成浅色' : '换成深色');
    $$('meta[name="theme-color"]').forEach((m) => (m.content = dark ? '#0f1318' : '#f7f8fa'));
  }
  $('#theme-btn').addEventListener('click', () => {
    const dark = document.documentElement.dataset.theme ? document.documentElement.dataset.theme === 'dark' : matchMedia('(prefers-color-scheme: dark)').matches;
    document.documentElement.dataset.theme = dark ? 'light' : 'dark';
    try { localStorage.setItem('zs-theme', document.documentElement.dataset.theme); } catch (e) {}
    applyThemeBtn();
  });
  matchMedia('(prefers-color-scheme: dark)').addEventListener('change', applyThemeBtn);
  $('#gloss-btn').addEventListener('click', () => $('#dlg-gloss').showModal());
  $$('kbd.mod').forEach((k) => (k.textContent = MOD));

  // 提示条
  function toast(msg, action, focusIt) {
    const el = document.createElement('div');
    el.className = 'toast';
    el.innerHTML = '<span>' + msg + '</span>' + (action ? '<button class="btn sm" type="button">' + action.label + '</button>' : '') +
      '<button class="btn sm ghost t-x" type="button" aria-label="关闭提示">' + ic('x') + '</button>';
    $('#toasts').appendChild(el);
    let done = false, timer = null, left = action ? 12000 : 4000, t0 = 0;
    const close = () => {
      if (done) return;
      done = true; clearTimeout(timer);
      const had = el.contains(document.activeElement);
      el.remove();
      if (had && typeof focusIt === 'function') { const t = focusIt(); t && t.focus(); }
    };
    const start = () => { t0 = Date.now(); timer = setTimeout(close, left); };
    const pause = () => { clearTimeout(timer); left = Math.max(1500, left - (Date.now() - t0)); };
    el.addEventListener('mouseenter', pause); el.addEventListener('focusin', pause);
    el.addEventListener('mouseleave', start); el.addEventListener('focusout', (e) => { if (!el.contains(e.relatedTarget)) start(); });
    el.addEventListener('keydown', (e) => { if (e.key === 'Escape') close(); });
    el.querySelector('.t-x').addEventListener('click', close);
    if (action) el.querySelector('button').addEventListener('click', () => { action.run(); close(); });
    start();
    if (focusIt && action) el.querySelector('button').focus();
  }

  // ---------- 1 数据 ----------
  function tableDesc(t) {
    const ss = t.series.map((n) => DATA.byName[n]).filter(Boolean);
    if (t.minute) return t.desc;
    const s0 = ss[0];
    const unit = s0.kind === '股指期货' ? '个主力连续合约（每段时间交易最多的合约，接成一条）' : s0.kind === 'ETF' ? '只示例 ETF' : s0.kind === '可转债' ? '只示例可转债' : s0.kind === '指数' ? '个示例指数' : '只示例股票';
    const nm = ss.length === 1 && s0.kind === '股票' ? '（' + s0.name + '）' : '';
    return ss.length + ' ' + unit + nm + '，' + s0.dates[0] + ' 到 ' + s0.dates[s0.dates.length - 1];
  }
  function tableRows(t) {
    if (t.minute) return t.rows;
    return t.series.reduce((a, n) => a + DATA.byName[n].dates.length, 0) - (t.warn ? 3 : 0);
  }

  function renderData() {
    const has = S.tables.length > 0;
    head('数据', has ? '这里的表会用在搭规则和看结果里。表格内容只存在这台电脑上。' : '第一次用，先看一个例子，再放自己的数据。',
      has ? '<a class="btn primary" href="#/rules">数据好了，去搭规则 ' + ic('arrow') + '</a>' : '');
    const left = has ? dropSmall() + tablesPanel() : dropBig();
    $('#content').innerHTML = '<div class="data-grid"><div class="col">' + left + '</div><div class="col">' + keyPanel() + '</div></div>';
    bindData();
  }
  function dropSmall() {
    return '<div class="drop" id="drop">' +
      '<div class="ico" aria-hidden="true">' + ic('upload') + '</div>' +
      '<div class="txt"><strong>把数据包或表格拖到这里</strong><p>我们的数据包（.zip）会自动认出是哪类数据。自己的 CSV、Excel 也行，要有日期和收盘价两列。</p></div>' +
      '<div class="acts"><button class="btn" type="button" data-act="pick">' + ic('file') + '选择文件…</button>' +
      '<button class="btn ghost" type="button" data-act="minute">导入分钟数据包（示意）</button></div></div>';
  }
  function dropBig() {
    return '<div class="drop big" id="drop">' +
      '<div class="ico" aria-hidden="true">' + ic('upload') + '</div>' +
      '<div class="txt"><strong>先看一个例子，再换成你的数据</strong><p>点一下，软件用自带的示例数据跑完一条规则，直接给你看结果。</p><p>已经有数据了？把我们的数据包（.zip）或自己的 CSV、Excel 拖到这里。</p></div>' +
      '<div class="acts"><button class="btn primary lg" type="button" data-act="demo">先看一个现成例子</button>' +
      '<button class="btn lg" type="button" data-act="pick">' + ic('file') + '选择文件…</button></div>' +
      '<p class="flow" aria-label="接下来的步骤"><b>1 看例子</b>' + ic('chev') + '<span>2 换成你的数据</span>' + ic('chev') + '<span>3 搭自己的规则</span></p></div>';
  }
  function tablesPanel() {
    const rows = S.tables.map((t) => {
      const open = S.preview === t.id;
      return '<tr' + (open ? ' class="open"' : '') + '><td><div class="name">' + esc(t.name) + ' <span class="tag outline">' + esc(t.kind) + '</span></div>' +
        '<div class="desc">' + esc(tableDesc(t)).replace(/(\d{4}-\d{2}-\d{2})/g, '<span class="nw">$1</span>') + '</div>' + (t.warn ? '<div class="warn">' + ic('alert') + esc(t.warn) + '</div>' : '') + '</td>' +
        '<td class="n num">' + nf.format(tableRows(t)) + ' 行</td><td class="small muted nw">' + esc(t.src) + '</td>' +
        '<td class="acts"><button class="btn sm" type="button" data-prev="' + t.id + '" aria-expanded="' + open + '" aria-controls="pv-' + t.id + '">' + (open ? '收起' : '预览') + '</button> ' +
        '<button class="btn sm ghost" type="button" data-exp="' + t.id + '">' + ic('download') + '导出</button> ' +
        '<button class="btn sm ghost" type="button" data-del="' + t.id + '" aria-label="移除 ' + esc(t.name) + '">' + ic('trash') + '</button></td></tr>' +
        (open ? '<tr class="preview-row" id="pv-' + t.id + '"><td colspan="4">' + previewHtml(t) + '</td></tr>' : '');
    }).join('');
    return '<section class="panel" aria-labelledby="tbl-h"><div class="panel-h"><h2 id="tbl-h" class="grow">已经导入的表</h2><span class="hint">' + S.tables.length + ' 张</span></div>' +
      '<table class="grid tables"><thead><tr><th>表</th><th class="n">行数</th><th>来源</th><th class="n"><span class="sr-only">操作</span></th></tr></thead><tbody>' + rows + '</tbody></table></section>';
  }
  function previewHtml(t) {
    if (t.minute) return '<div class="preview"><p class="small muted">分钟数据太多，预览只显示 1 天。正式版本里会有完整预览。</p></div>';
    const s = DATA.byName[t.series[0]];
    const n = s.dates.length;
    const rows = [];
    for (let i = n - 6; i < n; i++) rows.push('<tr><td class="num">' + s.dates[i] + '</td><td class="n">' + pxFmt(s, s.open[i]) + '</td><td class="n">' + pxFmt(s, s.high[i]) + '</td><td class="n">' + pxFmt(s, s.low[i]) + '</td><td class="n">' + pxFmt(s, s.close[i]) + '</td><td class="n">' + (s.susp[i] ? '停牌' : nf.format(s.vol[i] / 100)) + '</td></tr>');
    return '<div class="preview"><div><table class="grid"><caption class="sr-only">' + esc(s.name) + ' 最后 6 天</caption><thead><tr><th>日期</th><th class="n">开盘</th><th class="n">最高</th><th class="n">最低</th><th class="n">收盘</th><th class="n">成交量（手）</th></tr></thead><tbody>' + rows.join('') + '</tbody></table></div>' +
      '<div class="kbox"><div class="cap"><span>' + esc(s.name) + '</span><span>最近 40 天</span></div>' + kline(s, n - 40, n - 1) + '<div class="cap"><span>空心：收盘比开盘高</span><span>实心：收盘比开盘低</span></div></div>' +
      '<div class="preview-foot"><span>只列出 ' + esc(s.name) + ' 的最后 6 天。' + (t.series.length > 1 ? '这张表里还有 ' + (t.series.length - 1) + ' 只。' : '') + '</span>' +
      '<button class="btn sm" type="button" data-exp="' + t.id + '">' + ic('download') + '导出这张表（CSV）</button></div></div>';
  }
  function kline(s, a, b) {
    const W = 240, H = 104, pad = 4;
    let lo = Infinity, hi = -Infinity;
    for (let i = a; i <= b; i++) { lo = Math.min(lo, s.low[i]); hi = Math.max(hi, s.high[i]); }
    const n = b - a + 1, bw = (W - pad * 2) / n;
    const y = (v) => pad + (hi - v) / (hi - lo || 1) * (H - pad * 2);
    let g = '';
    for (let i = a; i <= b; i++) {
      const x = pad + (i - a) * bw + bw / 2, up = s.close[i] >= s.open[i];
      const col = up ? 'var(--up)' : 'var(--down)';
      const t = y(Math.max(s.open[i], s.close[i])), bt = y(Math.min(s.open[i], s.close[i]));
      g += '<line x1="' + x.toFixed(1) + '" x2="' + x.toFixed(1) + '" y1="' + y(s.high[i]).toFixed(1) + '" y2="' + y(s.low[i]).toFixed(1) + '" stroke="' + col + '" stroke-width="1"/>' +
        '<rect x="' + (x - bw * 0.35).toFixed(1) + '" y="' + t.toFixed(1) + '" width="' + (bw * 0.7).toFixed(1) + '" height="' + Math.max(1, bt - t).toFixed(1) + '" fill="' + (up ? 'var(--surface)' : col) + '" stroke="' + col + '" stroke-width="1"/>';
    }
    return '<svg viewBox="0 0 ' + W + ' ' + H + '" width="100%" role="img" aria-label="' + esc(s.name) + ' 最近 40 天的 K 线（示例）">' + g + '</svg>';
  }
  function keyPanel() {
    let body;
    if (!S.key || S.keyEdit) {
      body = '<div class="panel-b"><label class="field" for="key-in">' + (S.keyEdit ? '粘贴新的 Key。保存之前，旧的 Key 照常能用' : '把 Key 粘贴进来，只需要一次') + '</label>' +
        '<div class="key-row" style="margin-top:4px"><input type="password" id="key-in" name="data-key" autocomplete="off" spellcheck="false" placeholder="例如 zsk_…" aria-describedby="key-help">' +
        '<button class="btn ghost" type="button" data-act="key-eye" aria-label="显示 Key" aria-pressed="false">' + ic('eye') + '</button>' +
        '<button class="btn primary" type="button" data-act="key">保存 Key</button>' + (S.keyEdit ? '<button class="btn" type="button" data-act="key-cancel">取消</button>' : '') + '</div>' +
        '<p class="xs muted" id="key-help" style="margin-top:8px">保存前会先请你看一下数据条款。没有 Key 也能用：示例数据包和自己的表格都不需要 Key。</p>' +
        '<p class="keynote">' + ic('lock') + '<span>Key 会保存在系统钥匙串里，不会写进软件的文件。</span></p></div>' +
        '<div class="panel-b" style="border-top:1px solid var(--border)"><p class="small faint">填好 Key 之后，这里会列出每类数据到哪天、占多大地方，以及更新按钮。</p></div>';
    } else {
      const on = S.kinds.filter((k) => k.on).length;
      body = '<div class="panel-b"><div class="key-row"><span class="mask" aria-label="已保存的 Key，只显示最后 4 位">zsk_••••••••••••' + esc(S.key.tail) + '</span>' +
        '<button class="btn sm" type="button" data-act="key-change">更换</button><button class="btn sm ghost" type="button" data-act="key-remove">移除</button></div>' +
        '<p class="keynote">' + ic('lock') + '<span>Key 保存在系统钥匙串里，不会写进软件的文件，这里也只显示最后 4 位。已同意数据条款。<button class="btn link xs" type="button" data-act="terms-view">再看一遍条款</button></span></p></div>' +
        '<div class="panel-h" style="border-top:1px solid var(--border)"><h3 class="grow small">这把 Key 能用的数据（' + on + ' / ' + S.kinds.length + ' 类）</h3><button class="btn sm" type="button" data-act="upd-all">' + ic('refresh') + '全部更新</button></div>' +
        '<ul class="kinds">' + S.kinds.map(kindRow).join('') + '</ul>';
    }
    return '<section class="panel" aria-labelledby="key-h"><div class="panel-h"><h2 id="key-h" class="grow">数据服务</h2>' + (S.key ? '<span class="tag blue">' + ic('check') + '已连接</span>' : '<span class="tag">还没填 Key</span>') + '</div>' + body + '</section>';
  }
  function kindRow(k) {
    const view = k.view ? ' <span class="tag outline">只能查看</span>' : '';
    if (!k.on) return '<li class="off"><span class="k-name">' + esc(k.name) + view + ' <span class="tag">没有开通</span></span><span class="k-meta">这把 Key 没有包含这类数据，所以不能下载。</span><span class="k-act"></span></li>';
    let act;
    if (S.updating[k.id] === 'run') act = '<span class="done" role="status">' + ic('refresh') + '更新中…</span>';
    else if (k.minute) act = '<button class="btn sm" type="button" data-act="minute">选年份和股票…</button>';
    else if (k.stale && S.updating[k.id] !== 'done') act = '<button class="btn sm" type="button" data-upd="' + k.id + '">更新</button>';
    else act = S.updating[k.id] === 'done' ? '<span class="done" role="status">' + ic('check') + '已是最新</span>' : '<button class="btn sm ghost" type="button" data-upd="' + k.id + '">更新</button>';
    const to = k.stale && S.updating[k.id] !== 'done' ? '到 ' + k.to + '，可更新到 ' + k.stale : '到 ' + (S.updating[k.id] === 'done' && k.stale ? k.stale : k.to);
    const meta = '<span class="nw">' + esc(to) + '</span> · <span class="nw">占用 ' + esc(k.size) + '</span>' + (k.note ? ' · ' + esc(k.note) : '') + (k.view ? ' · 能在这里预览，不能放进规则回测' : '') + (k.gloss ? '<br>' + esc(k.gloss) : '');
    return '<li><span class="k-name">' + esc(k.name) + view + '</span><span class="k-meta">' + meta + '</span><span class="k-act">' + act + '</span></li>';
  }

  function bindData() {
    const c = $('#content');
    c.onclick = (e) => {
      const b = e.target.closest('button'); if (!b) return;
      const a = b.dataset.act;
      if (a === 'demo') {
        S.tables = defaultTables().slice(0, 4); S.rule = defaultRule(); S.result = compute(S.rule); S.sel = null; S.demo = true;
        location.hash = '#/results'; return;
      }
      if (a === 'sample') { S.tables = defaultTables().slice(0, 4); toast('示例数据包已导入：4 张表。下一步去搭规则。'); render(); return; }
      if (a === 'pick') { $('#file-in').click(); return; }
      if (a === 'minute') { openMinutes(); return; }
      if (a === 'key') { saveKey(); return; }
      if (a === 'key-change') { S.keyEdit = true; render(); $('#key-in').focus(); return; }
      if (a === 'key-cancel') { S.keyEdit = false; render(); $('[data-act="key-change"]').focus(); return; }
      if (a === 'key-eye') { const i = $('#key-in'), show = i.type === 'password'; i.type = show ? 'text' : 'password'; b.setAttribute('aria-pressed', show); b.setAttribute('aria-label', show ? '隐藏 Key' : '显示 Key'); return; }
      if (a === 'key-remove') { const old = S.key; S.key = null; render(); toast('Key 已从钥匙串移除。', { label: '撤销', run: () => { S.key = old; render(); } }, () => $('[data-act="key-change"]') || $('#key-in')); return; }
      if (a === 'terms-view') { openTerms(true); return; }
      if (a === 'upd-all') { S.kinds.filter((k) => k.on && !k.minute).forEach((k) => upd(k.id)); return; }
      if (b.dataset.upd) { upd(b.dataset.upd); return; }
      if (b.dataset.prev) { S.preview = S.preview === b.dataset.prev ? null : b.dataset.prev; render(); const nb = $('[data-prev="' + b.dataset.prev + '"]'); nb && nb.focus(); return; }
      if (b.dataset.exp) { const t = S.tables.find((x) => x.id === b.dataset.exp); toast('已导出「' + esc(t.name.replace(/\.csv$/, '')) + '.csv」，放在「下载」文件夹里（示意）。', { label: '打开所在文件夹', run: () => {} }); return; }
      if (b.dataset.del) {
        const i = S.tables.findIndex((x) => x.id === b.dataset.del), t = S.tables[i];
        S.tables.splice(i, 1); if (S.preview === t.id) S.preview = null; render();
        toast('已移除「' + esc(t.name) + '」。', { label: '撤销', run: () => { S.tables.splice(i, 0, t); render(); } },
          () => $('[data-prev="' + t.id + '"]') || $$('[data-prev]')[Math.min(i, $$('[data-prev]').length - 1)] || $('#drop button'));
      }
    };
    const drop = $('#drop');
    if (drop) {
      drop.addEventListener('dragover', (e) => { e.preventDefault(); drop.classList.add('over'); });
      drop.addEventListener('dragleave', () => drop.classList.remove('over'));
      drop.addEventListener('drop', (e) => { e.preventDefault(); drop.classList.remove('over'); const f = e.dataTransfer.files[0]; if (f) importFile(f.name); });
    }
  }
  $('#file-in').addEventListener('change', (e) => { const f = e.target.files[0]; if (f) importFile(f.name); e.target.value = ''; });
  function importFile(name) {
    if (/分钟|1min|minute/i.test(name)) { openMinutes(); return; }
    if (/\.zip$/i.test(name)) {
      if (!S.tables.find((t) => t.id === 't-etf')) { S.tables.push(defaultTables()[1]); toast('认出来了：这是「ETF 日线」数据包，已导入 1 张表。'); }
      else toast('这个数据包里的表已经导入过了，没有重复导入。');
      render(); return;
    }
    if (/\.(csv|xlsx?|xls)$/i.test(name)) {
      if (!S.tables.find((t) => t.id === 't-own')) S.tables.push(Object.assign(defaultTables()[4], { name: name }));
      toast('已导入「' + esc(name) + '」。认出了日期、开盘、最高、最低、收盘、成交量 6 列。'); render(); return;
    }
    toast('认不出这个文件。请放 .zip 数据包，或者 CSV、Excel 表格。');
  }
  function upd(id) {
    S.updating[id] = 'run'; render();
    setTimeout(() => { S.updating[id] = 'done'; render(); }, 900);
  }
  function saveKey() {
    const v = $('#key-in').value.trim();
    if (!v) { $('#key-in').setAttribute('aria-invalid', 'true'); $('#key-help').textContent = '先把 Key 粘贴到上面的框里。Key 一般以 zsk_ 开头。'; $('#key-in').focus(); return; }
    openTerms(false, v);
  }
  function openTerms(viewOnly, keyVal) {
    const d = $('#dlg-terms'), ok = $('#terms-ok'), go = $('#terms-go');
    ok.checked = false; go.disabled = true;
    ok.closest('label').hidden = !!viewOnly;
    go.hidden = !!viewOnly;
    d.querySelector('[value="cancel"]').textContent = viewOnly ? '关闭' : '先不用';
    ok.onchange = () => (go.disabled = !ok.checked);
    d.onclose = () => {
      if (viewOnly) return;
      if (d.returnValue === 'ok' && ok.checked) {
        S.key = { tail: keyVal.slice(-4).toUpperCase() }; S.keyEdit = false;
        render(); toast('Key 已保存到系统钥匙串。下面列出了它能用的数据。');
      } else toast(S.key ? '没有同意条款，新 Key 没有保存，旧的 Key 照常能用。' : '没有同意条款，Key 没有保存。示例数据包和自己的表格照样能用。');
    };
    d.showModal();
  }
  function openMinutes() {
    const d = $('#dlg-mins');
    const years = [2021, 2022, 2023, 2024, 2025];
    $('#mins-years').innerHTML = '<legend>年份</legend>' + years.map((y) => '<label class="check"><input type="checkbox" name="y" value="' + y + '"' + (y === 2025 ? ' checked' : '') + '> ' + y + ' 年</label>').join('');
    $('#mins-stocks').innerHTML = '<legend>股票</legend>' + ['A', 'B', 'C'].map((x) => '<label class="check"><input type="checkbox" name="st" value="' + x + '" checked> 示例股票 ' + x + '</label>').join('');
    const calc = () => {
      const ny = $$('#mins-years input:checked').length, ns = $$('#mins-stocks input:checked').length;
      const gb = ny * ns * 0.8;
      $('#mins-size').textContent = gb ? gb.toFixed(1) + ' GB' : '0 GB';
      $('#mins-free').textContent = '（这台电脑还剩 212 GB，示意）';
      $('#mins-go').disabled = !gb;
      $('#mins-hint').textContent = gb ? '共 ' + ny + ' 年 × ' + ns + ' 只，每年每只约 0.8 GB' : '至少选一年和一只股票';
    };
    d.oninput = calc; calc();
    d.onclose = () => {
      if (d.returnValue !== 'ok') return;
      const ny = $$('#mins-years input:checked').map((x) => x.value), ns = $$('#mins-stocks input:checked').length;
      if (!S.tables.find((t) => t.id === 't-min')) S.tables.push({ id: 't-min', name: '示例股票 1 分钟', src: '数据包', kind: 'A股 1 分钟', series: [], minute: true,
        desc: ns + ' 只示例股票，' + ny.join('、') + ' 年，每分钟一行', rows: ny.length * ns * 58560 });
      render(); toast('分钟数据已导入，约占 ' + (ny.length * ns * 0.8).toFixed(1) + ' GB。');
    };
    d.showModal();
  }

  // ---------- 2 搭规则 ----------
  function seriesOptions() {
    const avail = new Set(S.tables.flatMap((t) => t.series));
    const groups = [['A股', '股票'], ['ETF', 'ETF'], ['可转债', '可转债'], ['股指期货', '股指期货']];
    return groups.map(([label, kind]) => {
      const opts = DATA.all.filter((s) => s.kind === kind && avail.has(s.name));
      return opts.length ? '<optgroup label="' + label + '">' + opts.map((s) => '<option' + (s.name === S.rule.series ? ' selected' : '') + '>' + esc(s.name) + '</option>').join('') + '</optgroup>' : '';
    }).join('');
  }
  function renderRules() {
    if (!S.tables.length) { needData('搭规则'); return; }
    if (S.mode === 'py') { renderPy(); return; }
    const R = S.rule, s = DATA.byName[R.series], T = ZS.TEMPLATES;
    head('搭规则', '挑一个模板，把空格里的数字改成想试的。回测：用过去的数据，看这条规则当时会怎样。', '');
    const card = (k) => '<button type="button" class="tpl" role="radio" aria-checked="' + (k === R.template) + '" tabindex="' + (k === R.template ? 0 : -1) + '" data-tpl="' + k + '"><span class="t-name">' + T[k].name + ic('check') + '</span><span class="t-blurb">' + T[k].blurb + '</span></button>';
    const tpls = TPL_GROUPS.map((row) => '<div class="tpl-row">' + row.map((g) => '<div class="tpl-g" role="presentation" style="grid-column:span ' + g[1].length + '"><span class="tpl-gl" aria-hidden="true">' + g[0] + '</span><div class="tpl-gc" style="grid-template-columns:repeat(' + g[1].length + ',minmax(0,1fr))">' + g[1].map(card).join('') + '</div></div>').join('') + '</div>').join('');
    const fut = isFut(s);
    const lot = ZS.lotCost(s, s.dates.indexOf(R.from));
    const futBox = fut ? '<div class="wide explain"><b>先说清楚股指期货的三件事。</b><br>' +
      '<b>合约乘数</b>：价格每变 1 点，1 手赚或亏 ' + s.mult + ' 元。开始那天价格约 ' + nf.format(s.open[s.dates.indexOf(R.from)]) + ' 点，1 手的合约价值约 ' + nf.format(lot) + ' 元。<br>' +
      '<b>保证金</b>：真实交易时只要先交合约价值的一部分（示意按 12%，约 ' + nf.format(lot * 0.12) + ' 元），涨跌对本金的影响会放大好几倍。这里按全额算、不放大，方便和一直拿着比较。<br>' +
      '<b>做多 / 做空</b>：做多是价格涨了赚钱；做空是价格跌了赚钱，涨了亏钱。</div>' : '';
    const f = R.fees, kindFee = ZS.FEES[s.kind];
    const stamp = '卖出时收 ' + (kindFee.stamp * 100).toFixed(2) + '%';
    const slipField = fut
      ? '<label class="field">滑点<span class="unit-in"><input type="number" name="ticks" min="0" max="10" step="1" value="' + f.ticks + '" inputmode="numeric"> 跳</span><small>1 跳是最小的价格变动，这里是 ' + s.tick + ' 点，1 手 ' + nf.format(s.tick * s.mult) + ' 元。开仓、平仓都按差 ' + f.ticks + ' 跳算。</small></label>'
      : '<label class="field">滑点<span class="unit-in"><input type="number" name="slip" min="0" max="5" step="0.05" value="' + f.slip + '" inputmode="decimal"> %</span><small>真实成交价常比看到的价格差一点。买按高一点、卖按低一点算。</small></label>';
    const content = modeTabs() +
      '<div class="rules-grid"><div class="col">' +
      '<section aria-labelledby="s1"><h2 class="sec-title" id="s1"><span class="n" aria-hidden="true">1</span>选一个模板</h2><div class="tpls" role="radiogroup" aria-labelledby="s1">' + tpls + '</div></section>' +
      '<section aria-labelledby="s2"><h2 class="sec-title" id="s2"><span class="n" aria-hidden="true">2</span>把空格填上<span class="faint xs" style="font-weight:400">鼠标放到空格上，或者用 Tab 键移过去，会出现说明</span></h2>' +
      '<div class="panel"><div class="sentence" id="sentence">' + sentenceHtml() + '</div><div id="rule-err"></div>' +
      '<div class="meaning"><h3>这条规则的意思</h3><p id="meaning" aria-live="polite">' + esc(meaning(R)) + '</p></div></div></section>' +
      '<section aria-labelledby="s3"><h2 class="sec-title" id="s3"><span class="n" aria-hidden="true">3</span>用哪一只、哪段时间、多少钱</h2>' +
      '<div class="panel panel-b"><div class="setup">' +
      '<label class="field">买卖哪一只（也叫「标的」）<select name="series" id="f-series">' + seriesOptions() + '</select><small>列表来自数据页导入的表。指数不能直接买卖，所以不在这里。' + (GLOSS[s.kind] ? GLOSS[s.kind] : '') + '</small></label>' +
      '<div class="field"><span id="date-l">时间段</span><div class="date-row" role="group" aria-labelledby="date-l"><input type="date" name="from" aria-label="开始日期" value="' + R.from + '" min="' + s.dates[0] + '" max="' + s.dates[s.dates.length - 1] + '"><span class="faint">到</span><input type="date" name="to" aria-label="结束日期" value="' + R.to + '" min="' + s.dates[0] + '" max="' + s.dates[s.dates.length - 1] + '"></div>' +
      '<div class="chips"><button type="button" class="btn sm" data-range="all">全部</button><button type="button" class="btn sm" data-range="3">最近 3 年</button><button type="button" class="btn sm" data-range="1">最近 1 年</button></div><div id="date-err"></div></div>' +
      '<label class="field">本金<span class="unit-in"><input type="number" name="capital" min="1000" step="1000" value="' + R.capital + '" inputmode="numeric"> 元</span><span id="cap-note"></span>' + '</label>' +
      (fut ? '<div class="field"><span id="side-l">方向</span><div class="seg" role="group" aria-labelledby="side-l"><button type="button" data-side="long" aria-pressed="' + (R.side === 'long') + '">做多</button><button type="button" data-side="short" aria-pressed="' + (R.side === 'short') + '">做空</button></div></div>' + futBox : '') +
      '<div class="wide" id="fees"><h3 class="small" style="margin-bottom:6px">交易成本 <span class="faint xs" style="font-weight:400">每次买卖都要付。默认值是常见水平，可以改成自己账户的。</span></h3><div class="fees">' +
      '<label class="field">佣金率<span class="unit-in">万分之 <input type="number" name="rate" min="0" max="30" step="0.1" value="' + f.rate + '" inputmode="decimal"></span><small>交给券商的钱，按成交金额算。万分之 ' + f.rate + ' 就是 1 万元收 ' + f.rate + ' 元。</small></label>' +
      '<label class="field">最低佣金<span class="unit-in"><input type="number" name="min" min="0" max="50" step="1" value="' + f.min + '" inputmode="numeric"> 元</span><small>一次买卖再小，佣金也至少收这么多。</small></label>' +
      (kindFee.stamp ? '<div class="field">印花税<span class="unit-in" style="height:32px;color:var(--text)">' + stamp + '</span><small>按国家规定收，这里不能改。</small></div>' : '') + slipField +
      '</div></div></div></div></section></div>' +
      '<aside class="rail" aria-label="开始回测"><div class="panel"><div class="panel-h"><h2 class="grow">准备好了就开始</h2></div><div class="panel-b summary"><dl id="sum"></dl></div>' +
      '<div class="panel-b go" style="border-top:1px solid var(--border)"><button class="btn primary lg" type="button" id="go" title="快捷键 ' + MOD + ' + 回车">开始回测</button><p class="xs faint" id="go-hint">' + GO_HINT + '</p></div></div>' +
      '<div class="to-code"><button class="btn" type="button" id="to-py"' + (fut ? ' disabled' : '') + '>' + ic('code') + '变成 Python 代码</button><p class="xs faint">' + (fut ? '股指期货的 Python 写法，这一版还不支持。' : '把这条填空规则变成代码，跑出来的结果一样。可以接着改，从这里学起。') + '</p></div>' +
      '<p class="xs faint" style="padding:0 4px">回测只用过去的数据，算的是「当时如果这样做会怎样」。</p></aside></div>';
    $('#content').innerHTML = content;
    updateSummary(); validateRule(false);
    bindRules();
  }
  function sentenceHtml() {
    const R = S.rule, p = R.params[R.template];
    return parts(R).map((x) => {
      if (typeof x === 'string') return '<span>' + esc(x) + '</span>';
      const id = 'b-' + x.k, tid = 'tip-' + x.k;
      const ctl = x.opts
        ? '<select id="' + id + '" name="' + x.k + '" data-k="' + x.k + '" aria-describedby="' + tid + '" aria-label="' + esc(x.tip.split('：')[0].replace(/[「」]/g, '')) + '">' + x.opts.map((o) => '<option value="' + o[0] + '"' + (p[x.k] === o[0] ? ' selected' : '') + '>' + o[1] + '</option>').join('') + '</select>'
        : '<input id="' + id + '" name="' + x.k + '" type="number" inputmode="numeric" data-k="' + x.k + '" value="' + p[x.k] + '" min="' + x.min + '" max="' + x.max + '" step="1" style="--ch:' + String(p[x.k]).length + '" aria-describedby="' + tid + '" aria-label="' + esc(x.tip.split(/[：。，]/)[0]) + '">';
      return '<span class="blank">' + ctl + (x.unit ? '<span>' + x.unit + '</span>' : '') + '<span class="tip" role="tooltip" id="' + tid + '">' + esc(x.tip) + '</span></span>';
    }).join('');
  }
  // 本金、网格每份、定投每次的钱够不够 1 手。不够就写明要多少，也不让开跑
  function moneyIssue(R) {
    const s = DATA.byName[R.series], p = R.params[R.template], i = s.dates.indexOf(R.from);
    if (i < 0) return null;
    const lot = ZS.lotCost(s, i), step = isFut(s) ? 100000 : 1000;
    const up = (v) => Math.ceil(v * 1.01 / step) * step;
    if (R.template === 'grid' && R.capital / p.max < lot) {
      const need = up(lot * p.max);
      return { cap: need, msg: '本金分成 ' + p.max + ' 份，每份约 ' + yuan(R.capital / p.max) + '，不够 1 手（约 ' + yuan(lot) + '）。本金需要约 ' + yuan(need) + '，或者把份数改少。' };
    }
    if (R.template === 'dca' && p.money < lot) {
      const need = up(lot);
      return { money: need, msg: '每次买 ' + yuan(p.money) + '，不够 1 手（约 ' + yuan(lot) + '）。每次需要约 ' + yuan(need) + '。' };
    }
    if (R.capital < lot) return { cap: up(lot), msg: '1 手约需 ' + yuan(lot) + '，请把本金调到 ' + yuan(up(lot)) + '以上。' };
    return null;
  }
  function validateRule(focus) {
    const R = S.rule, t = ZS.TEMPLATES[R.template], p = R.params[R.template];
    let err = null;
    parts(R).forEach((x) => { if (typeof x === 'object' && !x.opts && !err) { const v = p[x.k]; if (!Number.isFinite(v) || v < x.min || v > x.max) err = { field: x.k, msg: '这个空格要填 ' + x.min + ' 到 ' + nf.format(x.max) + ' 之间的整数。' }; } });
    if (!err) err = t.validate(p);
    $$('#sentence input').forEach((i) => i.removeAttribute('aria-invalid'));
    const box = $('#rule-err');
    if (err) {
      const el = $('#b-' + err.field); el && el.setAttribute('aria-invalid', 'true');
      box.innerHTML = '<p class="err" role="alert">' + ic('alert') + '<span>' + esc(err.msg) + '</span></p>';
      if (focus && el) el.focus();
    } else box.innerHTML = '';
    const mi = err ? null : moneyIssue(R);
    const fix = mi && (mi.cap ? '<button type="button" class="btn link" data-cap="' + mi.cap + '">本金改成 ' + yuan(mi.cap) + '</button>' : '<button type="button" class="btn link" data-money="' + mi.money + '">每次改成 ' + yuan(mi.money) + '</button>');
    if (mi) box.innerHTML = '<p class="err" role="alert" id="cap-err">' + ic('alert') + '<span>' + mi.msg + ' ' + fix + '</span></p>';
    const capIn = $('input[name="capital"]');
    if (mi && mi.cap) { capIn.setAttribute('aria-invalid', 'true'); capIn.setAttribute('aria-describedby', 'cap-err'); } else { capIn.removeAttribute('aria-invalid'); capIn.removeAttribute('aria-describedby'); }
    $('#cap-note').innerHTML = mi && mi.cap ? '<span class="err" style="margin:4px 0 0">' + ic('alert') + '<span>不够 1 手。' + fix + '</span></span>' : '<small>开始时手里有多少钱。' + (isFut(DATA.byName[R.series]) ? '期指每次开 1 手，合约价值不超过本金。' : '') + '</small>';
    $('#go').disabled = !!mi;
    $('#go-hint').innerHTML = mi ? '钱不够 1 手，现在跑会一笔都不成交。先按左边的提示改一下。' : GO_HINT;
    const dateErr = !(R.from < R.to) ? '开始日期要早于结束日期。' : null;
    $('#date-err').innerHTML = dateErr ? '<p class="err" role="alert" style="margin:6px 0 0">' + ic('alert') + '<span>' + dateErr + '</span></p>' : '';
    $$('.date-row input').forEach((i) => (dateErr ? i.setAttribute('aria-invalid', 'true') : i.removeAttribute('aria-invalid')));
    if (focus && !err && dateErr) $('input[name="from"]').focus();
    return !err && !mi && !dateErr;
  }
  function updateSummary() {
    const R = S.rule, s = DATA.byName[R.series];
    const a = s.dates.indexOf(R.from), b = s.dates.indexOf(R.to);
    const n = b - a + 1;
    $('#sum').innerHTML = '<dt>模板</dt><dd>' + ZS.TEMPLATES[R.template].name + '</dd><dt>标的</dt><dd>' + esc(R.series) + (isFut(s) ? '，' + (R.side === 'short' ? '做空' : '做多') : '') + '</dd>' +
      '<dt>时间段</dt><dd class="num">' + R.from + '<br>到 ' + R.to + '</dd><dt>交易日</dt><dd class="num">' + (n > 0 ? nf.format(n) + ' 天，约 ' + (n / 244).toFixed(1) + ' 年' : '—') + '</dd>' +
      '<dt>本金</dt><dd class="num">' + nf.format(R.capital) + ' 元</dd>' +
      '<dt>交易成本</dt><dd><button type="button" class="btn link" data-goto="fees">' + (isFut(s) ? '万分之 ' + R.fees.rate + '，滑点 ' + R.fees.ticks + ' 跳' : '万分之 ' + R.fees.rate + '，最低 ' + R.fees.min + ' 元，滑点 ' + R.fees.slip + '%') + '</button></dd>';
    $('#meaning').textContent = meaning(R);
  }
  function snapDate(s, d, after) {
    if (s.dates.includes(d)) return d;
    const i = s.dates.findIndex((x) => x > d);
    if (i < 0) return s.dates[s.dates.length - 1];
    return after ? s.dates[i] : s.dates[Math.max(0, i - 1)];
  }
  function bindRules() {
    const c = $('#content'), R = S.rule;
    c.onclick = (e) => {
      const b = e.target.closest('button'); if (!b) return;
      if (b.dataset.tpl) { R.template = b.dataset.tpl; renderRules(); $('[data-tpl="' + R.template + '"]').focus(); return; }
      if (b.dataset.side) { R.side = b.dataset.side; renderRules(); $('[data-side="' + R.side + '"]').focus(); return; }
      if (b.dataset.money) { R.params.dca.money = +b.dataset.money; if (R.capital < R.params.dca.money) R.capital = R.params.dca.money; renderRules(); $('#b-money').focus(); return; }
      if (b.dataset.cap) { R.capital = +b.dataset.cap; renderRules(); $('input[name="capital"]').focus(); return; }
      if (b.dataset.range) {
        const s = DATA.byName[R.series], last = s.dates[s.dates.length - 1];
        R.to = last;
        if (b.dataset.range === 'all') R.from = s.dates[0];
        else { const y = +last.slice(0, 4) - +b.dataset.range; R.from = snapDate(s, y + last.slice(4), true); }
        renderRules(); return;
      }
      if (b.dataset.goto) { const el = document.getElementById(b.dataset.goto); el.scrollIntoView({ block: 'center' }); el.querySelector('input').focus({ preventScroll: true }); return; }
      if (b.id === 'to-py') { toPython(); return; }
      if (b.id === 'go') runBacktest(b);
    };
    // 模板卡片：方向键切换（单选组）
    $('.tpls').addEventListener('keydown', (e) => {
      const keys = TPL_ORDER, i = keys.indexOf(R.template);
      const d = { ArrowRight: 1, ArrowDown: 5, ArrowLeft: -1, ArrowUp: -5 }[e.key];
      if (!d) return;
      e.preventDefault();
      R.template = keys[(i + d + keys.length) % keys.length]; renderRules(); $('[data-tpl="' + R.template + '"]').focus();
    });
    $('#sentence').addEventListener('keydown', (e) => { if (e.key === 'Escape') { const b = e.target.closest('.blank'); b && b.classList.add('tip-off'); } });
    $('#sentence').addEventListener('focusout', (e) => { const b = e.target.closest('.blank'); b && b.classList.remove('tip-off'); });
    $('#sentence').addEventListener('mouseleave', () => $$('.blank.tip-off').forEach((b) => b.classList.remove('tip-off')));
    c.oninput = (e) => {
      const t = e.target;
      if (t.dataset.k) {
        const p = R.params[R.template];
        p[t.dataset.k] = t.tagName === 'SELECT' ? t.value : t.value === '' ? NaN : Math.round(+t.value);
        if (t.tagName === 'INPUT') t.style.setProperty('--ch', Math.max(1, t.value.length));
        validateRule(false); updateSummary(); return;
      }
      if (t.name === 'capital') { R.capital = +t.value || 0; validateRule(false); updateSummary(); return; }
      if (['rate', 'min', 'slip', 'ticks'].includes(t.name)) { R.fees[t.name] = +t.value || 0; updateSummary(); return; }
    };
    c.onchange = (e) => {
      const t = e.target;
      if (t.name === 'series') {
        const s = DATA.byName[t.value]; if (isFut(s) !== isFut(DATA.byName[R.series])) R.capital = isFut(s) ? 2000000 : 10000; R.series = t.value; R.fees = feeInputs(s);
        R.from = snapDate(s, R.from < s.dates[0] ? s.dates[0] : R.from, true); R.to = snapDate(s, R.to > s.dates[s.dates.length - 1] ? s.dates[s.dates.length - 1] : R.to, false);
        if (ZS.TEMPLATES[R.template].longOnly && isFut(s)) R.side = 'long';
        renderRules(); $('#f-series').focus(); return;
      }
      if (t.name === 'from' || t.name === 'to') { const s = DATA.byName[R.series]; R[t.name] = snapDate(s, t.value, t.name === 'from'); renderRules(); $('input[name="' + t.name + '"]').focus(); return; }
    };
  }
  function runBacktest(btn) {
    if (!validateRule(true)) return;
    btn.disabled = true; btn.textContent = '正在回测…'; $('#go-hint').textContent = '正在用过去的数据一天一天地算…';
    setTimeout(() => {
      S.result = compute(S.rule); S.sel = null; S.demo = false;
      location.hash = '#/results';
    }, 350);
  }
  function needData(where) {
    head(NAMES[route()], '这一步要用到数据。', '');
    $('#content').innerHTML = '<div class="panel cmp-empty"><p style="font-size:16px;color:var(--text)">还没有数据，' + where + '这一步没法开始。</p><p style="margin:8px 0 16px">先去数据页放一份数据进来。第一次用，点「先看一个现成例子」就行。</p><a class="btn primary" href="#/data">去数据页</a></div>';
  }

  // ---------- 2 搭规则：写 Python ----------
  const PY = window.ZSPY;
  const lowMem = params.get('state') === 'pymem'; // 内存不够的示意
  function modeTabs() {
    const t = (k, name, sub) => '<button type="button" role="tab" id="mode-' + k + '" data-mode="' + k + '" aria-selected="' + (S.mode === k) + '" aria-controls="mode-body" tabindex="' + (S.mode === k ? 0 : -1) + '"><b>' + name + '</b><span>' + sub + '</span></button>';
    return '<div class="mode-tabs" role="tablist" aria-label="用哪种方式搭规则">' + t('fill', '填空', '不用写代码') + t('py', '写 Python', '会一点代码，想自己写规则') + '</div>';
  }
  function pyDoc(k) {
    const x = PY.EXAMPLES[k], all = DATA.byName['示例股票 A'].dates;
    const src = x.src || PY.fromRule('均线交叉', '示例股票 A', 'maCross', ZS.TEMPLATES.maCross.defaults).replace('由填空规则变成的代码，可以直接改', '一只股票，短均线穿过长均线时买卖');
    return { ex: k, name: x.name, src, base: src, capital: x.capital, codes: x.codes, from: all[0], to: all[all.length - 1], issues: [], log: [], run: null, done: null, onlyBad: false, outside: false };
  }
  function toPython() {
    if (!validateRule(true)) return;
    const R = S.rule, old = S.py;
    const src = PY.fromRule(ZS.TEMPLATES[R.template].name, R.series, R.template, R.params[R.template]);
    stopPy();
    S.py = Object.assign(pyDoc('ma'), { ex: null, name: ZS.TEMPLATES[R.template].name, src, base: src, capital: R.capital, from: R.from, to: R.to, rule: JSON.parse(JSON.stringify(R)) });
    S.mode = 'py'; render(); $('#content').scrollTop = 0; $('#code').focus({ preventScroll: true });
    toast('已经变成代码。', old && old.src !== old.base ? { label: '换回刚才的代码', run: () => { stopPy(); S.py = old; render(); } } : null);
  }
  function swapPy(next) {
    const old = S.py; stopPy(); S.py = next; render(); $('#code').focus({ preventScroll: true });
    if (old.src !== old.base) toast('已换成「' + esc(next.name) + '」。', { label: '换回刚才的代码', run: () => { stopPy(); S.py = old; render(); } });
  }
  function renderPy() {
    const D = S.py;
    head('搭规则', '用 Python 写规则。写法和常见的回测平台一样，常用函数的名字也一样。', '');
    const exs = Object.keys(PY.EXAMPLES).map((k) => { const x = PY.EXAMPLES[k]; return '<button type="button" class="ex" data-ex="' + k + '" aria-pressed="' + (D.ex === k) + '"><b>' + x.name + '</b><span>' + x.blurb + '</span></button>'; }).join('');
    $('#content').innerHTML = modeTabs() + '<div class="rules-grid py" id="mode-body" role="tabpanel" aria-labelledby="mode-py"><div class="col">' +
      '<section class="exs" aria-labelledby="ex-h"><h2 id="ex-h">从例子开始</h2><div class="ex-row">' + exs + '</div></section>' +
      '<section class="panel ed" aria-labelledby="ed-h"><div class="panel-h"><h2 class="grow" id="ed-h">' + esc(D.name) + ' <span class="hint" id="ed-state"></span></h2>' +
      '<button class="btn sm ghost" type="button" id="py-funcs">' + ic('info') + '能用的函数</button><button class="btn sm" type="button" id="py-open">' + ic('file') + '打开文件</button><button class="btn sm" type="button" id="py-save">' + ic('save') + '存成文件</button></div>' +
      '<div class="ed-scroll" id="ed-scroll"><div class="ed-body"><div class="gutter" id="gutter" aria-hidden="true"></div><div class="ed-code"><pre id="paint" aria-hidden="true"></pre>' +
      '<textarea id="code" name="code" wrap="off" spellcheck="false" autocapitalize="off" autocomplete="off" autocorrect="off" aria-label="Python 代码" aria-describedby="ed-tip"></textarea></div></div></div>' +
      '<p class="ed-tip" id="ed-tip">Tab 键往右缩进。想用 Tab 键离开这里，先按 <kbd>Esc</kbd>。</p><div id="issues" aria-live="polite"></div></section>' +
      '<section class="panel logs" aria-labelledby="log-h"><div class="panel-h"><h2 class="grow" id="log-h">日志</h2><label class="check small"><input type="checkbox" id="log-bad" name="log-bad"' + (D.onlyBad ? ' checked' : '') + '> 只看提醒和出错</label></div><div class="log-b" id="logs" tabindex="0" role="log" aria-label="运行日志"></div></section>' +
      '</div><aside class="rail" aria-label="开始回测"><div class="panel"><div class="panel-h"><h2 class="grow">这次怎么跑</h2></div><div class="panel-b py-set">' +
      '<div class="field"><label for="py-from">时间段</label><div class="two"><input type="date" id="py-from" name="py-from" aria-label="开始日期" value="' + D.from + '"><span class="faint">到</span><input type="date" name="py-to" aria-label="结束日期" value="' + D.to + '"></div><span id="py-date"></span>' + (lowMem && D.codes > 100 ? '<small class="mem">这台电脑现在只剩 0.9 GB 内存，跑全部时间要约 1.0 GB，所以先选了最近 3 年。关掉一些软件后，可以把日期改长。</small>' : '') + '</div>' +
      '<label class="field">本金<span class="unit-in"><input type="number" name="py-cap" min="1000" step="1000" value="' + D.capital + '" inputmode="numeric"> 元</span></label>' +
      '<dl id="py-sum"></dl></div><div class="panel-b go" style="border-top:1px solid var(--border)" id="py-go"></div></div><div id="py-params"></div></aside></div>';
    $('#code').value = D.src;
    paintPy(); drawIssues(); drawLogs(); drawGo(); bindPy();
  }
  function paintPy() {
    const D = S.py, bad = new Set(D.issues.map((x) => x.n)), ls = D.src.split('\n');
    $('#paint').innerHTML = ls.map((l, i) => '<div' + (bad.has(i + 1) ? ' class="bad"' : '') + '>' + (PY.paint(l) || ' ') + '</div>').join('');
    $('#gutter').innerHTML = ls.map((l, i) => '<div' + (bad.has(i + 1) ? ' class="bad"' : '') + '>' + (i + 1) + '</div>').join('');
    $('#ed-state').textContent = D.src === D.base ? '' : '改过';
    D.codes = /get_all_securities/.test(D.src) ? 5000 : D.codes > 100 ? 4 : D.codes;
    const cost = ls.findIndex((l) => /^\s*set_(order_cost|slippage)\(/.test(l)) + 1;
    $('#py-sum').innerHTML = '<dt>数据</dt><dd>' + (D.codes > 100 ? 'A股日线，全部股票' : 'A股日线') + '</dd><dt>交易成本</dt><dd>' + (cost ? '用脚本第 ' + cost + ' 行写的' : '用软件默认的') + '</dd>' +
      '<dt>内存</dt><dd class="num">' + '约要 ' + (D.codes > 100 ? (lowMem ? '0.7' : '1.0') : '0.1') + ' GB，还剩 ' + (lowMem ? '0.9' : '6.2') + ' GB' + '</dd>';
    const ps = PY.paramsOf(D.src);
    $('#py-params').innerHTML = '<div class="to-code"><h3 class="small">体检会改的数字</h3>' + (ps.length ? '<ul class="ps">' + ps.map((p) => '<li><code>' + p.k + ' = ' + p.v + '</code><span>' + esc(p.note) + '</span></li>').join('') + '</ul>' : '<p class="xs muted">没找到。想做「参数改一点点」这项体检，请在脚本开头写成 <code>DAYS = 20</code> 这样，名字用大写字母。</p>') + '</div>';
  }
  function drawIssues() {
    const D = S.py;
    $('#issues').innerHTML = !D.issues.length ? '' : '<div class="issues" role="alert"><h3>' + (D.issues[0].live ? '运行到一半出错了，已经停下' : '有 ' + D.issues.length + ' 处要先改，还没有开始跑') + '</h3><ul>' + D.issues.map((x) =>
      '<li>' + ic('alert') + '<div><button type="button" class="btn link" data-line="' + x.n + '">第 ' + x.n + ' 行</button>' + (x.live ? '：' : '') + esc(x.msg) +
      (x.time ? '<div class="fix"><button type="button" class="btn sm" data-930="' + x.n + '">改成 09:30 再跑</button><button type="button" class="btn sm" data-min="1">导入 1 分钟线</button><span class="xs">09:30 按开盘价成交，结果会和 ' + x.time + ' 不一样。</span></div>' : '') + '</div></li>').join('') + '</ul></div>';
  }
  function drawLogs() {
    const D = S.py, box = $('#logs'); if (!box) return;
    const ls = D.log.filter((x) => !D.onlyBad || x.k !== 'info');
    const end = box.scrollHeight - box.scrollTop - box.clientHeight < 30;
    box.innerHTML = ls.length ? ls.map((x) => '<div class="' + x.k + '"><span class="num">' + x.t + '</span><span>' + (x.k === 'warn' ? '提醒：' : x.k === 'error' ? '出错：' : '') + esc(x.m) + '</span></div>').join('') :
      '<p class="faint small">' + (D.log.length ? '没有提醒，也没有出错。' : '还没有运行。脚本里的 log.info 和 print 会写在这里，没买到、没卖出的原因也会写在这里。') + '</p>';
    if (end) box.scrollTop = box.scrollHeight;
  }
  function drawGo() {
    const D = S.py, el = $('#py-go'); if (!el) return;
    if (D.run) {
      el.innerHTML = '<div class="prog"><div class="prog-t"><b class="num">' + Math.floor(D.run.pct) + '%</b><span class="num">' + D.run.day + '</span></div><progress max="100" value="' + D.run.pct + '" aria-label="回测进度"></progress></div>' +
        '<button class="btn lg" type="button" id="py-stop">' + ic('stop') + '停止</button><p class="xs faint">可以先去看别的页面，这里会接着跑。</p>';
    } else if (D.outside) {
      el.innerHTML = '<div class="warnbox"><b>先看懂这段代码再运行</b><p>这是从文件打开的。代码能读写你电脑上的文件。不是自己写的，先从头看一遍。</p></div><button class="btn lg" type="button" id="py-trust">我看过了，可以运行</button>';
    } else {
      el.innerHTML = '<button class="btn primary lg" type="button" id="go">' + (D.stopped ? '从头再跑' : '开始回测') + '</button><p class="xs faint" aria-live="polite">' +
        (D.done || (D.codes > 100 ? '大约 5 秒。' : '大约 1 秒。') + '先检查代码，再开始跑。也可以按 <kbd>' + MOD + '</kbd> + <kbd>回车</kbd>。') + '</p>';
    }
  }
  function goLine(n) {
    const c = $('#code'), ls = S.py.src.split('\n'), at = ls.slice(0, n - 1).join('\n').length + (n > 1 ? 1 : 0);
    c.focus({ preventScroll: true }); c.setSelectionRange(at, at + ls[n - 1].length);
    const box = $('#ed-scroll'); box.scrollTop = (n - 1) * 20 - box.clientHeight / 2; box.scrollLeft = 0;
  }
  function runPy() {
    const D = S.py; if (D.run || D.outside) return;
    D.issues = PY.check(D.src); D.done = null; D.stopped = false;
    if (!(D.from < D.to)) { $('#py-date').innerHTML = '<span class="err" role="alert" style="margin:4px 0 0">开始日期要早于结束日期。</span>'; $('#py-from').focus(); return; }
    D.log = []; paintPy(); drawIssues(); drawLogs(); drawGo();
    if (D.issues.length) { goLine(D.issues[0].n); return; }
    const days = DATA.byName['示例股票 A'].dates.filter((d) => d >= D.from && d <= D.to);
    const nameErr = D.src.split('\n').findIndex((l) => /\/ base\b/.test(l)) + 1;
    const step = Math.max(4, Math.round(days.length / (D.codes > 100 ? 40 : D.rule || D.ex === 'ma' ? 8 : 20)));
    let i = 0, seen = '';
    D.run = { pct: 0, day: days[0] };
    drawGo(); $('#py-stop').focus({ preventScroll: true });
    D.timer = setInterval(() => {
      for (const to = Math.min(days.length, i + step); i < to; i++) {
        const d = days[i], m = d.slice(0, 7);
        if (nameErr && i > 21) {
          D.issues = [{ n: nameErr, live: true, msg: 'base 这个名字没有定义过。' }]; D.log.push({ t: d + ' 09:30', k: 'error', m: '第 ' + nameErr + ' 行，base 这个名字没有定义过。' });
          stopPy(); D.stopped = true; if (route() === 'rules' && S.mode === 'py') { paintPy(); drawIssues(); drawLogs(); drawGo(); goLine(nameErr); } else toast('脚本运行出错，已经停下。'); renderNav(); return;
        }
        if (m !== seen && D.codes > 1 && !nameErr) {
          seen = m; const k = D.log.length;
          if (k % 5 === 3) D.log.push({ t: d + ' 09:30', k: 'warn', m: '示例股票 ' + 'ABC'[k % 3] + ' 开盘涨停，没买到。' });
          D.log.push({ t: d + ' 09:30', k: 'info', m: D.codes > 100 ? '换仓完成，手里有 ' + (20 - (k % 5 === 3 ? 1 : 0)) + ' 只' : '换仓完成，每只约 ' + nf.format(Math.round(D.capital / 4)) + ' 元' });
        }
      }
      D.run.pct = i / days.length * 100; D.run.day = days[Math.min(i, days.length - 1)];
      if (i >= days.length) finishPy(); else { drawGo(); const st = $('#py-stop'); if (st && document.activeElement === document.body) st.focus({ preventScroll: true }); }
      drawLogs(); renderNav();
    }, 120);
  }
  function stopPy() { const D = S.py; if (D && D.run) { clearInterval(D.timer); D.run = null; } }
  function finishPy() {
    const D = S.py; stopPy();
    if (D.src === D.base && (D.rule || D.ex === 'ma')) { // 没改过的填空代码：和填空是同一个结果
      const r = Object.assign(D.rule || defaultRule(), { capital: D.capital });
      const s = DATA.byName[r.series]; r.from = snapDate(s, D.from, true); r.to = snapDate(s, D.to, false);
      S.result = compute(r); S.sel = null; S.demo = false;
      S.result.res.trades.forEach((t) => D.log.push({ t: s.dates[t.i] + ' 09:30', k: 'info', m: (t.side === 'buy' ? '买入 ' : '卖出 ') + r.series + ' ' + nf.format(t.q) + ' 股，成交价 ' + pxFmt(s, t.px) }));
      if (route() === 'rules' && S.mode === 'py') location.hash = '#/results'; else toast('回测跑完了。', { label: '看结果', run: () => (location.hash = '#/results') });
      return;
    }
    D.done = '跑完了。正式版会自动打开「看结果」；多只股票的结果页是另一个例子：<a class="btn link xs" href="?state=multi#/results">去看</a>。';
    if (route() === 'rules' && S.mode === 'py') drawGo(); else toast('回测跑完了。');
  }
  function bindPy() {
    const D = S.py, c = $('#content'), code = $('#code');
    c.onchange = (e) => {
      const n = e.target.name;
      if (n === 'log-bad') { D.onlyBad = e.target.checked; drawLogs(); }
      if (n === 'py-from' || n === 'py-to') { D[n.slice(3)] = e.target.value; $('#py-date').innerHTML = ''; }
    };
    c.oninput = (e) => {
      if (e.target === code) { D.src = code.value; D.issues = []; paintPy(); drawIssues(); }
      if (e.target.name === 'py-cap') D.capital = +e.target.value || 0;
    };
    let leave = false;
    code.onkeydown = (e) => {
      if (e.key === 'Escape') { leave = true; return; }
      if (e.key === 'Tab' && !leave && !e.metaKey && !e.ctrlKey) {
        e.preventDefault();
        if (!e.shiftKey) { document.execCommand('insertText', false, '    '); return; }
        const at = code.value.lastIndexOf('\n', code.selectionStart - 1) + 1, sp = /^ {1,4}/.exec(code.value.slice(at));
        if (sp) { const p = code.selectionStart; code.setSelectionRange(at, at + sp[0].length); document.execCommand('delete'); const q = Math.max(at, p - sp[0].length); code.setSelectionRange(q, q); }
        return;
      }
      if (e.key === 'Enter' && !e.metaKey && !e.ctrlKey && !e.isComposing) {
        const line = code.value.slice(code.value.lastIndexOf('\n', code.selectionStart - 1) + 1, code.selectionStart);
        e.preventDefault(); document.execCommand('insertText', false, '\n' + /^ */.exec(line)[0] + (/:\s*(#.*)?$/.test(line) ? '    ' : ''));
      }
      if (e.key !== 'Shift') leave = false;
    };
    c.onclick = (e) => {
      const b = e.target.closest('button'); if (!b) return;
      if (b.dataset.ex) { swapPy(pyDoc(b.dataset.ex)); return; }
      if (b.dataset.line) { goLine(+b.dataset.line); return; }
      if (b.dataset['930']) { const ls = D.src.split('\n'), i = +b.dataset['930'] - 1; ls[i] = ls[i].replace(/(['"])\d{1,2}:\d{2}\1/, '$1' + '09:30' + '$1'); D.src = ls.join('\n'); code.value = D.src; if (D.outside) { D.issues = PY.check(D.src); paintPy(); drawIssues(); } else runPy(); return; }
      if (b.dataset.min) { openMinutes(); return; }
      if (b.id === 'go') runPy();
      if (b.id === 'py-stop') { D.log.push({ t: D.run.day + ' 09:30', k: 'warn', m: '你点了停止，跑到这一天为止。' }); stopPy(); D.stopped = true; D.done = '已停止，没有生成结果。'; drawGo(); drawLogs(); renderNav(); $('#go').focus(); }
      if (b.id === 'py-trust') { D.outside = false; drawGo(); $('#go').focus(); }
      if (b.id === 'py-open') $('#py-in').click();
      if (b.id === 'py-save') { const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([D.src], { type: 'text/x-python' })); a.download = D.name.replace(/\.py$/, '') + '.py'; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 1000); }
      if (b.id === 'py-funcs') {
        const names = (o) => Object.keys(o).map((k) => '<code>' + k + '</code> ' + o[k]).join('，');
        $('#funcs-b').innerHTML = '<p class="small muted">函数名和常见的回测平台一样。股票代码写 600000.SH 或 600000.XSHG 都认。</p>' + PY.OK.map((g) => '<h3>' + g[0] + '</h3><dl class="fn">' + g[1].map((f) => '<dt><code>' + esc(f[0]) + '</code></dt><dd>' + f[1] + '</dd>').join('') + '</dl>').join('') +
          '<h3>用不了的</h3><p class="small muted">没有这项数据：' + names(PY.NO) + '。</p><p class="small muted">这一版还不支持：' + names(PY.NOT_YET) + '。</p>';
        $('#dlg-funcs').showModal();
      }
    };
  }
  $('#py-in').addEventListener('change', (e) => {
    const f = e.target.files[0]; e.target.value = ''; if (!f) return;
    f.text().then((t) => { const d = Object.assign(pyDoc('equal'), { ex: null, name: f.name, src: t.replace(/\r\n?/g, '\n').replace(/\t/g, '    '), outside: true }); d.base = d.src; swapPy(d); });
  });
  document.addEventListener('click', (e) => { const b = e.target.closest('[data-mode]'); if (b && b.dataset.mode !== S.mode) { S.mode = b.dataset.mode; render(); $('#mode-' + S.mode).focus(); } });
  document.addEventListener('keydown', (e) => { if (e.target.dataset && e.target.dataset.mode && /^Arrow(Left|Right)$/.test(e.key)) { e.preventDefault(); $('#mode-' + (S.mode === 'py' ? 'fill' : 'py')).click(); } });

  // ---------- 图表 ----------
  function nice(lo, hi, n) {
    const span = hi - lo || 1, raw = span / n, mag = Math.pow(10, Math.floor(Math.log10(raw)));
    const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((x) => x >= raw);
    const a = Math.floor(lo / step) * step, b = Math.ceil(hi / step) * step;
    const ticks = []; for (let v = a; v <= b + step / 2; v += step) ticks.push(+v.toFixed(6));
    return { a, b, ticks };
  }
  // 通用折线图。series: [{vals, color, dash, label, w}]，dates 与 vals 对齐
  // o.candles：画 K 线；o.xl(日期, 上一个日期)：自己决定横轴写什么
  function lineChart(o) {
    const W = o.w, H = o.h, L = o.padL || 52, Rt = o.padR || 92, T = 10, B = 24;
    const n = o.dates.length;
    let lo = Infinity, hi = -Infinity;
    o.series.forEach((s) => s.vals.forEach((v) => { if (v != null) { lo = Math.min(lo, v); hi = Math.max(hi, v); } }));
    if (o.extra) o.extra.forEach((v) => { lo = Math.min(lo, v); hi = Math.max(hi, v); });
    const sc = nice(lo, hi, o.ticks || 4);
    const x = (i) => L + (n === 1 ? 0 : i / (n - 1)) * (W - L - Rt);
    const y = (v) => T + (sc.b - v) / (sc.b - sc.a) * (H - T - B);
    let g = '';
    sc.ticks.forEach((t) => { g += '<line class="grid-l" x1="' + L + '" x2="' + (W - Rt) + '" y1="' + y(t).toFixed(1) + '" y2="' + y(t).toFixed(1) + '"/><text x="' + (L - 6) + '" y="' + (y(t) + 4).toFixed(1) + '" text-anchor="end">' + o.yfmt(t) + '</text>'; });
    // x 轴：每年或每月一格
    let lastKey = '';
    const byMonth = n < 300;
    if (o.xl) {
      const ls = o.dates.map((d, i) => ({ x: x(i), t: o.xl(d, o.dates[i - 1]) })).filter((l) => l.t);
      ls.filter((l, k) => !ls[k + 1] || ls[k + 1].x - l.x > 44).forEach((l) => { g += '<line class="grid-l" x1="' + l.x.toFixed(1) + '" x2="' + l.x.toFixed(1) + '" y1="' + (H - B) + '" y2="' + (H - B + 4) + '"/><text x="' + (l.x + 2).toFixed(1) + '" y="' + (H - 6) + '">' + l.t + '</text>'; });
    } else o.dates.forEach((d, i) => {
      const k = byMonth ? d.slice(0, 7) : d.slice(0, 4);
      if (k !== lastKey) { lastKey = k; if (byMonth && +d.slice(5, 7) % 2 === 0) return; g += '<line class="grid-l" x1="' + x(i).toFixed(1) + '" x2="' + x(i).toFixed(1) + '" y1="' + (H - B) + '" y2="' + (H - B + 4) + '"/><text x="' + (x(i) + 2).toFixed(1) + '" y="' + (H - 6) + '">' + (byMonth ? +d.slice(5, 7) + ' 月' : d.slice(0, 4)) + '</text>'; }
    });
    g += '<line class="axis-l" x1="' + L + '" x2="' + (W - Rt) + '" y1="' + (H - B) + '" y2="' + (H - B) + '"/>';
    if (o.band) {
      const x0 = x(o.band.from), x1 = x(o.band.to);
      g += '<rect x="' + x0.toFixed(1) + '" y="' + T + '" width="' + Math.max(2, x1 - x0).toFixed(1) + '" height="' + (H - T - B) + '" fill="var(--band)"/>' +
        '<text x="' + ((x0 + x1) / 2).toFixed(1) + '" y="' + (T + 13) + '" text-anchor="middle" class="lbl-2 band-l">' + o.band.label + '</text>';
    }
    if (o.base != null) g += '<line x1="' + L + '" x2="' + (W - Rt) + '" y1="' + y(o.base).toFixed(1) + '" y2="' + y(o.base).toFixed(1) + '" stroke="var(--border-strong)" stroke-dasharray="1 3"/>';
    if (o.candles) {
      const bw = Math.max(1.2, Math.min(11, (W - L - Rt) / n * 0.68));
      o.candles.forEach((c, i) => {
        const cx = x(i).toFixed(1);
        if (c.susp) { g += '<line x1="' + (x(i) - bw / 2).toFixed(1) + '" x2="' + (x(i) + bw / 2).toFixed(1) + '" y1="' + y(c.c).toFixed(1) + '" y2="' + y(c.c).toFixed(1) + '" stroke="var(--text-3)"/>'; return; }
        const up = c.c >= c.o, col = up ? 'var(--up)' : 'var(--down)', t = y(Math.max(c.o, c.c)), h = Math.max(1, y(Math.min(c.o, c.c)) - t);
        g += '<line x1="' + cx + '" x2="' + cx + '" y1="' + y(c.h).toFixed(1) + '" y2="' + y(c.l).toFixed(1) + '" stroke="' + col + '"/><rect x="' + (x(i) - bw / 2).toFixed(1) + '" y="' + t.toFixed(1) + '" width="' + bw.toFixed(1) + '" height="' + h.toFixed(1) + '" fill="' + (up ? 'var(--surface)' : col) + '" stroke="' + col + '"/>';
      });
    }
    const ends = [];
    o.series.forEach((s) => {
      let d = '', pen = false;
      s.vals.forEach((v, i) => { if (v == null) { pen = false; return; } d += (pen ? 'L' : 'M') + x(i).toFixed(1) + ' ' + y(v).toFixed(1); pen = true; });
      g += '<path d="' + d + '" fill="none" stroke="' + s.color + '" stroke-width="' + (s.w || 2) + '" stroke-linejoin="round"' + (s.dash ? ' stroke-dasharray="' + s.dash + '"' : '') + '/>';
      if (s.label) { const lv = s.vals[s.vals.length - 1]; ends.push({ y: y(lv), s }); }
    });
    // 末端直接标注，避免重叠
    ends.sort((a, b) => a.y - b.y);
    for (let i = 1; i < ends.length; i++) if (ends[i].y - ends[i - 1].y < 30) ends[i].y = ends[i - 1].y + 30;
    ends.forEach((e) => { g += '<text x="' + (W - Rt + 8) + '" y="' + (e.y + 1).toFixed(1) + '" class="lbl-strong">' + e.s.label + '</text>' + (e.s.sub ? '<text x="' + (W - Rt + 8) + '" y="' + (e.y + 15).toFixed(1) + '" class="lbl-2">' + e.s.sub + '</text>' : ''); });
    g += '<line class="hair" id="' + o.id + '-hair" x1="0" x2="0" y1="' + T + '" y2="' + (H - B) + '" visibility="hidden"/>';
    return { svg: '<svg class="chart" id="' + o.id + '" viewBox="0 0 ' + W + ' ' + H + '" width="100%" role="img" aria-label="' + esc(o.label) + '" tabindex="0">' + g + '</svg>', x, y, L, Rt, W, H };
  }
  // 悬停 / 方向键：十字线 + 提示
  function attachHover(svgId, n, geo, info) {
    const svg = document.getElementById(svgId); if (!svg) return;
    const hair = document.getElementById(svgId + '-hair');
    const tip = document.createElement('div');
    tip.className = 'tip'; tip.setAttribute('role', 'status');
    tip.style.cssText = 'position:absolute;top:0;transform:none;';
    svg.parentElement.style.position = 'relative';
    svg.parentElement.appendChild(tip);
    let cur = n - 1;
    function show(i) {
      cur = Math.max(0, Math.min(n - 1, i));
      const px = geo.x(cur);
      hair.setAttribute('x1', px); hair.setAttribute('x2', px); hair.setAttribute('visibility', 'visible');
      tip.innerHTML = info(cur);
      const left = px / geo.W * 100;
      tip.style.left = left > 60 ? 'auto' : 'calc(' + left + '% + 10px)';
      tip.style.right = left > 60 ? 'calc(' + (100 - left) + '% + 10px)' : 'auto';
      tip.style.opacity = 1; tip.style.visibility = 'visible';
    }
    function hide() { hair.setAttribute('visibility', 'hidden'); tip.style.opacity = 0; tip.style.visibility = 'hidden'; }
    svg.addEventListener('mousemove', (e) => {
      const r = svg.getBoundingClientRect();
      const vx = (e.clientX - r.left) / r.width * geo.W;
      show(Math.round((vx - geo.L) / (geo.W - geo.L - geo.Rt) * (n - 1)));
    });
    svg.addEventListener('mouseleave', hide);
    svg.addEventListener('blur', hide);
    svg.addEventListener('focus', () => show(cur));
    svg.addEventListener('keydown', (e) => {
      const d = { ArrowRight: 1, ArrowLeft: -1, PageUp: -20, PageDown: 20 }[e.key];
      if (e.key === 'Home') { e.preventDefault(); show(0); } else if (e.key === 'End') { e.preventDefault(); show(n - 1); } else if (d) { e.preventDefault(); show(cur + d); }
    });
  }

  // ---------- 3 看结果 ----------
  const ST = { pass: ['通过', 'check'], fail: ['没通过', 'x'], na: ['不适用', 'minus'], few: ['样本不足', 'few'] };
  const stateChip = (k) => '<span class="state ' + k + '">' + ic(ST[k][1]) + ST[k][0] + '</span>';

  function renderResults() {
    if (!S.tables.length) { needData('看结果'); return; }
    if (!S.result) {
      head('看结果', '回测跑完后，结果会出现在这里。', '');
      $('#content').innerHTML = '<div class="panel cmp-empty"><p style="font-size:16px;color:var(--text)">还没跑过回测。</p><p style="margin:8px 0 16px">去搭规则，挑一个模板，点「开始回测」。</p><a class="btn primary" href="#/rules">去搭规则</a></div>';
      return;
    }
    if (S.result.multi) { renderMulti(); return; }
    S.one = null;
    const X = S.result, R = X.rule, s = X.cfg.series, res = X.res, bh = X.bh;
    const saved = S.records.some((r) => r.result === X);
    const sideWord = isFut(s) ? (R.side === 'short' ? '，做空' : '，做多') : '';
    head('看结果', esc(ruleShort(R)) + ' · ' + esc(s.name) + sideWord + ' · ' + R.from + ' 到 ' + R.to + ' · 本金 ' + nf.format(R.capital) + ' 元',
      '<a class="btn" href="#/rules">' + ic('back') + '改规则</a>' +
      (saved ? '<a class="btn" href="#/records">' + ic('check') + '已存，去我的记录</a>' : '<button class="btn' + (S.demo ? '' : ' primary') + '" type="button" id="save" title="快捷键 ' + MOD + ' + S">' + ic('save') + '存到我的记录</button>'));
    const buys = res.trades.filter((t) => t.side === 'buy').length, sells = res.trades.length - buys;
    const dd = res.dd ? '最多从高点回落 ' + pct(res.dd) + '，发生在 ' + ym(s.dates[res.ddFrom]) + ' 到 ' + ym(s.dates[res.ddTo]) + '。' : '一直没有从高点回落过。';
    const figs =
      fig('总收益', pct(res.ret, true), '<span class="nw">' + nf.format(R.capital) + ' 元</span>最后变成 <span class="nw">' + nf.format(res.final) + ' 元</span>' + (res.holdingAtEnd ? '（最后一天还拿着，按收盘价算）' : '') + '。') +
      fig('一直拿着不动', pct(bh.ret, true), isFut(s) ? '同样 1 手，第一天开盘做多，一直拿到最后。' : '同样的本金，第一天开盘买入，一直拿到最后。') +
      fig('平均每年', s.minute ? '—' : pct(res.annual, true), s.minute ? '只有 5 个交易日，太短，不折算成每年。' : '也叫「年化」：如果每年都按同样的速度涨跌，平均一年是这么多。') +
      fig('最多从高点回落', pct(res.dd), res.dd ? '从最高的 <span class="nw">' + nf.format(res.equity[res.ddFrom - res.from]) + ' 元</span>跌到 <span class="nw">' + nf.format(res.equity[res.ddTo - res.from]) + ' 元</span>，发生在 <span class="nw">' + ym(s.dates[res.ddFrom]) + ' 到 ' + ym(s.dates[res.ddTo]) + '</span>。' : dd) +
      fig('买卖次数', res.trades.length + '<small>次</small>', (isFut(s) ? '开仓 ' + buys + ' 次，平仓 ' : '买 ' + buys + ' 次，卖 ') + sells + ' 次，配成 ' + res.completed + ' 笔完整买卖。') +
      fig('交易成本', nf.format(res.fees + X.slip) + '<small>元</small>', feeWord(s) + ' <span class="nw">' + nf.format(res.fees) + ' 元</span>，滑点约 <span class="nw">' + nf.format(X.slip) + ' 元</span>。');
    const eq = lineChart({ id: 'eq', w: 720, h: 300, dates: s.dates.slice(res.from, res.to + 1), label: '资金变化：这条规则和一直拿着不动（示例）',
      series: [
        { vals: bh.equity, color: 'var(--series-ref)', dash: '5 4', w: 1.75, label: '一直拿着', sub: pct(bh.ret, true) },
        { vals: res.equity, color: 'var(--series-1)', w: 2, label: '这条规则', sub: pct(res.ret, true) },
      ],
      xl: s.minute ? (d, p) => (p && p.slice(0, 10) === d.slice(0, 10) ? '' : d.slice(5, 10)) : null,
      base: R.capital,
      band: res.dd > 0.02 ? { from: res.ddFrom - res.from, to: res.ddTo - res.from, label: '最多回落 ' + pct(res.dd) } : null,
      yfmt: (v) => (v >= 10000 ? (v / 10000).toFixed(v % 10000 ? 1 : 0) + ' 万' : nf.format(v)) });
    const H = X.hc;
    const hItems = H.items.map((c) =>
      '<li class="h-item"><h3>' + c.title + '</h3>' + stateChip(c.state) + '<p>' + esc(c.text) + '</p>' +
      (c.rows ? '<table class="mini"><thead><tr><th scope="col"><span class="sr-only">项目</span></th><th scope="col">这条规则</th><th scope="col">一直拿着</th></tr></thead><tbody>' + c.rows.map((r) => '<tr><th scope="row">' + r[0] + '</th><td>' + r[1] + '</td><td>' + r[2] + '</td></tr>').join('') + '</tbody></table>' : '') +
      '<details class="how"><summary>' + ic('chev') + '怎么算的</summary><div>' + esc(c.how) + '</div></details></li>').join('');
    const health = '<section class="panel health" aria-labelledby="hc-h"><div class="panel-h"><h2 id="hc-h">体检</h2><span class="grow"></span><span class="h-score">能检查的 <span class="num">' + H.n + '</span> 项里通过 <span class="num">' + H.passed + '</span> 项</span>' +
      (H.made ? '' : '<p class="h-lost">这个规则在这段时间没赚钱</p>') + '</div>' +
      '<p class="h-fixed">历史结果不代表以后，体检只说明这个结果有多可靠，不说该不该买。</p><ul class="h-list">' + hItems + '</ul></section>';
    const demo = S.demo ? '<div class="demo-bar"><div><strong>这是一个例子，用的是编出来的示例数据。</strong><p>左边是这条规则过去的结果，右边的体检说这个结果有多可靠。看明白了，就换成你自己的数据试。</p></div><a class="btn" href="#/rules">改改这条规则</a><a class="btn primary" href="#/data">换成你的数据 ' + ic('arrow') + '</a></div>' : '';
    $('#content').innerHTML = demo +
      '<div class="res-top"><section class="panel" aria-labelledby="fig-h"><h2 class="sr-only" id="fig-h">主要数字</h2><div class="figs">' + figs + '</div>' +
      '<div class="chart-wrap"><div class="chart-cap"><span>资金变化（元）<a class="btn link xs" href="#tr-h" data-jump="trades" style="margin-left:10px">往下看每次买卖的原因 ↓</a></span><span class="legend"><span><i class="sw" style="color:var(--series-1)"></i>这条规则</span><span><i class="sw dash" style="color:var(--series-ref)"></i>一直拿着不动</span><span><i class="sw" style="border-top:8px solid var(--band);vertical-align:-2px"></i>最多回落的那段</span></span></div>' + eq.svg + '</div>' + limitNote(s) + '</section>' +
      health + '</div>' + tradesPanel();
    attachHover('eq', res.equity.length, eq, (i) => '<b>' + s.dates[res.from + i] + '</b><br>这条规则 ' + nf.format(res.equity[i]) + ' 元<br>一直拿着 ' + nf.format(bh.equity[i]) + ' 元');
    bindPx(); bindResults();
  }
  // 成交限制哪些是估算的、哪些没判断，必须在结果页写明
  function limitNote(s) {
    const text = {
      'ETF': 'ETF 未判断涨跌停成交限制。',
      '可转债': '可转债的涨跌停价是按规则估算的：2022-08-01 起按昨收上下 20%，上市首日 +57.3% / −43.3%；2022-08-01 以前未判断。',
      '股指期货': '期指的涨跌停价是估算的：按昨结算价上下 10%，没有处理最后交易日的特殊幅度；保证金按 12% 估算。',
      '股票': '从数据接口补进来的日线没有涨跌停价，那几天未判断涨跌停成交限制，这里会写明是哪几天（示意）。',
    }[s.kind];
    return text ? '<p class="limit-note">' + ic('info') + '<span>' + text + '</span></p>' : '';
  }
  function fig(l, v, sub) { return '<div class="fig"><div class="f-l">' + l + '</div><div class="f-v">' + v + '</div><div class="f-s">' + sub + '</div></div>'; }

  const one = () => S.one || S.result;
  function markers() {
    const X = one(), res = X.res;
    const list = res.trades.map((t, k) => ({ id: 't' + k, kind: t.side, i: t.i, t }))
      .concat(res.events.filter((e) => ['limitup', 'limitdown', 'suspend', 'poor'].includes(e.type)).map((e, k) => ({ id: 'e' + k, kind: e.type, i: e.i, e })));
    return list.sort((a, b) => a.i - b.i);
  }
  // 图上看的这一段：日线按天数放大，可以跨年；分钟线一次只看一天之内
  const groupOf = (s, i) => s.dates[i].slice(0, s.minute ? 10 : 4);
  const spansOf = (s) => (s.minute ? [[60, '1 小时'], [120, '半天'], [240, '整天']] : [[21, '1 个月'], [62, '3 个月'], [122, '半年'], [244, '整年']]);
  function groupRange(i) {
    const { cfg: { series: s }, res } = one(), g = groupOf(s, i);
    let a = i, b = i;
    while (a > res.from && groupOf(s, a - 1) === g) a--;
    while (b < res.to && groupOf(s, b + 1) === g) b++;
    return [a, b];
  }
  function setWin(from, span, inside) {
    const { cfg: { series: s }, res } = one();
    const [lo, hi] = s.minute ? groupRange(inside) : [res.from, res.to];
    const a = Math.max(lo, Math.min(from, hi - span + 1));
    S.win = { res, span, a, b: Math.min(hi, a + span - 1) };
  }
  function showBar(i, span) { setWin(i - Math.floor(span / 2), span, i); }
  function pickIn(M) {
    const w = S.win, vis = M.filter((m) => m.i >= w.a && m.i <= w.b);
    if (!vis.find((m) => m.id === S.sel)) S.sel = (vis.find((m) => m.kind !== 'buy' && m.kind !== 'sell') || vis[0] || {}).id || null;
    return vis;
  }
  function tradesPanel() {
    const X = one(), s = X.cfg.series, res = X.res, R = X.rule;
    const M = markers(), spans = spansOf(s);
    if (!S.win || S.win.res !== res) {
      const m = M.find((x) => x.id === S.sel) || M.find((x) => x.kind === 'limitup' || x.kind === 'suspend') || M[0];
      S.sel = m ? m.id : null;
      showBar(m ? m.i : res.from, s.minute ? 240 : 62);
    }
    const vis = pickIn(M), { a, b, span } = S.win, K = S.chart === 'k';
    const idx = []; for (let i = a; i <= b; i++) idx.push(i);
    const groups = []; for (let i = res.from; i <= res.to; i++) { const g = groupOf(s, i); if (groups[groups.length - 1] !== g) groups.push(g); }
    const cur = groupOf(s, Math.floor((a + b) / 2));
    const lines = X.day ? [] : ZS.TEMPLATES[R.template].lines(R.params[R.template]);
    const cols = ['var(--series-2)', 'var(--series-7)'];
    const series = (K ? [] : [{ vals: idx.map((i) => s.close[i]), color: 'var(--text-2)', w: 1.5, label: '收盘价' }])
      .concat(lines.map((l, k) => ({ vals: idx.map((i) => ZS.sma(s.close, l.w, i)), color: cols[k], w: 1.5, label: unitWord(l.label, s) })));
    let extra = vis.map((m) => (m.t ? m.t.px : s.close[m.i]));
    if (K) {
      const lo = Math.min(...idx.map((i) => s.low[i])), hi = Math.max(...idx.map((i) => s.high[i])), pad = (hi - lo) * 0.07;
      extra = extra.concat(lo - pad, hi + pad); // 给 K 线上下的标记留位置
    }
    const ch = lineChart({ id: 'px', w: 760, h: 290, dates: idx.map((i) => s.dates[i]), series, extra, padR: 84, ticks: 6,
      candles: K ? idx.map((i) => ({ o: s.open[i], h: s.high[i], l: s.low[i], c: s.close[i], susp: s.susp[i] })) : null,
      label: s.name + ' ' + s.dates[a] + ' 到 ' + s.dates[b] + ' 的' + (K ? ' K 线' : '收盘价') + '和买卖点（示例）',
      xl: s.minute
        ? (d) => ((span <= 60 ? /0$/ : /[03]0$/).test(d) ? d.slice(11) : '')
        : (d, p) => { const m = +d.slice(5, 7); if (span <= 21) return !p || +d.slice(8) % 5 === 0 ? m + '-' + d.slice(8) : ''; if (p && p.slice(0, 7) === d.slice(0, 7)) return ''; return m === 1 || !p ? d.slice(0, 7) : span > 130 && m % 2 === 0 ? '' : m + ' 月'; },
      yfmt: (v) => (s.kind === '股指期货' ? nf.format(v) : v.toFixed(v < 10 ? 2 : 1)) });
    S.px = { ch, n: idx.length };
    const shape = (k) => ({
      buy: '<svg viewBox="-7 -7 14 14"><path class="m-buy" d="M0 -6 L6 5 L-6 5 Z"/></svg>',
      sell: '<svg viewBox="-7 -7 14 14"><path class="m-sell" d="M0 6 L6 -5 L-6 -5 Z"/></svg>',
      limitup: '<svg viewBox="-7 -7 14 14"><path class="m-limit" d="M0 -6 L6 5 L-6 5 Z"/></svg>',
      limitdown: '<svg viewBox="-7 -7 14 14"><path class="m-limit dn" d="M0 6 L6 -5 L-6 -5 Z"/></svg>',
      suspend: '<svg viewBox="-7 -7 14 14"><rect class="m-susp" x="-5" y="-5" width="10" height="10"/></svg>',
      poor: '<svg viewBox="-7 -7 14 14"><circle class="m-susp" r="5"/></svg>',
    }[k]);
    const W = words(R);
    const kindName = { buy: W.buy, sell: W.sell, limitup: '涨停没买进', limitdown: '跌停没卖出', suspend: '停牌，当天作废', poor: '钱不够一手' };
    const btns = vis.map((m) => {
      const below = m.kind === 'limitup' || m.kind === 'poor' || (m.t && (m.t.side === 'buy') === (m.t.dir !== -1)); // 买进的标在下面，卖出的标在上面
      const v = K ? (below ? s.low[m.i] : s.high[m.i]) : m.t ? m.t.px : m.kind === 'limitup' ? m.e.px : s.close[m.i];
      const xp = ch.x(m.i - a) / ch.W * 100, yp = (ch.y(v) + (below ? 1 : -1) * (K ? 12 : 9)) / ch.H * 100;
      return '<button type="button" class="mk-btn" data-mk="' + m.id + '" aria-pressed="' + (m.id === S.sel) + '" style="left:' + xp.toFixed(2) + '%;top:' + yp.toFixed(2) + '%" aria-label="' + s.dates[m.i] + ' ' + kindName[m.kind] + '">' + shape(m.kind) + '</button>';
    }).join('');
    const yearBtns = groups.map((y) => '<button type="button" data-year="' + y + '" aria-pressed="' + (y === cur) + '">' + (s.minute ? y.slice(5) : y) + '</button>').join('');
    const kindBtns = [['k', 'K 线'], ['line', '收盘价线']].map((k) => '<button type="button" data-chart="' + k[0] + '" aria-pressed="' + (k[0] === S.chart) + '">' + k[1] + '</button>').join('');
    const spanBtns = spans.map((k) => '<button type="button" data-span="' + k[0] + '" aria-pressed="' + (k[0] === span) + '">' + k[1] + '</button>').join('');
    const [lo, hi] = s.minute ? groupRange(a) : [res.from, res.to];
    const pan = (d, dis, t) => '<button class="btn sm" type="button" data-pan="' + d + '" aria-label="' + t + '" title="' + t + '"' + (dis ? ' disabled' : '') + '>' + ic(d < 0 ? 'back' : 'arrow') + '</button>';
    const rows = M.map((m) => {
      const t = m.t;
      if (t) return '<tr><td class="num">' + s.dates[t.i] + '</td><td>' + kindName[t.side] + '</td><td class="n">' + pxFmt(s, t.px) + '</td><td class="n">' + nf.format(t.n * (isFut(s) ? 1 : s.lot)) + ' ' + qtyWord(s) + '</td><td class="n">' + nf2.format(t.fee) + '</td><td>' + esc(unitWord(t.why, s)) + '</td></tr>';
      return '<tr><td class="num">' + s.dates[m.i] + '</td><td>' + kindName[m.kind] + '</td><td class="n">—</td><td class="n">—</td><td class="n">—</td><td>' + esc(m.e.why) + '</td></tr>';
    }).join('');
    const used = ['buy', 'sell'].concat(X.day ? ['limitup', 'limitdown', 'suspend', 'poor'].filter((k) => M.some((m) => m.kind === k)) : s.minute ? [] : ['limitup', 'suspend']);
    return '<section class="panel trades" aria-labelledby="tr-h"><div class="panel-h">' + (X.day ? '<button class="btn sm" type="button" id="mv-back">' + ic('back') + '回到' + (S.mv.tab === 'swap' ? '这次换仓' : '这天的持仓') + '</button><h2 id="tr-h" tabindex="-1">' + s.name + ' <span class="num muted" style="font-weight:400">' + s.code + '</span></h2><span class="hint grow">这一只的全部买卖。点图上的标记看说明。</span>' : '<h2 id="tr-h">买卖点</h2><span class="hint grow">点图上的标记，右边会写清楚为什么在这天买卖。</span>') +
      '<div class="seg" role="group" aria-label="' + (s.minute ? '看哪一天' : '看哪一年') + '">' + yearBtns + '</div></div>' +
      '<div class="trades-b"><div class="price-area"><div class="px-tools"><div class="seg" role="group" aria-label="画法">' + kindBtns + '</div><div class="seg" role="group" aria-label="一次看多长">' + spanBtns + '</div>' +
      pan(-1, a <= lo, '往前看') + '<span class="num small muted">' + (s.minute ? s.dates[a] + ' 到 ' + s.dates[b].slice(11) : s.dates[a] + ' 到 ' + s.dates[b]) + '</span>' + pan(1, b >= hi, '往后看') + '</div>' +
      '<div class="chart-cap"><span>价格（' + (isFut(s) ? '点' : '元') + '）' + (K ? '　空心：收盘比开盘高，实心：收盘比开盘低' : '') + '</span><span class="legend">' +
      used.map((k) => '<span class="mk">' + shape(k).replace('<svg', '<svg width="12" height="12"') + kindName[k] + '</span>').join('') + '</span></div>' +
      '<div class="plot">' + ch.svg + btns + '</div></div><div class="why" id="why" aria-live="polite">' + whyHtml(M) + '</div></div>' +
      '<details class="tbl-all how"><summary>' + ic('chev') + '用表格看全部 ' + res.trades.length + ' 次买卖' + (M.length > res.trades.length ? '和 ' + (M.length - res.trades.length) + ' 次没成交' : '') + '</summary><div class="tbl-scroll" style="padding:0;background:none"><table class="grid"><thead><tr><th>日期</th><th>动作</th><th class="n">成交价</th><th class="n">数量</th><th class="n">' + feeWord(s) + '（元）</th><th>原因</th></tr></thead><tbody>' + rows + '</tbody></table></div></details></section>';
  }
  function whyHtml(M) {
    const X = one(), s = X.cfg.series, res = X.res, R = X.rule, W = words(R);
    const m = M.find((x) => x.id === S.sel);
    if (!m) return '<p class="muted">这一段没有买卖。点下面的按钮，跳到离这里最近的一次。</p>' + navMk(!stepTo(M, -1), !stepTo(M, 1));
    if (X.day) return whyMulti(M, m);
    const q = qtyWord(s), d = (i) => s.dates[i];
    let title, body, dl = '';
    if (m.t) {
      const t = m.t, amt = t.px * t.q, num = t.n * (isFut(s) ? 1 : s.lot);
      const act = t.side === 'buy' ? W.buy : W.sell;
      title = (t.side === 'buy' ? shapeSm('buy') : shapeSm('sell')) + act;
      body = (s.minute ? d(t.sig).slice(11) + ' 这一分钟' + sp(unitWord(t.why, s)) + '，下一分钟（' + d(t.i).slice(11) : d(t.sig) + ' 这天' + sp(t.why) + '，次日（' + d(t.i)) + '）开盘按 ' + pxFmt(s, t.px) + ' ' + (isFut(s) ? '点' : '元') + act + ' ' + nf.format(num) + ' ' + q + '，' + (t.side === 'sell' ? feeWord(s) : '佣金') + ' ' + nf2.format(t.fee).replace(/\.00$/, '') + ' 元。';
      dl = '<dt>' + (s.minute ? '这一分钟' : '当天') + '开盘价</dt><dd>' + pxFmt(s, t.raw) + '</dd><dt>算上滑点的成交价</dt><dd>' + pxFmt(s, t.px) + '</dd><dt>成交金额</dt><dd>' + nf.format(amt) + ' 元</dd>';
      if (t.side === 'sell') { const pnl = res.pairs.filter((p) => p.sell === t.i).reduce((a, p) => a + p.pnl, 0); dl += '<dt>这一笔的盈亏</dt><dd>' + money(pnl, true) + ' 元（已扣成本）</dd>'; }
    } else if (m.kind === 'limitup') {
      title = shapeSm('limitup') + '涨停没买进';
      body = d(m.e.sig) + ' 这天' + sp(m.e.why) + '，本来第二天开盘' + W.buy + '。可是 ' + d(m.i) + ' 一开盘就涨停（' + pxFmt(s, m.e.px) + ' 元），排队的人太多，按规则算作没买进。这次信号作废，等下一次。';
    } else {
      title = shapeSm('suspend') + '停牌，当天作废';
      body = d(m.e.sig) + ' 这天' + sp(m.e.why) + '，本来第二天开盘' + (m.e.side === 'buy' ? W.buy : W.sell) + '。可是 ' + d(m.i) + ' 停牌，没法成交。这次信号当天作废，等下一次。';
    }
    return '<div class="w-date">' + d(m.i) + '</div><div class="w-title">' + title + '</div><p>' + esc(body) + '</p>' + (dl ? '<dl>' + dl + '</dl>' : '') +
      navMk(!stepTo(M, -1), !stepTo(M, 1));
  }
  function navMk(noPrev, noNext) {
    return '<div class="nav-mk"><button class="btn sm" type="button" data-step="-1"' + (noPrev ? ' disabled' : '') + '>上一个</button><button class="btn sm" type="button" data-step="1"' + (noNext ? ' disabled' : '') + '>下一个</button></div>';
  }
  // 没选中标记时，从眼前这一段往前、往后找最近的一个
  function stepTo(M, d) {
    const k = M.findIndex((m) => m.id === S.sel);
    if (k >= 0) return M[k + d];
    return d > 0 ? M.find((m) => m.i > S.win.b) : M.filter((m) => m.i < S.win.a).pop();
  }
  function sp(w) { return /^\d/.test(w) ? ' ' + w : w; }
  function shapeSm(k) {
    const p = { buy: '<path class="m-buy" d="M0 -6 L6 5 L-6 5 Z"/>', sell: '<path class="m-sell" d="M0 6 L6 -5 L-6 -5 Z"/>', limitup: '<path class="m-limit" d="M0 -6 L6 5 L-6 5 Z"/>', limitdown: '<path class="m-limit dn" d="M0 6 L6 -5 L-6 -5 Z"/>', suspend: '<rect class="m-susp" x="-5" y="-5" width="10" height="10"/>', poor: '<circle class="m-susp" r="5"/>' }[k];
    return '<svg width="14" height="14" viewBox="-7 -7 14 14" aria-hidden="true">' + p + '</svg>';
  }
  function bindResults() {
    const c = $('#content');
    c.onkeydown = (e) => {
      const y = e.target.dataset && e.target.dataset.year; if (!y) return;
      const d = { ArrowRight: 1, ArrowLeft: -1 }[e.key]; if (!d) return;
      const ys = $$('[data-year]').map((b) => b.dataset.year), k = ys.indexOf(y) + d;
      if (k < 0 || k >= ys.length) return;
      e.preventDefault(); goGroup(ys[k]);
    };
    c.onclick = (e) => {
      const j = e.target.closest('[data-jump]');
      if (j) { e.preventDefault(); $('.trades').scrollIntoView({ block: 'start' }); $('[data-year][aria-pressed="true"]').focus({ preventScroll: true }); return; }
      const b = e.target.closest('button'); if (!b) return;
      const w = S.win;
      if (b.dataset.year) { goGroup(b.dataset.year); return; }
      if (b.dataset.chart) { S.chart = b.dataset.chart; rerenderTrades(); $('[data-chart="' + S.chart + '"]').focus(); return; }
      if (b.dataset.span) {
        const m = markers().find((x) => x.id === S.sel), at = m ? m.i : Math.floor((w.a + w.b) / 2);
        showBar(at, +b.dataset.span); rerenderTrades(); $('[data-span="' + b.dataset.span + '"]').focus(); return;
      }
      if (b.dataset.pan) {
        setWin(w.a + b.dataset.pan * Math.ceil(w.span / 2), w.span, w.a); rerenderTrades();
        const nb = $('[data-pan="' + b.dataset.pan + '"]'); (nb.disabled ? $('[data-pan]:not([disabled])') : nb).focus(); return;
      }
      if (b.dataset.mk) { S.sel = b.dataset.mk; $$('.mk-btn').forEach((x) => x.setAttribute('aria-pressed', x.dataset.mk === S.sel)); $('#why').innerHTML = whyHtml(markers()); return; }
      if (b.dataset.step) {
        const M = markers(), m = stepTo(M, +b.dataset.step); if (!m) return;
        S.sel = m.id;
        if (m.i < w.a || m.i > w.b) { showBar(m.i, w.span); rerenderTrades(); } else { $$('.mk-btn').forEach((x) => x.setAttribute('aria-pressed', x.dataset.mk === S.sel)); $('#why').innerHTML = whyHtml(M); }
        const nb = $('[data-step="' + b.dataset.step + '"]'); (nb && !nb.disabled ? nb : $('[data-step]:not([disabled])')).focus();
      }
    };
    const sv = $('#save');
    if (sv) sv.onclick = () => { addRecord(S.result); render(); toast('已存为「' + esc(recName(S.result)) + '」。', { label: '去看看', run: () => (location.hash = '#/records') }); };
  }
  function rerenderTrades() {
    const old = $('.trades'); const tmp = document.createElement('div'); tmp.innerHTML = tradesPanel(); old.replaceWith(tmp.firstChild); bindPx();
  }
  function goGroup(g) {
    const { cfg: { series: s }, res } = one();
    let i = res.from; while (groupOf(s, i) !== g) i++;
    S.sel = null; setWin(i, S.win.span, i); rerenderTrades(); $('[data-year="' + g + '"]').focus();
  }
  function bindPx() {
    const s = one().cfg.series, a = S.win.a;
    attachHover('px', S.px.n, S.px.ch, (k) => { const i = a + k; return '<b>' + s.dates[i] + '</b><br>' + (s.susp[i] ? '停牌' : '开 ' + pxFmt(s, s.open[i]) + '　收 ' + pxFmt(s, s.close[i]) + '<br>高 ' + pxFmt(s, s.high[i]) + '　低 ' + pxFmt(s, s.low[i])); });
  }

  // ---------- 3b 看结果：写 Python、多只股票 ----------
  const KINDS = { '开盘在涨停价，买不进': 'limitup', '开盘在跌停价，卖不出': 'limitdown', '停牌，当天作废': 'suspend', '钱不够买一手': 'poor' };
  const RJ = { limitup: '涨停，没买到', limitdown: '跌停，没卖出', suspend: '停牌，当天作废', poor: '钱不够一手，没买' };
  function openMulti() {
    const D = window.ZSMULTI, days = [], at = {};
    D.trades.forEach((t) => {
      if (t.status === 'adjust') return;
      if (!at[t.i]) days.push(at[t.i] = { i: t.i, sell: [], buy: [], miss: [], gone: [] });
      (t.status === 'rejected' ? at[t.i].miss : t.status === 'delisted' ? at[t.i].gone : at[t.i][t.side]).push(t);
    });
    S.result = { multi: true, D, days }; S.demo = false; S.one = null; S.mode = 'py';
    const k = days.findIndex((d) => d.miss.length);
    S.mv = { tab: 'swap', k: Math.max(0, k), day: days[Math.max(0, k)].i, focus: null };
    S.py = Object.assign(pyDoc('pick'), { src: D.src, base: D.src, name: D.title + '.py', from: D.dates[0], to: D.dates[D.dates.length - 1], capital: D.cash });
  }
  const nameOf = (c) => S.result.D.names[c];
  // 某天收盘后（before 为真时：开盘前）手里有什么。pos 只记有变化的那些天
  function posAt(i, before) { const P = S.result.D.pos; let r = [0, [], S.result.D.cash]; for (const p of P) { if (before ? p[0] >= i : p[0] > i) break; r = p; } return r; }
  const stockBtn = (c, i) => '<button type="button" class="btn link" data-stock="' + c + '" data-at="' + i + '">' + nameOf(c) + '</button>' + (nameOf(c) === c ? '' : ' <span class="num xs faint">' + c + '</span>');
  const gain = (v) => (v == null ? '—' : '<span class="' + (v >= 0 ? 'g-up' : 'g-dn') + '">' + (v > 0 ? '+' : v < 0 ? '−' : '') + nf.format(Math.abs(v)) + '</span>');
  const wan = (v) => nf.format(Math.round(v)) + ' 元';
  const total = (a, k) => a.reduce((x, t) => x + t[k], 0);
  function missText(t) {
    const k = KINDS[t.note], n = nf2.format(t.open || 0);
    return { limitup: '开盘就在涨停价 ' + n + ' 元，买不进。', limitdown: '开盘就在跌停价 ' + n + ' 元，卖不出，继续拿着。',
      suspend: (t.side === 'buy' ? '这天买不了，这一单不留到第二天。' : '这天卖不了，继续拿着。这一单不留到第二天。'), poor: '剩下的钱不够买一手。一手 100 股约需 ' + wan((t.open || 0) * 100) + '。' }[k];
  }
  function renderMulti() {
    const X = S.result, D = X.D, s = D.sum, H = D.health, B = D.bench, end = D.dates.length - 1, d = D.dates;
    head('看结果', esc(D.title) + '（写 Python） · ' + d[0] + ' 到 ' + d[end] + ' · 本金 ' + nf.format(D.cash) + ' 元',
      '<button class="btn" type="button" data-code="1">' + ic('back') + '改代码</button><button class="btn primary" type="button" id="save-m">' + ic('save') + '存到我的记录</button>');
    const ok = D.trades.filter((t) => t.status === 'filled'), buys = ok.filter((t) => t.side === 'buy').length, miss = D.trades.filter((t) => t.status === 'rejected').length;
    const figs = fig('总收益', pct(s.ret, true), '<span class="nw">' + nf.format(D.cash) + ' 元</span>最后变成 <span class="nw">' + wan(s.final) + '</span>（最后一天还拿着 ' + posAt(end)[1].length + ' 只，按收盘价算）。') +
      (B ? fig(B.name, pct(B.ret, true), '脚本里写的比较对象，同一段时间的涨跌。') : fig('比较对象', '—', '脚本里没写和谁比。写上 <code>set_benchmark</code> 就会比。')) +
      fig('平均每年', pct(s.annual, true), '也叫「年化」：如果每年都按同样的速度涨跌，平均一年是这么多。') +
      fig('最多从高点回落', pct(s.dd), '从最高的 <span class="nw">' + wan(D.equity[s.from]) + '</span>跌到 <span class="nw">' + wan(D.equity[s.to]) + '</span>，发生在 <span class="nw">' + ym(d[s.from]) + ' 到 ' + ym(d[s.to]) + '</span>。') +
      fig('买卖次数', ok.length + '<small>次</small>', '买 ' + buys + ' 次，卖 ' + (ok.length - buys) + ' 次，分在 ' + X.days.length + ' 天里。另有 ' + miss + ' 次没成交。') +
      fig('交易成本', nf.format(s.fees + s.slip) + '<small>元</small>', '佣金和印花税 <span class="nw">' + wan(s.fees) + '</span>，滑点约 <span class="nw">' + wan(s.slip) + '</span>。');
    const eq = lineChart({ id: 'eq', w: 720, h: 300, dates: d, label: '资金变化（示例）', base: D.cash,
      series: (B ? [{ vals: B.vals, color: 'var(--series-ref)', dash: '5 4', w: 1.75, label: B.name, sub: pct(B.ret, true) }] : []).concat([{ vals: D.equity, color: 'var(--series-1)', w: 2, label: '这个脚本', sub: pct(s.ret, true) }]),
      band: { from: s.from, to: s.to, label: '最多回落 ' + pct(s.dd) }, yfmt: (v) => (v / 10000).toFixed(v % 10000 ? 1 : 0) + ' 万' });
    const items = H.items.map((c) => '<li class="h-item"><h3>' + c.title + '</h3>' + stateChip(c.status) + '<p>' + esc(c.text) + '</p></li>').join('');
    const gone = D.trades.filter((t) => t.status === 'delisted');
    $('#content').innerHTML = '<div class="res-top"><section class="panel" aria-labelledby="fig-h"><h2 class="sr-only" id="fig-h">主要数字</h2><div class="figs">' + figs + '</div>' +
      '<div class="chart-wrap"><div class="chart-cap"><span>资金变化（元）<a class="btn link xs" href="#tr-h" data-jump="mv" style="margin-left:10px">往下看每次换仓 ↓</a></span></div>' + eq.svg + '</div>' +
      '<p class="limit-note">' + ic('info') + '<span>持有期间有 ' + D.trades.filter((t) => t.status === 'adjust').length + ' 次除权：分红和送股都折成股数，没有扣红利税。' + (gone.length ? '有 ' + gone.length + ' 次手里的股票退市了，按最后一个收盘价折成现金，一共 ' + wan(total(gone, 'amt')) + '；按 0 算的话，期末会更少。' : '') + '</span></p></section>' +
      '<section class="panel health" aria-labelledby="hc-h"><div class="panel-h"><h2 id="hc-h">体检</h2><span class="grow"></span><span class="h-score">能检查的 <span class="num">' + H.n + '</span> 项里通过 <span class="num">' + H.passed + '</span> 项</span>' + (H.made ? '' : '<p class="h-lost">这个脚本在这段时间没赚钱</p>') + '</div>' +
      '<p class="h-fixed">历史结果不代表以后，体检只说明这个结果有多可靠，不说该不该买。</p><ul class="h-list">' + items + '</ul></section></div><div id="mv"></div>';
    attachHover('eq', d.length, eq, (i) => '<b>' + d[i] + '</b><br>这个脚本 ' + wan(D.equity[i]) + (B ? '<br>' + B.name + ' 折算 ' + wan(B.vals[i]) : ''));
    bindResults(); const old = $('#content').onclick; $('#content').onclick = (e) => { if (!clickMulti(e)) old(e); };
    $('#content').onchange = (e) => { if (e.target.id === 'mv-day' && e.target.value) { S.mv.day = nearDay(e.target.value); drawMulti('#mv-day'); } };
    $('#save-m').onclick = () => toast('设计稿里先不存。');
    drawMulti();
  }
  function nearDay(v) { const d = S.result.D.dates; let i = d.length - 1; while (i > 0 && d[i] > v) i--; return i; }
  function drawMulti(focus) {
    const V = S.mv, box = $('#mv');
    if (S.one) { box.innerHTML = tradesPanel(); bindPx(); } else {
      const tabs = [['swap', '每次换仓'], ['hold', '某天手里有什么']].map((t) => '<button type="button" data-mv="' + t[0] + '" aria-pressed="' + (V.tab === t[0]) + '">' + t[1] + '</button>').join('');
      box.innerHTML = '<section class="panel trades" aria-labelledby="tr-h"><div class="panel-h"><h2 id="tr-h" tabindex="-1">买卖和持仓</h2><div class="seg" role="group" aria-label="看什么">' + tabs + '</div><span class="hint grow">点股票名，看它的 K 线和买卖点。</span></div>' + (V.tab === 'swap' ? swapHtml() : holdHtml()) + '</section>';
      const on = $('.sw-list [aria-current]'); if (on) { const l = $('.sw-list'); l.scrollTop = on.offsetTop - l.clientHeight / 2; }
    }
    if (focus && $(focus)) $(focus).focus({ preventScroll: true });
  }
  function swapHtml() {
    const X = S.result, D = X.D, V = S.mv, x = X.days[V.k], d = D.dates, before = {};
    posAt(x.i, true)[1].forEach((p) => { before[p[0]] = p; });
    const after = {}, end = posAt(x.i); end[1].forEach((p) => { after[p[0]] = p; });
    const list = X.days.map((g, k) => '<li><button type="button" data-swap="' + k + '"' + (k === V.k ? ' aria-current="true"' : '') + '><b class="num">' + d[g.i] + '</b><span class="small muted">' + (g.buy.length + g.sell.length + g.miss.length ? '买 ' + g.buy.length + ' 只，卖 ' + g.sell.length + ' 只' : g.gone.length + ' 只退市') + '</span>' + (g.miss.length ? '<span class="tag sample">' + g.miss.length + ' 只没成交</span>' : '') + '</button></li>').join('');
    const act = (t) => (t.side === 'buy' ? (before[t.code] ? '加仓' : '买进') : after[t.code] ? '减仓' : '全部卖出');
    const row = (t) => '<tr><td>' + stockBtn(t.code, t.i) + '</td><td>' + act(t) + '</td><td class="n num">' + nf2.format(t.px) + '</td><td class="n num">' + nfQ(t.q) + '</td><td class="n num">' + nf.format(t.amt) + '</td><td class="n num">' + nf2.format(t.fee) + '</td><td class="n num">' + gain(t.pnl) + '</td></tr>';
    const group = (name, n, rows) => (n ? '<tr class="g-h"><th colspan="7" scope="rowgroup">' + name + ' <span class="num">' + n + '</span> 只</th></tr>' + rows : '');
    const miss = x.miss.map((t) => { const k = KINDS[t.note]; return '<tr><td>' + stockBtn(t.code, t.i) + '</td><td colspan="6"><span class="miss">' + shapeSm(k) + '<b>' + RJ[k] + '</b></span> ' + missText(t) + '</td></tr>'; }).join('');
    const say = [x.sell.length ? '卖出 ' + x.sell.length + ' 只，收回 ' + wan(total(x.sell, 'amt') - total(x.sell, 'fee')) : '', x.buy.length ? '买进 ' + x.buy.length + ' 只，用了 ' + wan(total(x.buy, 'amt') + total(x.buy, 'fee')) : '', x.gone.length ? x.gone.length + ' 只退市' : '', x.miss.length ? x.miss.length + ' 只没成交' : ''].filter(Boolean).join('；');
    return '<div class="sw"><ol class="sw-list" aria-label="有买卖的日子">' + list + '</ol><div class="sw-b"><div class="sw-h"><h3 class="num" id="sw-day" tabindex="-1">' + d[x.i] + '</h3><span class="grow"></span>' +
      '<button class="btn sm" type="button" data-sw="-1"' + (V.k ? '' : ' disabled') + '>上一次</button><button class="btn sm" type="button" data-sw="1"' + (V.k < X.days.length - 1 ? '' : ' disabled') + '>下一次</button></div>' +
      '<p class="small">' + say + '。收盘时手里 ' + end[1].length + ' 只，现金 ' + wan(end[2]) + '。<button type="button" class="btn link" data-hold="' + x.i + '">看这天的持仓</button></p>' +
      '<table class="grid sw-t"><thead><tr><th>股票</th><th>动作</th><th class="n">成交价</th><th class="n">股数</th><th class="n">金额（元）</th><th class="n">费用（元）</th><th class="n">这笔赚亏（元）</th></tr></thead><tbody>' +
      group('没成交', x.miss.length, miss) + group('退市', x.gone.length, x.gone.map((t) => '<tr><td>' + stockBtn(t.code, t.i) + '</td><td colspan="5">按最后一个收盘价 ' + nf2.format(t.px) + ' 元折成现金 ' + wan(t.amt) + '。实际能不能按这个价卖掉说不准。</td><td class="n num">' + gain(t.pnl) + '</td></tr>').join('')) + group('卖出', x.sell.length, x.sell.map(row).join('')) + group('买进', x.buy.length, x.buy.map(row).join('')) + '</tbody></table></div></div>';
  }
  const nfQ = (q) => new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 2 }).format(q);
  function holdHtml() {
    const X = S.result, D = X.D, i = S.mv.day, d = D.dates, P = posAt(i), all = D.equity[i];
    const rows = P[1].map((p) => { const b = D.bars[p[0]][i], stop = !Array.isArray(b), c = stop ? b : b[3]; return { p, stop, c, v: p[1] * c }; }).sort((a, b) => b.v - a.v);
    const share = (v) => (v / all * 100).toFixed(1) + '%';
    const next = X.days.find((g) => g.i > i), prev = X.days.filter((g) => g.i < i).pop();
    return '<div class="hold"><div class="px-tools"><label class="small" for="mv-day">哪一天</label><input type="date" class="num" id="mv-day" value="' + d[i] + '" min="' + d[0] + '" max="' + d[d.length - 1] + '">' +
      '<button class="btn sm" type="button" data-day="' + (i - 1) + '" id="d-prev"' + (i ? '' : ' disabled') + '>前一天</button><button class="btn sm" type="button" data-day="' + (i + 1) + '" id="d-next"' + (i < d.length - 1 ? '' : ' disabled') + '>后一天</button><span class="grow"></span>' +
      '<button class="btn sm" type="button" id="s-prev"' + (prev ? ' data-day="' + prev.i + '"' : ' disabled') + '>上一次换仓</button><button class="btn sm" type="button" id="s-next"' + (next ? ' data-day="' + next.i + '"' : ' disabled') + '>下一次换仓</button></div>' +
      '<p class="small">' + d[i] + ' 收盘时一共 <b class="num">' + wan(all) + '</b>：' + (rows.length ? rows.length + ' 只股票 ' + wan(all - P[2]) + '，' : '没有股票，') + '现金 ' + wan(P[2]) + '。</p>' +
      '<table class="grid"><thead><tr><th>股票</th><th>哪天买的</th><th class="n">股数</th><th class="n">平均买价</th><th class="n">收盘价</th><th class="n">值多少（元）</th><th class="n">占全部的钱</th><th class="n">现在赚亏（元）</th></tr></thead><tbody>' +
      rows.map((r) => '<tr><td>' + stockBtn(r.p[0], i) + (r.stop ? ' <span class="tag outline">停牌，按停牌前收盘价算</span>' : '') + '</td><td class="num">' + d[r.p[3]] + '</td><td class="n num">' + nfQ(r.p[1]) + '</td><td class="n num">' + nf2.format(r.p[2]) + '</td><td class="n num">' + nf2.format(r.c) + '</td><td class="n num">' + nf.format(r.v) + '</td><td class="n num">' + share(r.v) + '</td><td class="n num">' + gain(r.v - r.p[1] * r.p[2]) + '</td></tr>').join('') +
      '<tr><td>现金</td><td></td><td></td><td></td><td></td><td class="n num">' + nf.format(P[2]) + '</td><td class="n num">' + share(P[2]) + '</td><td></td></tr></tbody></table>' +
      '<p class="xs faint">「现在赚亏」没扣买进时的佣金。遇到除权，股数和平均买价会一起折算，所以股数可能不是整百。</p></div>';
  }
  function openStock(c, at) {
    const D = S.result.D, B = D.bars[c], f = (k) => B.map((b) => (Array.isArray(b) ? b[k] : b)), T = D.trades.filter((t) => t.code === c);
    const series = { name: D.names[c], code: c, kind: '股票', tick: 0.01, lot: 1, dates: D.dates, open: f(0), high: f(1), low: f(2), close: f(3), susp: B.map((b) => !Array.isArray(b)) };
    const mk = (t) => ({ i: t.i, side: t.side, dir: 1, px: t.px, n: t.q, q: t.q, fee: t.fee, raw: t.open, why: t.why, pnl: t.pnl, gone: t.status === 'delisted' });
    S.one = { day: true, rule: { template: 'buyHold', series: '示例股票 A', params: {} }, cfg: { series }, res: { from: 0, to: D.dates.length - 1, trades: T.filter((t) => t.status === 'filled' || t.status === 'delisted').map(mk), events: T.filter((t) => t.status === 'rejected').map((t) => ({ type: KINDS[t.note], i: t.i, why: missText(t), px: t.open, src: t.why })) } };
    S.win = null; const M = markers(), m = M.find((x) => x.i === at) || M.filter((x) => x.i <= at).pop(); S.sel = m ? m.id : null;
  }
  function whyMulti(M, m) {
    const s = one().cfg.series, t = m.t, W = { buy: '买入', sell: '卖出' }, k = M.indexOf(m), src = t ? t.why : m.e.src;
    if (t && t.gone) return '<div class="w-date num">' + s.dates[m.i] + '</div><div class="w-title">' + shapeSm('sell') + '退市</div><p>这只股票退市了，按最后一个收盘价 ' + nf2.format(t.px) + ' 元折成现金 ' + wan(t.px * t.q) + '。实际能不能按这个价卖掉说不准。</p>' + navMk(!M[k - 1], !M[k + 1]);
    const line = '<button type="button" class="btn link" data-code="' + /\d+/.exec(src)[0] + '">' + src + '</button>';
    return '<div class="w-date num">' + s.dates[m.i] + '</div><div class="w-title">' + shapeSm(m.kind) + (t ? W[t.side] : RJ[m.kind]) + '</div><p>' +
      (t ? '开盘按 ' + nf2.format(t.px) + ' 元' + W[t.side] + ' ' + nfQ(t.q) + ' 股，' + (t.side === 'buy' ? '佣金 ' : '佣金和印花税 ') + nf2.format(t.fee) + ' 元。' : m.e.why) + '</p><p>是' + line + '下的单。</p>' +
      (t ? '<dl><dt>当天开盘价</dt><dd>' + nf2.format(t.raw) + '</dd><dt>算上滑点的成交价</dt><dd>' + nf2.format(t.px) + '</dd><dt>成交金额</dt><dd>' + wan(t.px * t.q) + '</dd>' + (t.pnl != null ? '<dt>这笔赚亏</dt><dd>' + gain(t.pnl) + ' 元</dd>' : '') + '</dl>' : '') +
      '<button type="button" class="btn sm" data-swapday="' + m.i + '">看这天的整次换仓</button>' + navMk(!M[k - 1], !M[k + 1]);
  }
  function clickMulti(e) {
    if (e.target.closest('[data-jump="mv"]')) { e.preventDefault(); $('#mv').scrollIntoView({ block: 'start' }); $('#tr-h').focus({ preventScroll: true }); return true; }
    const b = e.target.closest('button'), V = S.mv, X = S.result; if (!b) return false;
    const D = b.dataset;
    if (D.code) { S.mode = 'py'; location.hash = '#/rules'; if (+D.code > 1) setTimeout(() => goLine(+D.code), 80); return true; }
    if (D.stock) { V.focus = '[data-stock="' + D.stock + '"]'; openStock(D.stock, +D.at); drawMulti('#mv-back'); return true; }
    if (b.id === 'mv-back') { S.one = null; drawMulti(V.focus); return true; }
    if (D.mv) { V.tab = D.mv; drawMulti('[data-mv="' + D.mv + '"]'); return true; }
    const go = (k, f) => { S.one = null; V.tab = 'swap'; V.k = k; V.day = X.days[k].i; drawMulti(f); return true; };
    if (D.swap) return go(+D.swap, '[data-swap="' + D.swap + '"]');
    if (D.sw) { const k = V.k + +D.sw; go(k, '[data-sw="' + D.sw + '"]'); if ($('[data-sw="' + D.sw + '"]').disabled) $('#sw-day').focus(); return true; }
    if (D.swapday) return go(X.days.findIndex((g) => g.i === +D.swapday), '#sw-day');
    if (D.hold) { V.tab = 'hold'; V.day = +D.hold; drawMulti('#mv-day'); return true; }
    if (D.day) { V.day = +D.day; const id = '#' + b.id; drawMulti(id); if ($(id).disabled) $('#mv-day').focus(); return true; }
    return false;
  }

  // ---------- 4 我的记录 ----------
  let recSeq = 0;
  function recName(X) { return ruleShort(X.rule) + ' · ' + X.cfg.series.name + (isFut(X.cfg.series) ? (X.rule.side === 'short' ? ' 做空' : ' 做多') : ''); }
  function recTitle(X) { return ZS.TEMPLATES[X.rule.template].name + ' · ' + X.cfg.series.name + (isFut(X.cfg.series) ? (X.rule.side === 'short' ? ' 做空' : ' 做多') : ''); }
  function recDetail(X) { const m = ruleShort(X.rule).match(/（(.*)）/); return m ? m[1] : '没有可以改的数字'; }
  function addRecord(X, when) {
    S.records.unshift({ id: 'r' + ++recSeq, result: X, when: when || '刚刚' });
  }
  function seedRecords() {
    const mk = (tpl, p, series, when) => {
      const r = defaultRule(); r.template = tpl; Object.assign(r.params[tpl], p || {}); r.series = series; r.fees = feeInputs(DATA.byName[series]);
      const s = DATA.byName[series]; r.from = s.dates[0]; r.to = s.dates[s.dates.length - 1];
      return [compute(r), when];
    };
    const list = [mk('aboveMa', {}, '示例 ETF', '12-20 21:40'), mk('grid', {}, '示例股票 A', '12-21 20:15'), mk('maCross', { fast: 10, slow: 30 }, '示例股票 A', '12-22 19:02')];
    list.forEach(([x, w]) => addRecord(x, w));
    addRecord(S.result, '12-23 22:31');
    S.picked = [S.records[0].id, S.records[2].id];
  }
  function renderRecords() {
    head('我的记录', '存下来的回测都在这里。勾选两条，右边会并排比较。', '<a class="btn" href="#/rules">' + ic('rule') + '再搭一条规则</a>');
    S.picked = S.picked.filter((id) => S.records.find((r) => r.id === id));
    const colors = ['var(--series-1)', 'var(--series-2)'];
    const list = S.records.map((r) => {
      const X = r.result, k = S.picked.indexOf(r.id);
      const sw = k >= 0 ? '<span class="swatch' + (k === 1 ? ' dash' : '') + '" style="color:' + colors[k] + '" aria-hidden="true"></span>' : '';
      const full = S.picked.length >= 2 && k < 0;
      return '<li class="rec' + (k >= 0 ? ' picked' : '') + '"><input type="checkbox" name="pick" id="cb-' + r.id + '" data-pick="' + r.id + '"' + (k >= 0 ? ' checked' : '') + (full ? ' disabled aria-describedby="pick-hint"' : '') + '>' +
        '<label class="r-name" for="cb-' + r.id + '">' + sw + esc(recTitle(X)) + '</label>' +
        '<span class="r-sub">' + esc(recDetail(X)) + '</span>' +
        '<span class="r-num"><span class="nw">总收益 ' + pct(X.res.ret, true) + '</span> · <span class="nw">能检查的 ' + X.hc.n + ' 项里通过 ' + X.hc.passed + ' 项</span></span>' +
        '<span class="r-num">' + X.rule.from + ' 到 ' + X.rule.to + '</span>' +
        '<span class="r-num"><span class="nw">本金 ' + nf.format(X.rule.capital) + ' 元</span> · <span class="nw">存于 ' + r.when + '</span></span>' +
        '<span class="r-acts"><button class="btn sm" type="button" data-open="' + r.id + '">打开结果</button><button class="btn sm ghost" type="button" data-edit="' + r.id + '">照这条改规则</button></span>' +
        '<button class="btn sm ghost r-del" type="button" data-del="' + r.id + '" aria-label="删除这条记录：' + esc(recName(X)) + '">' + ic('trash') + '</button></li>';
    }).join('');
    const left = '<section class="panel" aria-labelledby="rl-h"><div class="panel-h"><h2 id="rl-h" class="grow">存下来的回测</h2><span class="hint" id="pick-hint">' + (S.picked.length >= 2 ? '已选 2 条。想换一条，先取消一条' : '已选 ' + S.picked.length + ' / 2') + '</span></div>' +
      (S.records.length ? '<ul class="recs">' + list + '</ul>' : '<div class="panel-b"><p class="muted small">还没有存过。在「看结果」页点「存到我的记录」。</p></div>') + '</section>';
    $('#content').innerHTML = '<div class="rec-grid">' + left + '<div id="cmp">' + compareHtml(colors) + '</div></div>';
    if (S.picked.length === 2) {
      const [A, B] = S.picked.map((id) => S.records.find((r) => r.id === id).result);
      const cd = window.__cmpData; void A; void B;
      attachHover('cmp-ch', cd.dates.length, window.__cmpGeo, (i) => '<b>' + cd.dates[i] + '</b><br>A ' + (cd.vA[i] != null ? nf.format(cd.vA[i]) + ' 元' : '—') + '<br>B ' + (cd.vB[i] != null ? nf.format(cd.vB[i]) + ' 元' : '—'));
    }
    bindRecords();
  }
  function compareHtml(colors) {
    if (S.picked.length < 2) return '<div class="panel cmp-empty"><p style="font-size:16px;color:var(--text)">' + (S.picked.length ? '再勾一条，就能并排比较。' : '在左边勾选两条记录。') + '</p><p style="margin-top:6px">比较会列出主要数字、两条资金曲线和两份体检。</p></div>';
    const [A, B] = S.picked.map((id) => S.records.find((r) => r.id === id).result);
    const row = (l, f) => '<tr><th scope="row">' + l + '</th><td class="n">' + f(A) + '</td><td class="n">' + f(B) + '</td></tr>';
    const hd = (X, k) => '<th scope="col" class="n"><span class="swatch' + (k ? ' dash' : '') + '" style="color:' + colors[k] + ';margin-right:6px" aria-hidden="true"></span>' + (k ? 'B' : 'A') + '<span class="cn">' + esc(recTitle(X)) + '<br>' + esc(recDetail(X)) + '</span></th>';
    const figs = '<section class="panel" aria-labelledby="c1"><div class="panel-h"><h2 id="c1" class="grow">主要数字</h2>' + SAMPLE + '</div><table class="grid"><thead><tr><th scope="col" style="width:30%"><span class="sr-only">项目</span></th>' + hd(A, 0) + hd(B, 1) + '</tr></thead><tbody>' +
      row('总收益', (X) => pct(X.res.ret, true)) + row('一直拿着不动', (X) => pct(X.bh.ret, true)) + row('平均每年', (X) => pct(X.res.annual, true)) +
      row('最多从高点回落', (X) => pct(X.res.dd) + '<span class="faint xs">（' + ym(X.cfg.series.dates[X.res.ddFrom]) + ' 到 ' + ym(X.cfg.series.dates[X.res.ddTo]) + '）</span>') +
      row('买卖次数', (X) => X.res.trades.length + ' 次') + row('交易成本', (X) => nf.format(X.res.fees + X.slip) + ' 元') +
      row('时间段', (X) => X.rule.from + ' 到 ' + X.rule.to) + '</tbody></table></section>';
    const dA = A.cfg.series.dates.slice(A.res.from, A.res.to + 1), dB = B.cfg.series.dates.slice(B.res.from, B.res.to + 1);
    const dates = [...new Set(dA.concat(dB))].sort();
    const mA = new Map(dA.map((d, i) => [d, A.res.equity[i]])), mB = new Map(dB.map((d, i) => [d, B.res.equity[i]]));
    const vA = dates.map((d) => (mA.has(d) ? mA.get(d) : null)), vB = dates.map((d) => (mB.has(d) ? mB.get(d) : null));
    window.__cmpData = { dates, vA, vB };
    const sameRange = dA[0] === dB[0] && dA[dA.length - 1] === dB[dB.length - 1];
    const ch = lineChart({ id: 'cmp-ch', w: 720, h: 210, dates, label: '两条记录的资金变化（示例）', base: A.rule.capital, padR: 70,
      series: [{ vals: vA, color: colors[0], w: 2, label: 'A', sub: pct(A.res.ret, true) }, { vals: vB, color: colors[1], dash: '6 4', w: 2, label: 'B', sub: pct(B.res.ret, true) }],
      yfmt: (v) => (v >= 10000 ? (v / 10000).toFixed(v % 10000 ? 1 : 0) + ' 万' : nf.format(v)) });
    window.__cmpGeo = ch;
    const chart = '<section class="panel" aria-labelledby="c2"><div class="panel-h"><h2 id="c2" class="grow">资金变化</h2>' + (sameRange ? '' : '<span class="hint">两条的时间段不一样，按日期对齐</span>') + '<span class="legend"><span><i class="sw" style="color:' + colors[0] + '"></i>A</span><span><i class="sw dash" style="color:' + colors[1] + '"></i>B</span></span></div><div class="chart-wrap">' + ch.svg + '</div></section>';
    const hrow = (k) => { const a = A.hc.items[k], b = B.hc.items[k]; return '<tr><th scope="row" class="small" style="font-weight:550">' + a.title + '</th><td class="state-cell">' + stateChip(a.state) + '<p>' + esc(a.text) + '</p></td><td class="state-cell">' + stateChip(b.state) + '<p>' + esc(b.text) + '</p></td></tr>'; };
    const hsum = (X) => '能检查的 ' + X.hc.n + ' 项里通过 ' + X.hc.passed + ' 项' + (X.hc.made ? '' : '<br><span class="small" style="font-weight:600">这个规则在这段时间没赚钱</span>');
    const hc = '<section class="panel" aria-labelledby="c3"><div class="panel-h"><h2 id="c3" class="grow">体检</h2></div><p class="h-fixed">历史结果不代表以后，体检只说明这个结果有多可靠，不说该不该买。</p><table class="grid"><thead><tr><th scope="col" style="width:28%"><span class="sr-only">体检项</span></th><th scope="col">A：' + hsum(A) + '</th><th scope="col">B：' + hsum(B) + '</th></tr></thead><tbody>' +
      [0, 1, 2, 3, 4].map(hrow).join('') + '</tbody></table></section>';
    return '<div class="cmp">' + figs + chart + hc + '</div>';
  }
  function bindRecords() {
    const c = $('#content');
    c.onchange = (e) => {
      const id = e.target.dataset.pick; if (!id) return;
      if (e.target.checked) { if (S.picked.length < 2) S.picked.push(id); } else S.picked = S.picked.filter((x) => x !== id);
      renderRecords(); $('#cb-' + id).focus();
    };
    c.onclick = (e) => {
      const o = e.target.closest('button[data-open],button[data-edit]');
      if (o) {
        const r = S.records.find((x) => x.id === (o.dataset.open || o.dataset.edit));
        if (o.dataset.open) { S.result = r.result; S.sel = null; S.demo = false; location.hash = '#/results'; }
        else {
          const prev = S.rule;
          S.rule = JSON.parse(JSON.stringify(r.result.rule)); S.mode = 'fill'; location.hash = '#/rules';
          toast('已把「' + esc(recName(r.result)) + '」的设置放进搭规则。', { label: '撤销', run: () => { S.rule = prev; render(); } });
        }
        return;
      }
      const b = e.target.closest('button[data-del]'); if (!b) return;
      const i = S.records.findIndex((r) => r.id === b.dataset.del), r = S.records[i];
      S.records.splice(i, 1); renderNav(); renderRecords();
      toast('已删除「' + esc(recName(r.result)) + '」。', { label: '撤销', run: () => { S.records.splice(i, 0, r); render(); } },
        () => $('#cb-' + r.id) || $$('.rec input')[Math.min(i, $$('.rec input').length - 1)] || $('#rl-h'));
    };
  }

  // ---------- 快捷键 ----------
  document.addEventListener('keydown', (e) => {
    const mod = e.metaKey || e.ctrlKey;
    if (!mod || e.altKey) return;
    if (/^[1-4]$/.test(e.key)) { e.preventDefault(); location.hash = '#/' + ROUTES[+e.key - 1]; return; }
    if (e.key === 'Enter' && route() === 'rules') { const g = $('#go'); if (g && !g.disabled) { e.preventDefault(); S.mode === 'py' ? runPy() : runBacktest(g); } return; }
    if ((e.key === 's' || e.key === 'S') && route() === 'results') { const sv = $('#save'); e.preventDefault(); if (sv) sv.click(); else if (S.result) toast('这次结果已经存过了，在「我的记录」里。'); }
  });

  // ---------- 启动 ----------
  if (!firstRun) S.py = pyDoc('ma');
  if (/^py/.test(params.get('state') || '')) {
    S.mode = 'py';
    if (params.get('state') === 'pyerr') S.py = Object.assign(pyDoc('equal'), { ex: null, name: '别人的脚本.py', src: PY.BAD, base: PY.BAD, outside: true });
    if (lowMem) { S.py = pyDoc('pick'); S.py.from = snapDate(DATA.byName['示例股票 A'], '2022-12-31', true); }
    history.replaceState(null, '', location.pathname + location.search + '#/rules');
  }
  if (!firstRun) { S.result = compute(S.rule); seedRecords(); }
  if (params.get('state') === 'multi') { openMulti(); history.replaceState(null, '', location.pathname + location.search + '#/results'); }
  if (minuteDemo) {
    const s = DATA.byName['示例股指期货（1 分钟）'];
    S.result = compute(Object.assign(defaultRule(), { series: s.name, capital: 2000000, from: s.dates[0], to: s.dates[s.dates.length - 1], fees: feeInputs(s) }));
    history.replaceState(null, '', location.pathname + location.search + '#/results');
  }
  applyThemeBtn();
  if (!location.hash) history.replaceState(null, '', location.pathname + location.search + '#/data');
  render();
})();
