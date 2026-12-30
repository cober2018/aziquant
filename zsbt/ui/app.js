/* 知数回测 界面。页面上的数字全部由本机的 Python 算好送过来，这里只负责显示。 */
(function () {
  'use strict';
  const $ = (sel, root) => (root || document).querySelector(sel);
  const $$ = (sel, root) => Array.from((root || document).querySelectorAll(sel));
  const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const ic = (id, cls) => '<svg class="icon ' + (cls || '') + '" aria-hidden="true"><use href="#i-' + id + '"/></svg>';
  const fmt = (a, b) => new Intl.NumberFormat('zh-CN', { minimumFractionDigits: a, maximumFractionDigits: b });
  const nf = fmt(0, 0), nf2 = fmt(2, 2), nf3 = fmt(3, 3), nfq = fmt(0, 2), nfv = fmt(0, 4);
  const pct = (x, signed) => { const v = Math.abs(x * 100).toFixed(1); return (x < 0 && v !== '0.0' ? '−' : signed && x > 0 && v !== '0.0' ? '+' : '') + v + '%'; };
  const money = (x) => { const v = Math.round(x); return (v < 0 ? '−' : v > 0 ? '+' : '') + nf.format(Math.abs(v)); };
  const wan = (v) => (Math.abs(v) >= 10000 ? nfq.format(v / 10000) + ' 万' : nf.format(v));
  const size = (b) => (b >= 1e9 ? (b / 1e9).toFixed(1) + ' GB' : b >= 1e6 ? nf.format(b / 1e6) + ' MB' : '不到 1 MB');
  const ym = (d) => d.slice(0, 7);
  const SAMPLE = '<span class="tag sample" title="名称和价格都是编出来的，不是真实行情">示例数据</span>';
  const MAC = /Mac/.test(navigator.platform), MOD = MAC ? '⌘' : 'Ctrl', VAULT = MAC ? '系统钥匙串' : /Win/.test(navigator.platform) ? 'Windows 凭据管理器' : '系统密码库';
  const isFut = (r) => r.kind === 'future';
  const short = (r) => r.params.direction === 'short';
  const px = (r, v) => (r.kind === 'etf' || r.kind === 'cb' ? nf3 : nf2).format(v);
  const qtyWord = (r) => ({ future: '手', cb: '张', index: '份', etf: '份' }[r.kind] || '股');
  const unit = (r) => (isFut(r) || r.kind === 'index' ? '点' : '元');

  // ---------- 和本机的 Python 说话 ----------
  const q = new URLSearchParams(location.search);
  if (q.get('token')) { // 令牌只在第一次打开时出现在地址里，收好以后从地址栏去掉
    sessionStorage.setItem('zs-token', q.get('token'));
    history.replaceState(null, '', location.pathname + location.hash);
  }
  async function call(path, body, raw) {
    let r;
    try {
      r = await fetch(path, { method: body === undefined ? 'GET' : 'POST', headers: { 'X-Zsbt-Token': sessionStorage.getItem('zs-token') || '' },
        body: body === undefined ? undefined : raw ? body : JSON.stringify(body) });
    } catch (e) { throw new Error('连不上软件的后台，它可能已经关掉了。请重新打开软件'); }
    const data = await r.json();
    if (!r.ok) throw Object.assign(new Error(data.error || '没有做完，请再试一次'), { status: r.status, data });
    return data;
  }

  // 「先看一个现成例子」跑的规则：均线交叉模板的默认数字
  const DEMO = { sample: true, template: 'ma_cross', code: 'DEMOA', params: { short: 5, long: 20, max_days: 30 }, cash: 100000 };

  // ---------- 状态 ----------
  const S = { app: null, error: null, busy: null, report: null, preview: null, keyEdit: false, grants: null, grantErr: null, sync: {},
    result: null, demo: false, win: null, chart: 'k', sel: null, records: null, bad: 0, full: {}, picked: [],
    mode: 'fill', rule: null, ruleErr: null, examples: null, exErr: null, py: null, run: null, one: null, mv: null };

  function ruleDetail(r) {
    const p = r.params; if (r.template === 'python') return '写 Python';
    return {
      ma_cross: p.short + ' 日和 ' + p.long + ' 日' + (p.max_days ? '，最多拿 ' + p.max_days + ' 天' : ''),
      grid: '每跌 ' + p.step + '% 买一份、每涨 ' + p.step + '% 卖一份，最多 ' + p.units + ' 份',
      donchian: '创 ' + p.buy_days + ' 天新高买、破 ' + p.sell_days + ' 天新低卖',
      price_ma: '高于 ' + p.days + ' 日均线买、低于卖',
      rsi: p.days + ' 日强弱指标低于 ' + p.low + ' 买、高于 ' + p.high + ' 卖',
      boll: p.days + ' 日均线 ± ' + p.width + ' 倍波动',
      momentum: '近 ' + p.days + ' 天涨超 ' + p.up + '% 买、跌超 ' + p.down + '% 卖',
      streak: '连跌 ' + p.down_days + ' 天买、连涨 ' + p.up_days + ' 天卖',
      dca: '每 ' + p.every + ' 个交易日买一份，最多 ' + p.times + ' 份',
    }[r.template] || '没有可以改的数字';
  }
  const TPL = {
    ma_cross: '均线交叉', grid: '网格', buy_hold: '一直拿着',
    donchian: '突破新高', price_ma: '站上均线', rsi: '超跌反弹',
    boll: '布林带', momentum: '顺势追涨', streak: '连跌连涨', dca: '定期定投',
  };
  const recTitle = (r) => (r.template === 'python' ? r.name : TPL[r.template] + ' · ' + r.name + (isFut(r) ? (short(r) ? ' 做空' : ' 做多') : ''));

  // ---------- 外框 ----------
  const ROUTES = ['data', 'rules', 'results', 'records'];
  const NAMES = { data: '数据', rules: '搭规则', results: '看结果', records: '我的记录' };
  const route = () => { const r = location.hash.replace('#/', ''); return ROUTES.includes(r) ? r : 'data'; };
  const mainTables = () => S.app.tables.filter((t) => !t.aux);
  const rulesSub = () => (S.mode === 'fill' ? (S.rule ? TPL[S.rule.template] + ' · ' + S.rule.c.name : '填空或写 Python')
    : S.run && S.run.status === 'running' ? '正在跑，' + (S.run.total ? Math.floor(S.run.done / S.run.total * 100) : 0) + '%' : 'Python' + (S.py ? ' · ' + S.py.name : ''));
  const renderNavSub = () => { const el = $('#nav a:nth-child(2) .sub'); if (el) el.textContent = rulesSub(); }; // 只换字，不重画
  function renderNav() {
    const r = route(), n = S.app ? mainTables().length : 0;
    const sub = { data: n ? n + ' 张表' : '还没有数据', rules: rulesSub(), results: S.result ? '总收益 ' + pct(S.result.sum.ret, true) : '还没跑过',
      records: (S.app ? S.app.records : 0) + ' 条' };
    $('#nav').innerHTML = ROUTES.map((k, i) =>
      '<a href="#/' + k + '" title="快捷键 ' + MOD + ' + ' + (i + 1) + '"' + (k === r ? ' aria-current="page"' : '') + '><span class="step" aria-hidden="true">' + (i + 1) + '</span><span class="lbl">' + NAMES[k] + '</span><span class="sub">' + esc(sub[k]) + '</span></a>').join('');
    status(false);
  }
  // 这一页用的是示例数据时，不写用户自己的数据到哪天
  function status(sample) {
    const n = S.app ? mainTables().length : 0, last = n ? mainTables().map((t) => (t.last || '').slice(0, 10)).sort().pop() : '';
    $('#status-left').textContent = (n ? n + ' 张表' : '还没有导入数据') + (sample ? ' · 这一页用的是示例数据' : last ? ' · 数据到 ' + last : '') + ' · ' + MOD + ' + 1–4 换页';
  }
  function head(title, lead, acts, sample) {
    status(sample);
    $('#page-head').innerHTML = '<div class="titles"><h1>' + title + ' ' + (sample ? SAMPLE : '') + '</h1><p class="lead">' + lead + '</p></div><div class="acts">' + (acts || '') + '</div>';
  }
  function render() {
    const r = route();
    renderNav();
    document.title = NAMES[r] + ' · 知数回测';
    const c = $('#content'); c.onclick = c.onchange = c.onkeydown = c.oninput = null; $('#page-head').onclick = null;
    if (S.error) {
      head(NAMES[r], '', '');
      c.innerHTML = '<div class="panel cmp-empty" role="alert"><p style="font-size:16px;color:var(--text)">页面打不开</p><p style="margin:8px 0 16px">' + esc(S.error) + '。</p><button class="btn primary" type="button">再试一次</button></div>';
      c.onclick = (e) => { if (e.target.closest('button')) start(); };
      return;
    }
    ({ data: renderData, rules: renderRules, results: renderResults, records: renderRecords })[r]();
  }
  window.addEventListener('hashchange', () => { render(); $('#content').scrollTop = 0; $('#main').focus({ preventScroll: true }); });

  // 主题
  const isDark = () => (document.documentElement.dataset.theme ? document.documentElement.dataset.theme === 'dark' : matchMedia('(prefers-color-scheme: dark)').matches);
  function applyThemeBtn() {
    const dark = isDark();
    $('#theme-btn').innerHTML = ic(dark ? 'sun' : 'moon') + '<span>' + (dark ? '浅色' : '深色') + '</span>';
    $('#theme-btn').setAttribute('aria-label', dark ? '换成浅色' : '换成深色');
    $$('meta[name="theme-color"]').forEach((m) => (m.content = dark ? '#0f1318' : '#f7f8fa'));
  }
  $('#theme-btn').addEventListener('click', () => {
    document.documentElement.dataset.theme = isDark() ? 'light' : 'dark';
    try { localStorage.setItem('zs-theme', document.documentElement.dataset.theme); } catch (e) { /* 存不了就只管这一次 */ }
    applyThemeBtn();
  });
  matchMedia('(prefers-color-scheme: dark)').addEventListener('change', applyThemeBtn);
  $('#gloss-btn').addEventListener('click', () => $('#dlg-gloss').showModal());
  $$('kbd.mod').forEach((k) => (k.textContent = MOD));

  // 提示条
  function toast(msg, action, focusIt) {
    const el = document.createElement('div');
    el.className = 'toast';
    el.innerHTML = '<span>' + esc(msg) + '</span>' + (action ? '<button class="btn sm" type="button">' + action.label + '</button>' : '') +
      '<button class="btn sm ghost t-x" type="button" aria-label="关闭提示">' + ic('x') + '</button>';
    $('#toasts').appendChild(el);
    let done = false, timer = null, left = action ? 12000 : 5000, t0 = 0;
    const close = () => {
      if (done) return;
      done = true; clearTimeout(timer);
      const had = el.contains(document.activeElement);
      el.remove();
      if (had && focusIt) { const t = focusIt(); t && t.focus(); }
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
  const oops = (e) => toast(e.message + '。');
  function sure(title, text, go) {
    const d = $('#dlg-sure');
    $('#sure-title').textContent = title; $('#sure-text').textContent = text; $('#sure-go').textContent = go;
    d.returnValue = '';
    return new Promise((ok) => { d.onclose = () => ok(d.returnValue === 'ok'); d.showModal(); });
  }

  // ---------- 1 数据 ----------
  function renderData() {
    const T = mainTables(), has = S.app.tables.length > 0, svc = !!S.app.service;
    head('数据', has ? '所有行情表均存在本机 DuckDB，策略与数据永不上传。' : '100% 免费开源 · 30 秒开箱即用，或直接导入本地 Parquet / CSV / 数据包。', hasOwn() ? '<a class="btn primary" href="#/rules">数据就绪，去搭规则 ' + ic('arrow') + '</a>' : '', has && T.every((t) => t.sample));
    if (svc) {
      $('#content').innerHTML = '<div class="data-grid"><div class="col">' + dropBox(has) + (S.report ? reportPanel(S.report) : '') + (has ? tablesPanel(T) : '') + '</div><div class="col">' + keyPanel() + '</div></div>';
    } else {
      $('#content').innerHTML = '<div class="data-grid solo"><div class="col">' + dropBox(has) + (S.report ? reportPanel(S.report) : '') + (has ? tablesPanel(T) : '') +
        '<details class="service-fold"><summary>' + ic('chev') + '<span>关于数据格式与自动增量同步（可选）</span></summary><div><p class="small muted">支持直接拖入任意标准 OHLCV <code>.parquet</code> / <code>.csv</code> 文件（自动识别日期、代码与开高低收量），同时原生兼容知数星耀（<code>dk.dreamotech.cn</code>）标准历史数据包（<code>.zip</code>）。无需 Key 即可纯离线使用全部回测功能。</p></div></details></div></div>';
    }
    bindData();
    if (S.app.key_tail && !S.grants && !S.grantErr) loadGrants();
  }
  function dropBox(small) {
    if (S.busy) {
      return '<div class="drop' + (small ? '' : ' big') + '" id="drop" role="status"><div class="ico" aria-hidden="true">' + ic('refresh', 'spin') + '</div><div class="txt"><strong>' + esc(S.busy.title) + '…</strong><p>' + esc(S.busy.text) + '</p></div></div>';
    }
    const demo = '<button class="btn' + (small ? ' ghost' : ' primary lg') + '" type="button" data-act="demo">' + (small ? '' : ic('bolt')) + (small ? '用示例数据跑一次' : '用示例数据立刻跑一次回测') + '</button>';
    const pick = '<button class="btn' + (small ? '' : ' lg') + '" type="button" data-act="pick">' + ic('upload') + (small ? '导入数据…' : '导入本地 Parquet / CSV / ZIP…') + '</button>';
    if (small) {
      return '<div class="drop" id="drop"><div class="ico" aria-hidden="true">' + ic('upload') + '</div>' +
        '<div class="txt"><strong>拖入本地数据文件（.zip / .parquet / .csv）</strong><p>原生识别标准 OHLCV Parquet/CSV 与知数标准数据包（.zip），分钟数据包可按年份和代码按需导入。</p></div><div class="acts">' + pick + demo + '</div></div>';
    }
    return '<div class="hero-card" id="drop"><div class="hero-top"><h2 class="hero-title">30 秒开箱即用，看清策略真实收益与摩擦损耗</h2>' +
      '<p class="hero-sub">无需配环境、无需先找数据。点一下立刻用内置示例数据跑完一次完整回测，2 秒直出净值曲线、回撤分布、空仓率与交易摩擦成本拆解；或直接把你的 Parquet / CSV / ZIP 拖进来。</p></div>' +
      '<div class="hero-acts">' + demo + pick + '<a class="btn lg ghost" href="#/rules">' + ic('rule') + '直接去搭规则</a></div>' +
      '<div class="hero-pillars">' +
      '<div class="pillar"><span class="p-ico" aria-hidden="true">' + ic('lock') + '</span><div><b>纯本地零上传</b><span>DuckDB 引擎在你的电脑上极速计算，策略与数据完全私有</span></div></div>' +
      '<div class="pillar"><span class="p-ico" aria-hidden="true">' + ic('check') + '</span><div><b>A 股 & ETF 真实核账</b><span>完整还原 T+1、涨跌停排队、印花税、佣金与滑点摩擦</span></div></div>' +
      '<div class="pillar"><span class="p-ico" aria-hidden="true">' + ic('code') + '</span><div><b>100% 免费开源</b><span>Apache-2.0 许可，零付费墙，支持 10 套模板与 Python 策略</span></div></div>' +
      '</div>' +
      '<p class="eco-note">' + ic('data') + '<span>原生支持标准 OHLCV <code>.parquet</code> / <code>.csv</code> 及知数星耀（<code>dk.dreamotech.cn</code>）标准历史时间序列包</span></p></div>';
  }
  function reportPanel(R) {
    const close = '<button class="btn sm ghost" type="button" data-act="report-x" aria-label="收起导入结果">' + ic('x') + '</button>';
    if (R.error) return '<section class="panel report" role="alert"><div class="panel-h"><h2 class="grow">没有导入</h2>' + close + '</div><div class="panel-b"><p class="err">' + ic('alert') + '<span>' + (R.file ? '「' + esc(R.file) + '」：' : '') + esc(R.error) + '。</span></p></div></section>';
    const li = R.tables.map((t) => '<li>' + esc(t.label) + '：新增 ' + nf.format(t.rows_added) + ' 行，现在共 ' + nf.format(t.rows_total) + ' 行' +
      (t.conflicts ? '；有 ' + nf.format(t.conflicts) + ' 行和以前的不一样，留下了版本新的' : '') +
      (t.gaps.length ? '；中间缺 ' + t.gaps.length + ' 个交易日（' + t.gaps.slice(0, 5).join('、') + (t.gaps.length > 5 ? ' 等' : '') + '）' : '') + '</li>').join('');
    return '<section class="panel report" aria-labelledby="rep-h"><div class="panel-h"><h2 id="rep-h" class="grow">导入结果</h2><span class="hint">' + esc(R.package) + (R.partial ? ' · 只导了选中的部分' : '') + '</span>' + close + '</div><div class="panel-b">' +
      (li ? '<ul>' + li + '</ul>' : '<p class="small muted">这个数据包里的内容以前都导入过了，没有重复导入。</p>') +
      (R.skipped.length ? '<details class="how" style="margin-top:8px"><summary>' + ic('chev') + '有 ' + R.skipped.length + ' 条说明</summary><div><ul>' + R.skipped.map((s) => '<li>' + esc(s) + '</li>').join('') + '</ul></div></details>' : '') + '</div></section>';
  }
  function tableRow(t) {
    const open = S.preview && S.preview.id === t.id;
    const span = t.first ? '，<span class="nw">' + esc(t.first.slice(0, 10)) + '</span> 到 <span class="nw">' + esc(t.last.slice(0, 10)) + '</span>' : '';
    return '<tr' + (open ? ' class="open"' : '') + '><td><div class="name">' + esc(t.label) + (t.runnable || t.aux ? '' : ' <span class="tag outline">先只能查看</span>') + (t.sample ? ' ' + SAMPLE : '') + '</div>' +
      '<div class="desc">' + (t.codes ? nf.format(t.codes) + ' ' + t.unit : '不分代码') + span + '</div></td>' +
      '<td class="n num">' + nf.format(t.rows) + ' 行</td><td class="small muted nw">' + size(t.bytes) + '</td>' +
      '<td class="acts"><button class="btn sm" type="button" data-prev="' + esc(t.id) + '" aria-expanded="' + !!open + '">' + (open ? '收起' : '预览') + '</button> ' +
      '<button class="btn sm ghost" type="button" data-exp="' + esc(t.id) + '"' + (S.busy ? ' disabled' : '') + '>' + ic('download') + '导出</button>' +
      (t.aux ? '' : ' <button class="btn sm ghost" type="button" data-del="' + esc(t.id) + '"' + (S.busy ? ' disabled' : '') + ' aria-label="移除 ' + esc(t.label) + '">' + ic('trash') + '</button>') + '</td></tr>' +
      (open ? '<tr class="preview-row"><td colspan="4">' + previewHtml(t, S.preview.data) + '</td></tr>' : '');
  }
  function tablesPanel(T) {
    const aux = S.app.tables.filter((t) => t.aux);
    const table = (rows, hide) => '<table class="grid tables"><thead' + (hide ? ' class="sr-only"' : '') + '><tr><th>表</th><th class="n">行数</th><th>占用</th><th class="n"><span class="sr-only">操作</span></th></tr></thead><tbody>' + rows.map(tableRow).join('') + '</tbody></table>';
    const auxOpen = S.preview && aux.some((t) => t.id === S.preview.id);
    return '<section class="panel" aria-labelledby="tbl-h"><div class="panel-h"><h2 id="tbl-h" class="grow">已经导入的表</h2><span class="hint">' + T.length + ' 张 · 一共占用 ' + size(S.app.size) + '</span></div>' +
      (T.length ? table(T) : '<div class="panel-b"><p class="small muted">还没有行情表，只有下面的配套表。</p></div>') +
      (aux.length ? '<details class="how aux"' + (auxOpen || S.auxOpen ? ' open' : '') + '><summary>' + ic('chev') + '另外 ' + aux.length + ' 张配套表，回测时自动用到</summary><div class="aux-b">' + table(aux, true) + '</div></details>' : '') + '</section>';
  }
  function previewHtml(t, d) {
    if (!d) return '<div class="preview plain"><p class="small muted" role="status">正在读取…</p></div>';
    const foot = (txt) => '<div class="preview-foot"><span>' + txt + '</span><button class="btn sm" type="button" data-exp="' + esc(t.id) + '"' + (S.busy ? ' disabled' : '') + '>' + ic('download') + '导出这张表（CSV）</button></div>';
    if (d.columns) {
      return '<div class="preview plain"><div><table class="grid"><thead><tr>' + d.columns.map((c) => '<th>' + esc(c) + '</th>').join('') + '</tr></thead><tbody>' +
        d.rows.map((r) => '<tr>' + r.map((v) => '<td class="num">' + (v == null ? '—' : esc(v)) + '</td>').join('') + '</tr>').join('') + '</tbody></table></div>' +
        foot('只列出最后 ' + d.rows.length + ' 行' + (d.more ? '，还有 ' + d.more + ' 列没列出来' : '') + '。') + '</div>';
    }
    const n = (v) => (v == null ? '—' : nfv.format(v)), what = d.minute ? '分钟' : '天', bars = d.bars.filter((b) => b.slice(1, 5).every((v) => v != null));
    const rows = d.bars.slice(-6).map((b) => '<tr><td class="num">' + esc(b[0].slice(0, 16)) + '</td>' + b.slice(1, 5).map((v) => '<td class="n">' + n(v) + '</td>').join('') + '<td class="n">' + (b[5] ? nf.format(b[5]) : '—') + '</td></tr>').join('');
    return '<div class="preview"><div><table class="grid"><caption class="sr-only">' + esc(d.name) + ' 最后 6 ' + what + '</caption><thead><tr><th>' + (d.minute ? '时间' : '日期') + '</th><th class="n">开盘</th><th class="n">最高</th><th class="n">最低</th><th class="n">收盘</th><th class="n">成交量</th></tr></thead><tbody>' + rows + '</tbody></table></div>' +
      '<div class="kbox"><div class="cap"><span>' + esc(d.name) + '</span><span>最近 ' + d.bars.length + ' ' + what + '</span></div>' + kline(d.name, bars) + '<div class="cap"><span>空心：收盘比开盘高</span><span>实心：收盘比开盘低</span></div></div>' +
      foot('只列出 ' + esc(d.name) + ' 的最后 6 ' + what + '。' + (t.codes > 1 ? '这张表里还有 ' + nf.format(t.codes - 1) + ' 只。' : '')) + '</div>';
  }
  function kline(name, bars) {
    const W = 240, H = 104, pad = 4;
    const lo = Math.min(...bars.map((b) => b[3])), hi = Math.max(...bars.map((b) => b[2])), bw = (W - pad * 2) / bars.length;
    const y = (v) => pad + (hi - v) / (hi - lo || 1) * (H - pad * 2);
    const g = bars.map((b, i) => {
      const x = pad + i * bw + bw / 2, up = b[4] >= b[1], col = up ? 'var(--up)' : 'var(--down)', t = y(Math.max(b[1], b[4])), bt = y(Math.min(b[1], b[4]));
      return '<line x1="' + x.toFixed(1) + '" x2="' + x.toFixed(1) + '" y1="' + y(b[2]).toFixed(1) + '" y2="' + y(b[3]).toFixed(1) + '" stroke="' + col + '"/><rect x="' + (x - bw * 0.35).toFixed(1) + '" y="' + t.toFixed(1) + '" width="' + (bw * 0.7).toFixed(1) + '" height="' + Math.max(1, bt - t).toFixed(1) + '" fill="' + (up ? 'var(--surface)' : col) + '" stroke="' + col + '"/>';
    }).join('');
    return '<svg viewBox="0 0 ' + W + ' ' + H + '" width="100%" role="img" aria-label="' + esc(name) + ' 最近的 K 线">' + g + '</svg>';
  }

  // Key
  function keyPanel() {
    const A = S.app;
    let body, tag = '<span class="tag">还没填 Key</span>';
    if (!A.service) {
      tag = '<span class="tag">还没接上</span>';
      body = '<div class="panel-b"><p class="small muted">以后在这里填 Key，软件会自动补上每天的新数据。这个版本还没有接上数据服务，所以先不能填。</p><p class="small muted" style="margin-top:8px">导入数据包和看例子都不需要 Key，也不联网。</p></div>';
    } else if (!A.key_tail || S.keyEdit) {
      body = '<div class="panel-b"><label class="field" for="key-in">' + (S.keyEdit ? '粘贴新的 Key。保存之前，旧的 Key 照常能用' : '把 Key 粘贴进来，只需要一次') + '</label>' +
        '<div class="key-row" style="margin-top:4px"><input type="password" id="key-in" name="data-key" autocomplete="off" spellcheck="false" placeholder="例如 zsdk_…" aria-describedby="key-help">' +
        '<button class="btn ghost" type="button" data-act="key-eye" aria-label="显示 Key" aria-pressed="false">' + ic('eye') + '</button>' +
        '<button class="btn primary" type="button" data-act="key">保存 Key</button>' + (S.keyEdit ? '<button class="btn" type="button" data-act="key-cancel">取消</button>' : '') + '</div>' +
        '<p class="xs muted" id="key-help" style="margin-top:8px" aria-live="polite">第一次用会先请你看一下数据条款。没有 Key 也能用：导入数据包不需要 Key。</p>' +
        '<p class="keynote">' + ic('lock') + '<span>Key 会保存在' + VAULT + '里，不会写进软件的文件。</span></p></div>';
    } else {
      tag = S.grants ? '<span class="tag blue">' + ic('check') + '已连接</span>' : '<span class="tag">已存 Key</span>';
      const on = S.grants ? S.grants.filter((g) => g.state === '可以更新') : [];
      body = '<div class="panel-b"><div class="key-row"><span class="mask" aria-label="已保存的 Key，只显示最后 4 位">zsdk_••••••••' + esc(A.key_tail) + '</span>' +
        '<button class="btn sm" type="button" data-act="key-change">更换</button><button class="btn sm ghost" type="button" data-act="key-remove">移除</button></div>' +
        '<p class="keynote">' + ic('lock') + '<span>Key 保存在' + VAULT + '里，不会写进软件的文件，这里也只显示最后 4 位。</span></p></div>' +
        (S.grantErr ? '<div class="panel-b" style="border-top:1px solid var(--border)"><p class="err" role="alert">' + ic('alert') + '<span>' + esc(S.grantErr) + '。<button class="btn link" type="button" data-act="grants">再试一次</button></span></p></div>'
          : !S.grants ? '<div class="panel-b" style="border-top:1px solid var(--border)"><p class="small muted" role="status">正在查这把 Key 能用哪些数据…</p></div>'
            : '<div class="panel-h" style="border-top:1px solid var(--border)"><h3 class="grow small">这把 Key 能更新的数据（' + on.length + ' / ' + S.grants.length + ' 类）</h3>' + (on.length ? '<button class="btn sm" type="button" data-upd="*"' + (S.busy ? ' disabled' : '') + '>' + ic('refresh') + '全部更新</button>' : '') + '</div><ul class="kinds">' + S.grants.map(grantRow).join('') + '</ul>');
    }
    return '<section class="panel" aria-labelledby="key-h"><div class="panel-h"><h2 id="key-h" class="grow">数据服务</h2>' + tag + '</div>' + body + '</section>';
  }
  function grantRow(g) {
    const ok = g.state === '可以更新', r = S.sync[g.scope];
    const why = { '没有开通': '这把 Key 没有包含这类数据，所以不能下载。', '已到期': '到期时间：' + (g.expires_at || ''), '暂未开放': '数据服务还没有开放这一类。', '还不支持': '软件还不能自动更新这一类，请导入数据包。' }[g.state];
    const meta = ok ? (g.to ? '到 ' + g.to : '数据库里还没有') + (r ? ' · ' + r.state + (r.rows_added ? '，新增 ' + nf.format(r.rows_added) + ' 行' : '') + (r.message ? '<br>' + esc(r.message) : '') : '') : esc(why);
    return '<li' + (ok ? '' : ' class="off"') + '><span class="k-name">' + esc(g.name) + (ok ? '' : ' <span class="tag">' + g.state + '</span>') + '</span><span class="k-meta">' + meta + '</span><span class="k-act">' +
      (ok ? '<button class="btn sm ghost" type="button" data-upd="' + esc(g.scope) + '"' + (S.busy ? ' disabled' : '') + ' aria-label="更新 ' + esc(g.name) + '">更新</button>' : '') + '</span></li>';
  }
  const redraw = (r) => { if (route() === (r || 'data')) render(); else renderNav(); };
  async function loadGrants() {
    try {
      const d = await call('/api/grants');
      S.grants = d.grants; S.grantErr = null;
    } catch (e) { S.grantErr = e.message; }
    redraw();
  }
  function askTerms(version) {
    const d = $('#dlg-terms'), ok = $('#terms-ok'), go = $('#terms-go');
    $('#terms-ver').textContent = version;
    ok.checked = false; go.disabled = true; d.returnValue = '';
    ok.onchange = () => (go.disabled = !ok.checked);
    return new Promise((done) => { d.onclose = () => done(d.returnValue === 'ok' && ok.checked); d.showModal(); });
  }
  async function saveKey(btn) {
    const inp = $('#key-in'), v = inp.value.trim();
    const bad = (m) => { inp.setAttribute('aria-invalid', 'true'); $('#key-help').textContent = m; inp.focus(); };
    if (!v) return bad('先把 Key 粘贴到上面的框里。Key 以 zsdk_ 开头。');
    btn.disabled = true; btn.textContent = '正在检查…';
    try {
      let r = await call('/api/key', { key: v });
      if (r.need_terms !== undefined) {
        if (!(await askTerms(r.need_terms))) {
          btn.disabled = false; btn.textContent = '保存 Key';
          toast(S.app.key_tail ? '没有同意条款，新 Key 没有保存，旧的 Key 照常能用。' : '没有同意条款，Key 没有保存。导入数据包照样能用。'); return;
        }
        r = await call('/api/key', { key: v, accept: r.need_terms });
      }
      S.app.key_tail = r.key_tail; S.keyEdit = false; S.grants = S.grantErr = null; S.sync = {};
      redraw(); toast('Key 已保存到' + VAULT + '。');
    } catch (e) { btn.disabled = false; btn.textContent = '保存 Key'; bad(e.message + '。'); }
  }

  // 后台任务：每半秒问一次做完没有
  async function follow(job) {
    const label = () => { S.busy = { title: job.title, text: job.text || '可以先看别的页面，做完会告诉你。' }; };
    label(); redraw();
    try {
      while (job.status === 'running') {
        await new Promise((r) => setTimeout(r, 500));
        const was = job.text;
        job = await call('/api/job?id=' + job.id);
        if (job.text !== was) { label(); redraw(); }
      }
    } catch (e) { job = { status: 'error', error: e.message }; }
    S.busy = null; S.preview = null; const own = hasOwn();
    try { S.app = await call('/api/state'); if (!own && hasOwn()) S.rule = null; } catch (e) { S.error = e.message; }
    return job;
  }
  async function importFile(f) {
    if (S.busy) return;
    if (!/\.zip$/i.test(f.name)) { S.report = { file: f.name, error: '现在只能导入我们的数据包（.zip）。CSV、Excel 表格还不支持' }; redraw(); return; }
    S.report = null; S.busy = { title: '正在读取文件', text: f.name }; redraw();
    let up, pick = {};
    try {
      up = await call('/api/upload?name=' + encodeURIComponent(f.name), f, true);
      S.busy = null; redraw();
      if (up.minute) {
        pick = await askMinutes(up);
        if (!pick) { call('/api/upload/cancel', { upload: up.upload }).catch(() => {}); return; }
      }
      const job = await follow(await call('/api/import', Object.assign({ upload: up.upload }, pick)));
      S.report = job.status === 'done' ? job.result : { file: f.name, error: job.error };
    } catch (e) { S.busy = null; S.report = { file: f.name, error: e.message }; }
    redraw();
    if (route() !== 'data') toast(S.report.error ? '「' + f.name + '」没有导入：' + S.report.error + '。' : '「' + f.name + '」导入完成。', { label: '去看看', run: () => (location.hash = '#/data') });
  }
  // 分钟包：先选年份和代码，看到大约占多少再导
  function askMinutes(up) {
    const d = $('#dlg-mins'), years = new Set(up.years.slice(-1)), codes = new Set(up.codes.length <= 12 ? up.codes : []);
    const pick = () => ({ upload: up.upload, years: years.size === up.years.length ? null : [...years], codes: codes.size === up.codes.length ? null : [...codes] });
    $('#mins-file').textContent = up.name;
    const box = (name, v, on, txt) => '<label class="check"><input type="checkbox" name="' + name + '" value="' + esc(v) + '"' + (on ? ' checked' : '') + '> ' + esc(txt) + '</label>';
    $('#mins-years-l').innerHTML = up.years.length ? up.years.map((y) => box('y', y, years.has(y), y + ' 年')).join('') : '<p class="small muted">这个包没有按年份分开，会全部导入。</p>';
    $('#mins-find').hidden = up.codes.length <= 12; $('#mins-find').value = '';
    $('.mins-all').hidden = !up.codes.length;
    const list = () => {
      const f = $('#mins-find').value.trim().toUpperCase(), hit = up.codes.filter((c) => c.toUpperCase().includes(f));
      $('#mins-codes-l').innerHTML = !up.codes.length ? '<p class="small muted">这个包不能按代码挑，会全部导入。</p>'
        : hit.slice(0, 100).map((c) => box('c', c, codes.has(c), c)).join('') + (hit.length > 100 ? '<p class="xs faint">还有 ' + nf.format(hit.length - 100) + ' 个没列出来，输入代码查找。</p>' : hit.length ? '' : '<p class="small muted">没有找到。</p>');
    };
    let seq = 0;
    const calc = async () => {
      const go = $('#mins-go'), mine = ++seq, ok = (years.size || !up.years.length) && (codes.size || !up.codes.length);
      go.disabled = true;
      $('#mins-n').textContent = '已选 ' + nf.format(codes.size) + ' / ' + nf.format(up.codes.length);
      $('#mins-hint').textContent = ok ? '正在估算…' : '至少选一年和一个代码';
      if (!ok) { $('#mins-size').textContent = '—'; $('#mins-free').textContent = ''; return; }
      try {
        const r = await call('/api/inspect', pick());
        if (mine !== seq) return;
        const full = r.bytes >= r.free;
        $('#mins-size').textContent = (r.bytes >= 1e6 ? '约 ' : '') + size(r.bytes); $('#mins-free').textContent = '（这台电脑还剩 ' + size(r.free) + '）';
        $('#mins-hint').textContent = full ? '剩余空间不够，请少选一些' : '大约 ' + nf.format(r.rows) + ' 行';
        go.disabled = full;
      } catch (e) { if (mine === seq) $('#mins-hint').textContent = e.message; }
    };
    d.oninput = (e) => {
      const t = e.target, set = t.name === 'y' ? years : codes, v = t.name === 'y' ? +t.value : t.value;
      if (t.name === 'find') { list(); return; }
      if (t.checked) set.add(v); else set.delete(v);
      calc();
    };
    $('#mins-find').onkeydown = (e) => { if (e.key === 'Enter') e.preventDefault(); }; // 回车是查找，不是导入
    $('#mins-all').onclick = () => { up.codes.forEach((c) => codes.add(c)); list(); calc(); };
    $('#mins-none').onclick = () => { codes.clear(); list(); calc(); };
    list(); calc(); d.returnValue = '';
    return new Promise((done) => { d.onclose = () => { seq++; done(d.returnValue === 'ok' ? pick() : null); }; d.showModal(); });
  }
  async function exportTable(id) {
    try {
      const job = await follow(await call('/api/table/export', { table: id }));
      redraw();
      if (job.status !== 'done') throw new Error(job.error);
      toast('已导出「' + job.result.file + '」，放在「下载」文件夹里。', { label: '打开所在文件夹', run: () => call('/api/table/reveal', {}).catch(oops) });
    } catch (e) { oops(e); }
  }
  async function removeTable(id) {
    const t = S.app.tables.find((x) => x.id === id);
    if (!(await sure('移除「' + t.label + '」？', '会从软件里删掉这张表的 ' + nf.format(t.rows) + ' 行。你手里的数据包文件不受影响，以后还能再导入。', '移除'))) return;
    try {
      await call('/api/table/delete', { table: id });
      S.app = await call('/api/state'); S.preview = null; redraw(); toast('已移除「' + t.label + '」。');
    } catch (e) { oops(e); }
  }
  async function sync(scope) {
    try {
      const job = await follow(await call('/api/sync', scope === '*' ? {} : { scopes: [scope] }));
      if (job.need_terms !== undefined) {
        redraw();
        if (await askTerms(job.need_terms)) { await call('/api/key', { accept: job.need_terms }); return sync(scope); }
        toast('没有同意条款，没有更新。'); return;
      }
      if (job.status !== 'done') throw new Error(job.error);
      job.result.forEach((r) => (S.sync[r.scope] = r));
      await loadGrants();
      const n = job.result.reduce((a, r) => a + r.rows_added, 0), err = job.result.find((r) => r.state === '出错');
      toast(err ? '有的没有更新成功：' + err.name + '，' + err.message + '。' : n ? '更新完成，新增 ' + nf.format(n) + ' 行。' + (job.result.some((r) => r.message) ? '中间有些日子没补上，原因写在「数据服务」那一栏。' : '') : '已经是最新的，没有新数据。');
    } catch (e) { redraw(); oops(e); }
  }
  function bindData() {
    const c = $('#content');
    c.onclick = async (e) => {
      const b = e.target.closest('button'); if (!b) return;
      const a = b.dataset.act;
      if (a === 'demo') return runDemo(b);
      if (a === 'pick') return $('#file-in').click();
      if (a === 'report-x') { S.report = null; render(); return; }
      if (a === 'key') return saveKey(b);
      if (a === 'key-change') { S.keyEdit = true; render(); $('#key-in').focus(); return; }
      if (a === 'key-cancel') { S.keyEdit = false; render(); $('[data-act="key-change"]').focus(); return; }
      if (a === 'key-eye') { const i = $('#key-in'), show = i.type === 'password'; i.type = show ? 'text' : 'password'; b.setAttribute('aria-pressed', show); b.setAttribute('aria-label', show ? '隐藏 Key' : '显示 Key'); return; }
      if (a === 'key-remove') {
        if (!(await sure('移除 Key？', '会从' + VAULT + '里删掉这把 Key。已经下载的数据还在，要更新时再粘贴一次。', '移除'))) return;
        try { await call('/api/key/forget', {}); S.app.key_tail = null; S.grants = S.grantErr = null; render(); toast('Key 已从' + VAULT + '移除。'); } catch (err) { oops(err); }
        return;
      }
      if (a === 'grants') { S.grantErr = null; render(); return; }
      if (b.dataset.upd) return sync(b.dataset.upd);
      if (b.dataset.exp) return exportTable(b.dataset.exp);
      if (b.dataset.del) return removeTable(b.dataset.del);
      if (b.dataset.prev) {
        const id = b.dataset.prev, focus = () => { const n = $('[data-prev="' + id + '"]'); n && n.focus(); };
        if (S.preview && S.preview.id === id) { S.auxOpen = !!b.closest('.aux'); S.preview = null; render(); focus(); return; }
        const mine = S.preview = { id, data: null }; render(); focus();
        try { mine.data = await call('/api/table?table=' + encodeURIComponent(id)); } catch (err) { if (S.preview === mine) S.preview = null; oops(err); }
        redraw(); focus();
      }
    };
    c.onkeydown = (e) => { const b = $('[data-act="key"]'); if (e.key === 'Enter' && e.target.id === 'key-in' && !b.disabled) saveKey(b); };
    const drop = $('#drop');
    drop.ondragover = (e) => { e.preventDefault(); if (!S.busy) drop.classList.add('over'); };
    drop.ondragleave = () => drop.classList.remove('over');
    drop.ondrop = (e) => { e.preventDefault(); drop.classList.remove('over'); const f = e.dataTransfer.files[0]; if (f) importFile(f); };
  }
  $('#file-in').addEventListener('change', (e) => { const f = e.target.files[0]; if (f) importFile(f); e.target.value = ''; });
  // 拖到虚线框外面时，不让浏览器把文件打开
  ['dragover', 'drop'].forEach((t) => window.addEventListener(t, (e) => e.preventDefault()));

  // ---------- 2 搭规则 ----------
  const KINDS = { stock: 'A股', etf: 'ETF', cb: '可转债', future: '股指期货', index: '指数' };
  const LOT = { stock: 100, etf: 100, cb: 10 };
  const FEES = { stock: { rate: 2.5, min: 5, slip: 0.1 }, etf: { rate: 2.5, min: 5, slip: 0.1 }, cb: { rate: 1, min: 1, slip: 0.1 }, future: { rate: 0.23, min: 0, slip: 1 } };
  const GLOSS = { etf: 'ETF：像股票一样在交易所买卖的基金。', cb: '可转债：一种债券，以后可以换成公司的股票。', future: '主力连续合约：每段时间交易最多的那个合约，按时间接成一条连续的价格。' };
  const BLURB = {
    ma_cross: '短的平均价穿过长的平均价时买卖', grid: '跌一截买一份，涨一截卖一份', buy_hold: '第一天买入，之后什么都不做',
    donchian: '创近几天新高买入，破新低卖出', price_ma: '价格站上均线买入，跌破卖出', rsi: '跌得偏多时买入，涨得偏多时卖出',
    boll: '跌破正常波动下沿买，涨破上沿卖', momentum: '近几天涨得够多买，跌得够多卖', streak: '连跌几天后买，连涨几天后卖',
    dca: '隔固定交易日买一份，分批进场',
  };
  const hasOwn = () => S.app.tables.some((t) => t.runnable && t.id !== 'index_daily');
  const hasDaily = () => S.app.tables.some((t) => t.id === 'daily');
  const isF = (R) => R.c.kind === 'future';
  const isShort = (R) => isF(R) && R.template === 'ma_cross' && R.side === 'short';
  const errBox = (msg, style) => '<p class="err" role="alert"' + (style ? ' style="' + style + '"' : '') + '>' + ic('alert') + '<span>' + msg + '</span></p>';
  const findCodes = (q, sample) => call('/api/codes?q=' + encodeURIComponent(q) + '&sample=' + (sample ? 1 : 0));
  const clamp = (d, c) => (d < c.first ? c.first : d > c.last ? c.last : d);
  const back = (d, y) => (+d.slice(0, 4) - y) + (d.slice(4) === '-02-29' ? '-02-28' : d.slice(4)); // 往前几年
  function newRule(c, sample) {
    return { template: 'ma_cross', params: {
      ma_cross: { short: 5, long: 20, max_days: 30 }, grid: { step: 3, units: 10 }, buy_hold: {},
      donchian: { buy_days: 20, sell_days: 10 }, price_ma: { days: 20 }, rsi: { days: 14, low: 30, high: 70 },
      boll: { days: 20, width: 2 }, momentum: { days: 20, up: 5, down: 5 }, streak: { down_days: 3, up_days: 3 },
      dca: { every: 20, times: 12 },
    },
      c, sample, side: 'long', start: c.first, end: c.last, cash: c.kind === 'future' ? 2000000 : 100000, fees: Object.assign({}, FEES[c.kind]) };
  }
  function ruleSpec(R) {
    const params = Object.assign({}, R.params[R.template]);
    if (R.template === 'ma_cross') params.direction = isShort(R) ? 'short' : 'long';
    return { template: R.template, params, code: R.c.code, sample: R.sample, cash: R.cash, start: R.start, end: R.end,
      costs: { commission_rate: R.fees.rate / 10000, min_commission: R.fees.min, slippage: isF(R) ? R.fees.slip : R.fees.slip / 100 } };
  }
  async function loadRule(sample) {
    const old = S.rule;
    try {
      const c = (await findCodes('', sample)).codes.find((x) => x.kind !== 'index');
      if (!c) throw new Error('数据里没有能买卖的股票、ETF、可转债或股指期货');
      const R = newRule(c, sample);
      if (old) Object.assign(R, { template: old.template, params: old.params });
      S.rule = R; S.ruleErr = null;
    } catch (e) { S.ruleErr = e.message; }
    redraw('rules');
  }
  function modeTabs() {
    const t = (k, name, sub) => '<button type="button" role="tab" id="mode-' + k + '" data-mode="' + k + '" aria-selected="' + (S.mode === k) + '" aria-controls="mode-body" tabindex="' + (S.mode === k ? 0 : -1) + '"><b>' + name + '</b><span>' + sub + '</span></button>';
    return '<div class="mode-tabs" role="tablist" aria-label="用哪种方式搭规则">' + t('fill', '填空', '不用写代码') + t('py', '写 Python', '会一点代码，想自己写规则') + '</div>';
  }
  // 有自己的数据以后，才需要选用哪一份
  const dataSeg = (on) => '<div class="seg" role="group" aria-label="用哪份数据">' + [[0, '我的数据'], [1, '示例数据']].map((x) => '<button type="button" data-sample="' + x[0] + '" aria-pressed="' + (!!x[0] === on) + '">' + x[1] + '</button>').join('') + '</div>';
  function renderRules() {
    if (S.mode === 'py') { renderPy(); return; }
    if (S.rule && !S.rule.sample && !hasOwn()) S.rule = null; // 数据表移除了
    const R = S.rule, lead = '挑一个模板，把空格里的数字改成想试的。回测：用过去的数据，看这条规则当时会怎样。', c = $('#content');
    if (!R) {
      head('搭规则', lead, '');
      c.innerHTML = modeTabs() + '<div class="panel cmp-empty" id="mode-body" role="tabpanel" aria-labelledby="mode-fill">' + (S.ruleErr ? '<p role="alert">' + esc(S.ruleErr) + '。</p><button class="btn" style="margin-top:12px" type="button" id="rule-again">再试一次</button>' : '<p role="status">正在读取…</p>') + '</div>';
      if (S.ruleErr) $('#rule-again').onclick = () => { S.ruleErr = null; render(); }; else loadRule(!hasOwn());
      return;
    }
    head('搭规则', lead, '', R.sample);
    const fut = isF(R), f = R.fees, k = R.c.kind;
    const tpls = Object.keys(TPL).map((t) => '<button type="button" class="tpl" role="radio" aria-checked="' + (t === R.template) + '" tabindex="' + (t === R.template ? 0 : -1) + '" data-tpl="' + t + '"><span class="t-name">' + TPL[t] + ic('check') + '</span><span class="t-blurb">' + BLURB[t] + '</span></button>').join('');
    const num = (label, name, v, min, max, step, pre, post, small) => '<label class="field">' + label + '<span class="unit-in">' + pre + '<input type="number" name="' + name + '" min="' + min + '" max="' + max + '" step="' + step + '" value="' + v + '" inputmode="decimal" autocomplete="off">' + post + '</span><small>' + small + '</small></label>';
    const futBox = fut ? '<div class="wide explain"><b>先说清楚股指期货的三件事。</b><br><b>合约乘数</b>：价格每变 1 点，1 手赚或亏多少元。点位乘上它，就是 1 手的合约价值，常在百万元以上。<br><b>保证金</b>：真实交易时只要先交合约价值的一部分，涨跌对本金的影响会放大好几倍。这里每次开 1 手，合约价值不超过手里的钱，方便和一直拿着比较。<br><b>做多 / 做空</b>：做多是价格涨了赚钱；做空是价格跌了赚钱，涨了亏钱。</div>' : '';
    const side = !fut ? '' : R.template === 'ma_cross'
      ? '<div class="field"><span id="side-l">方向</span><div class="seg" role="group" aria-labelledby="side-l">' + [['long', '做多'], ['short', '做空']].map((x) => '<button type="button" data-side="' + x[0] + '" aria-pressed="' + (R.side === x[0]) + '">' + x[1] + '</button>').join('') + '</div></div>'
      : '<div class="field"><span>方向</span><small>这个模板只能做多。</small></div>';
    c.innerHTML = modeTabs() + '<div class="rules-grid" id="mode-body" role="tabpanel" aria-labelledby="mode-fill"><div class="col">' +
      '<section aria-labelledby="s1"><h2 class="sec-title" id="s1"><span class="n" aria-hidden="true">1</span>选一个模板</h2><div class="tpls" role="radiogroup" aria-labelledby="s1">' + tpls + '</div></section>' +
      '<section aria-labelledby="s2"><h2 class="sec-title" id="s2"><span class="n" aria-hidden="true">2</span>把空格填上' + (R.template === 'buy_hold' ? '' : '<span class="faint xs" style="font-weight:400">鼠标放到空格上，或者用 Tab 键移过去，会出现说明</span>') + '</h2>' +
      '<div class="panel"><div class="sentence" id="sentence">' + sentenceHtml(R) + '</div><div id="rule-err"></div><div class="meaning"><h3>这条规则的意思</h3><p id="meaning" aria-live="polite"></p></div></div></section>' +
      '<section aria-labelledby="s3"><h2 class="sec-title" id="s3"><span class="n" aria-hidden="true">3</span>用哪一只、哪段时间、多少钱</h2><div class="panel panel-b"><div class="setup">' +
      '<div class="field"><label for="f-code">买卖哪一只（标的）</label><div class="combo"><input type="text" id="f-code" name="code" role="combobox" aria-expanded="false" aria-controls="code-l" aria-autocomplete="list" autocomplete="off" spellcheck="false" placeholder="输入名称或代码…" value="' + esc(codeText(R.c)) + '">' + ic('chev') + '<ul id="code-l" role="listbox" aria-label="能选的标的" hidden></ul></div>' +
      (hasOwn() ? '<div class="chips">' + dataSeg(R.sample) + '</div>' : '') + '<small>' + (R.sample ? '现在用的是编出来的示例数据。' : '列表来自数据页导入的表。') + '指数不能直接买卖，所以不在这里。' + (GLOSS[k] || '') + '</small></div>' +
      '<div class="field"><span id="date-l">时间段</span><div class="date-row" role="group" aria-labelledby="date-l">' + ['start', 'end'].map((n, i) => '<input type="date" name="' + n + '" aria-label="' + (i ? '结束' : '开始') + '日期" value="' + R[n] + '" min="' + R.c.first + '" max="' + R.c.last + '" autocomplete="off">').join('<span class="faint">到</span>') + '</div>' +
      '<div class="chips"><button type="button" class="btn sm" data-range="0">全部</button><button type="button" class="btn sm" data-range="3">最近 3 年</button><button type="button" class="btn sm" data-range="1">最近 1 年</button></div><div id="date-err"></div></div>' +
      '<label class="field">本金<span class="unit-in"><input type="number" name="cash" min="1000" step="1000" value="' + R.cash + '" inputmode="numeric" autocomplete="off"> 元</span><small>开始时手里有多少钱。钱不够最少要买的数量，就不会成交，跑完会写明差多少。</small></label>' + side + futBox +
      '<div class="wide" id="fees"><details class="adv-fees" id="fees-fold"><summary>' + ic('chev', 'chev') + ic('sliders') + '<span>高级设置：交易成本与滑点</span><span class="fee-chip" id="fee-chip">万分之 ' + f.rate + ' · 最低 ' + f.min + ' 元 · 滑点 ' + f.slip + (fut ? ' 跳' : '%') + '</span></summary><div class="adv-body"><div class="fees">' +
      num('佣金率', 'rate', f.rate, 0, 30, 'any', '万分之 ', '', '交给券商的钱，按成交金额算。万分之 1 就是 1 万元收 1 元。') +
      num('最低佣金', 'min', f.min, 0, 50, 'any', '', ' 元', '一次买卖再小，佣金也至少收这么多。') +
      (k === 'stock' ? '<div class="field">印花税<span class="unit-in" style="min-height:32px;color:var(--text)">卖出时收 0.05%</span><small>按国家规定收，这里不能改。2023-08-28 以前是 0.1%。</small></div>' : '') +
      (fut ? num('滑点', 'slip', f.slip, 0, 10, 1, '', ' 跳', '1 跳是最小的价格变动。开仓、平仓都按差这么多算。') : num('滑点', 'slip', f.slip, 0, 5, 'any', '', ' %', '真实成交价常比看到的价格差一点。买按高一点、卖按低一点算。')) +
      '</div><div id="fee-err"></div></div></details></div></div></div></section></div>' +
      '<aside class="rail" aria-label="开始回测"><div class="panel"><div class="panel-h"><h2 class="grow">准备好了就开始</h2></div><div class="panel-b summary"><dl id="sum"></dl></div>' +
      '<div class="panel-b go" style="border-top:1px solid var(--border)"><button class="btn primary lg" type="button" id="go" title="快捷键 ' + MOD + ' + 回车">开始回测</button><p class="xs faint" id="go-hint" aria-live="polite">' + GO_HINT + '</p></div></div>' +
      '<div class="to-code"><button class="btn" type="button" id="to-py"' + (fut ? ' disabled' : '') + '>' + ic('code') + '变成 Python 代码</button><p class="xs faint">' + (fut ? '股指期货的 Python 写法，这一版还不支持。' : '把这条填空规则变成代码。可以接着改，从这里学起。') + '</p></div>' +
      '<p class="xs faint" style="padding:0 4px">回测只用过去的数据，算的是「当时如果这样做会怎样」。</p></aside></div>';
    checkRule(false); bindRules(); bindCodes();
  }
  const GO_HINT = '跑完会自动打开「看结果」。也可以按 <kbd>' + MOD + '</kbd> + <kbd>回车</kbd>。';
  const codeText = (c) => (c.name === c.code ? c.code : c.name + '（' + c.code + '）');
  function blanks(R) {
    const s = isShort(R), buy = isF(R) ? (s ? '开空' : '开多') : '买入', sell = isF(R) ? '平仓' : '卖出';
    return {
      ma_cross: ['当', { k: 'short', tip: '短均线：最近几天收盘价的平均。天数越少，越贴近每天的价格。', min: 1, max: 250 }, '日均线' + (s ? '向下' : '向上') + '穿过',
        { k: 'long', tip: '长均线：更多天收盘价的平均，变得比短均线慢。', min: 2, max: 250 }, '日均线时' + buy + '，' + (s ? '向上' : '向下') + '穿过时' + sell + '，最多拿',
        { k: 'max_days', tip: buy + '后最多拿几个交易日。到了就' + sell + '，不管有没有穿过。填 0 就是不限天数。', min: 0, max: 999 }, '天。'],
      grid: ['价格每跌', { k: 'step', unit: '%', tip: '一格有多宽。从开始那天的收盘价往下数，每低一格就多买一份。', min: 1, max: 50 }, '买一份，每涨回同样一格卖一份，最多',
        { k: 'units', tip: '本金平均分成这么多份。份数越多，每份越少。', min: 2, max: 50 }, '份。'],
      buy_hold: ['第一天开盘' + buy + '，之后一直拿着不动。'],
      donchian: ['当收盘价创近', { k: 'buy_days', tip: '看过去多少个交易日的最高收盘价。天数越长，越难触发。', min: 2, max: 250 }, '天新高时' + buy + '，跌破近',
        { k: 'sell_days', tip: '看过去多少个交易日的最低收盘价。跌破就全部' + sell + '。', min: 2, max: 250 }, '天新低时' + sell + '。'],
      price_ma: ['当收盘价高于', { k: 'days', tip: '最近几天收盘价的平均。', min: 2, max: 250 }, '日均线时' + buy + '，低于时' + sell + '。'],
      rsi: ['当', { k: 'days', tip: '用来算强弱指标（RSI）的天数，常见是 14 天。', min: 2, max: 250 }, '日强弱指标低于',
        { k: 'low', tip: '0 到 100 之间，越低说明最近跌得越多，常见填 30。', min: 5, max: 49 }, '时' + buy + '，高于',
        { k: 'high', tip: '0 到 100 之间，越高说明最近涨得越多，常见填 70。', min: 51, max: 95 }, '时' + sell + '。'],
      boll: ['当收盘价跌破', { k: 'days', tip: '计算平均价和波动幅度的天数，常见是 20 天。', min: 2, max: 250 }, '日均线减',
        { k: 'width', tip: '上下轨离均线几倍波动，常见填 2。', min: 1, max: 5 }, '倍波动时' + buy + '，涨破上轨时' + sell + '。'],
      momentum: ['当最近', { k: 'days', tip: '看过去几个交易日的涨跌幅。', min: 2, max: 250 }, '天涨超过',
        { k: 'up', unit: '%', tip: '涨幅超过这个百分比就' + buy + '。', min: 1, max: 100 }, '时' + buy + '，跌超过',
        { k: 'down', unit: '%', tip: '跌幅超过这个百分比就' + sell + '。', min: 1, max: 100 }, '时' + sell + '。'],
      streak: ['连续下跌', { k: 'down_days', tip: '连续几个交易日收盘价都比前一天低。', min: 1, max: 20 }, '天后' + buy + '，连续上涨',
        { k: 'up_days', tip: '连续几个交易日收盘价都比前一天高。', min: 1, max: 20 }, '天后' + sell + '。'],
      dca: ['每隔', { k: 'every', tip: '每隔多少个交易日买一份，约 20 天是一个月。', min: 1, max: 250 }, '个交易日买一份，最多买',
        { k: 'times', tip: '本金平均分成这么多份。', min: 2, max: 100 }, '份，一直拿着。'],
    }[R.template];
  }
  function sentenceHtml(R) {
    const p = R.params[R.template];
    return blanks(R).map((x) => (typeof x === 'string' ? '<span>' + x + '</span>'
      : '<span class="blank"><input id="b-' + x.k + '" name="' + x.k + '" type="number" inputmode="numeric" autocomplete="off" data-k="' + x.k + '" value="' + p[x.k] + '" min="' + x.min + '" max="' + x.max + '" step="1" style="--ch:' + String(p[x.k]).length + '" aria-describedby="tip-' + x.k + '" aria-label="' + x.tip.split(/[：。，]/)[0] + '">' + (x.unit ? '<span>' + x.unit + '</span>' : '') + '<span class="tip" role="tooltip" id="tip-' + x.k + '">' + x.tip + '</span></span>')).join('');
  }
  function meaning(R) {
    const p = R.params[R.template], s = isShort(R), F = isF(R), buy = F ? (s ? '开空' : '开多') : '买入', sell = F ? '平仓' : '卖出', all = F ? '按 1 手' : '用全部本金';
    const up = '从下面穿到上面', dn = '从上面穿到下面';
    return { ma_cross: '每天算两条平均价：最近 ' + p.short + ' 天的和最近 ' + p.long + ' 天的。' + p.short + ' 天那条' + (s ? dn : up) + '，就' + all + buy + '；' + (s ? up : dn) + '，就全部' + sell + '。' + (p.max_days ? buy + '后拿满 ' + p.max_days + ' 个交易日还没' + sell + '，也' + sell + '。' : '拿多少天不限。'),
      grid: '把本金分成 ' + p.units + ' 份，每份约 ' + nf.format(R.cash / p.units) + ' 元。从开始那天的收盘价往下数，每 ' + p.step + '% 是一格，低几格就拿几份，一天最多加一份，最多 ' + p.units + ' 份。涨回来一格，就卖掉一份；回到开始那天的价格，就全部卖出。',
      buy_hold: '第一天开盘' + all + buy + '，之后什么都不做，一直拿到最后一天。常拿来当对照。',
      donchian: '每天拿今天的收盘价，和过去 ' + p.buy_days + ' 天的最高收盘价比：更高就' + all + buy + '；拿着的时候，跌破过去 ' + p.sell_days + ' 天的最低收盘价就全部' + sell + '。',
      price_ma: '每天算最近 ' + p.days + ' 天的平均价。收盘价在平均价上面就' + all + buy + '，掉到下面来就全部' + sell + '。',
      rsi: '按最近 ' + p.days + ' 天的涨跌算出强弱指标（0 到 100）。低于 ' + p.low + ' 说明最近跌得偏多，' + all + buy + '；高于 ' + p.high + ' 说明涨得偏多，全部' + sell + '。',
      boll: '用最近 ' + p.days + ' 天的平均价加减 ' + p.width + ' 倍波动，画出上下两条线。收盘价跌破下面那条线就' + all + buy + '，涨破上面那条线就全部' + sell + '。',
      momentum: '看最近 ' + p.days + ' 天的涨跌幅：涨超过 ' + p.up + '% 就' + all + buy + '，跌超过 ' + p.down + '% 就全部' + sell + '。',
      streak: '收盘价连续 ' + p.down_days + ' 天每天都比前一天低，就' + all + buy + '；连续 ' + p.up_days + ' 天每天都比前一天高，就全部' + sell + '。',
      dca: '把本金平均分成 ' + p.times + ' 份，每份约 ' + nf.format(R.cash / p.times) + ' 元。每隔 ' + p.every + ' 个交易日买一份，买满 ' + p.times + ' 份后一直拿着。' }[R.template] +
      (s ? '这里是做空：价格跌了赚钱，涨了亏钱。' : '') + (R.template === 'buy_hold' ? '' : '都是每天收盘后看一眼，第二天开盘成交。') +
      (F ? '按整手算，钱不够 1 手就不做。' : R.c.kind === 'stock' && /^68[89].*\.SH$/.test(R.c.code) ? '科创板一次至少买 200 股，超过后按 1 股加，钱不够就不买。' : R.c.kind === 'stock' && /\.BJ$/.test(R.c.code) ? '北交所一次至少买 100 股，超过后按 1 股加，钱不够就不买。' : '按一手 ' + LOT[R.c.kind] + ' ' + qtyWord(R.c) + '取整，钱不够一手就不买。');
  }
  // 检查填的数字，顺便更新右边的小结。focus：把光标放到第一处不对的地方
  function checkRule(focus) {
    const R = S.rule, p = R.params[R.template], f = R.fees, F = isF(R);
    let bad = null;
    const mark = (sel, on) => { const el = $(sel); if (!el) return; if (on) { el.setAttribute('aria-invalid', 'true'); bad = bad || el; } else el.removeAttribute('aria-invalid'); };
    let msg = '', key = '';
    blanks(R).forEach((x) => { if (x.k && !msg && !(Number.isInteger(p[x.k]) && p[x.k] >= x.min && p[x.k] <= x.max)) { key = x.k; msg = '这个空格要填 ' + x.min + ' 到 ' + x.max + ' 之间的整数。'; } });
    if (!msg && R.template === 'ma_cross' && p.short >= p.long) { key = 'short'; msg = '短均线的天数要比长均线小。'; }
    if (!msg && R.template === 'rsi' && p.low >= p.high) { key = 'low'; msg = '买入的强弱指标要比卖出的小。'; }
    blanks(R).forEach((x) => x.k && mark('#b-' + x.k, x.k === key));
    $('#rule-err').innerHTML = msg ? errBox(msg, 'margin:0 var(--s-5) var(--s-3)') : '';
    const date = !R.start || !R.end ? '两个日期都要填。' : R.start >= R.end ? '开始日期要早于结束日期。' : R.start > R.c.last || R.end < R.c.first ? '这段时间没有数据。数据从 ' + R.c.first + ' 到 ' + R.c.last + '。' : '';
    mark('input[name="start"]', date); mark('input[name="end"]', date);
    $('#date-err').innerHTML = date ? errBox(date, 'margin:6px 0 0') : '';
    mark('input[name="cash"]', !(R.cash > 0));
    const top = { rate: 30, min: 50, slip: F ? 10 : 5 }, names = { rate: '佣金率', min: '最低佣金', slip: '滑点' };
    const fee = Object.keys(top).find((k) => !(f[k] >= 0 && f[k] <= top[k]));
    Object.keys(top).forEach((k) => mark('input[name="' + k + '"]', k === fee));
    $('#fee-err').innerHTML = fee ? errBox(names[fee] + '要填 0 到 ' + top[fee] + ' 之间的数。', 'margin:6px 0 0') : '';
    if (fee && $('#fees-fold')) $('#fees-fold').open = true;
    if ($('#fee-chip')) $('#fee-chip').textContent = fee ? '有误，请展开检查' : '万分之 ' + f.rate + ' · 最低 ' + f.min + ' 元 · 滑点 ' + f.slip + (F ? ' 跳' : '%');
    const yrs = (new Date(R.end) - new Date(R.start)) / 31557600000;
    $('#sum').innerHTML = '<dt>模板</dt><dd>' + TPL[R.template] + '</dd><dt>标的</dt><dd>' + esc(R.c.name) + (F ? '，' + (isShort(R) ? '做空' : '做多') : '') + '</dd><dt>时间段</dt><dd class="num">' + R.start + '<br>到 ' + R.end + '</dd><dt>长度</dt><dd class="num">' + (yrs > 0 ? '约 ' + yrs.toFixed(1) + ' 年' : '—') + '</dd>' +
      '<dt>本金</dt><dd class="num">' + (R.cash > 0 ? nf.format(R.cash) + ' 元' : '—') + '</dd><dt>交易成本</dt><dd><button type="button" class="btn link" data-goto="fees">' + (fee ? '—' : '万分之 ' + f.rate + '，最低 ' + f.min + ' 元，滑点 ' + f.slip + (F ? ' 跳' : '%')) + '</button></dd>';
    $('#meaning').textContent = msg || !(R.cash > 0) ? '先把空格填对，这里会写清楚它的意思。' : meaning(R);
    if (focus && bad) bad.focus();
    return !bad;
  }
  function setCode(c) {
    const R = S.rule, was = R.c;
    R.c = c;
    if (c.kind !== was.kind) { R.fees = Object.assign({}, FEES[c.kind]); if ((c.kind === 'future') !== (was.kind === 'future')) R.cash = c.kind === 'future' ? 2000000 : 100000; }
    R.start = R.start === was.first ? c.first : clamp(R.start, c); R.end = R.end === was.last ? c.last : clamp(R.end, c);
    if (R.start >= R.end) { R.start = c.first; R.end = c.last; }
    renderRules(); $('#f-code').focus();
  }
  function bindRules() {
    const c = $('#content'), R = S.rule;
    const again = (sel) => { const y = c.scrollTop; renderRules(); c.scrollTop = y; const el = $(sel); el && el.focus({ preventScroll: true }); };
    c.onclick = async (e) => {
      const b = e.target.closest('button'), d = b && b.dataset; if (!b) return;
      if (d.tpl) { R.template = d.tpl; again('[data-tpl="' + d.tpl + '"]'); }
      if (d.side) { R.side = d.side; again('[data-side="' + d.side + '"]'); }
      if (d.sample && !!+d.sample !== R.sample) { await loadRule(!!+d.sample); const el = $('[data-sample="' + d.sample + '"]'); el && el.focus(); }
      if (d.range) { R.end = R.c.last; R.start = +d.range ? clamp(back(R.end, +d.range), R.c) : R.c.first; again('[data-range="' + d.range + '"]'); }
      if (d.goto) { if ($('#fees-fold')) $('#fees-fold').open = true; $('#fees').scrollIntoView({ block: 'center' }); $('#fees input').focus({ preventScroll: true }); }
      if (b.id === 'to-py') toPython(b);
      if (b.id === 'go') runFill(b);
    };
    c.onkeydown = (e) => {
      const keys = Object.keys(TPL), d = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key];
      if (d && e.target.dataset.tpl) { e.preventDefault(); R.template = keys[(keys.indexOf(R.template) + d + keys.length) % keys.length]; again('[data-tpl="' + R.template + '"]'); }
      if (e.key === 'Escape') { const b = e.target.closest('.blank'); b && b.classList.add('tip-off'); }
    };
    $('#sentence').addEventListener('focusout', (e) => { const b = e.target.closest('.blank'); b && b.classList.remove('tip-off'); });
    c.oninput = (e) => {
      const t = e.target, v = t.value === '' ? NaN : +t.value;
      if (t.dataset.k) { R.params[R.template][t.dataset.k] = v; t.style.setProperty('--ch', Math.max(1, t.value.length)); }
      else if (t.name === 'cash') R.cash = v;
      else if (t.name in R.fees) R.fees[t.name] = v;
      else if (t.name === 'start' || t.name === 'end') R[t.name] = t.value;
      else return;
      checkRule(false);
    };
  }
  // 选标的：边输入边找，上下键选，回车确定
  function bindCodes() {
    const inp = $('#f-code'), ul = $('#code-l'), R = S.rule;
    let list = [], at = -1, seq = 0, timer = null;
    const close = () => { seq++; clearTimeout(timer); ul.hidden = true; inp.setAttribute('aria-expanded', 'false'); inp.removeAttribute('aria-activedescendant'); };
    const mark = (k) => {
      at = k; $$('[role="option"]', ul).forEach((x, i) => x.classList.toggle('on', i === k));
      const el = $('#co-' + k); if (el) { el.scrollIntoView({ block: 'nearest' }); inp.setAttribute('aria-activedescendant', el.id); }
    };
    const find = async (q) => {
      const mine = ++seq;
      try {
        const d = await findCodes(q, R.sample); if (mine !== seq) return;
        list = d.codes.filter((x) => x.kind !== 'index');
        ul.innerHTML = list.map((x, i) => '<li role="option" id="co-' + i + '" data-co="' + i + '" aria-selected="' + (x.code === R.c.code) + '"><span>' + esc(x.name) + '</span><span class="num xs faint">' + (x.name === x.code ? '' : esc(x.code) + ' · ') + KINDS[x.kind] + '</span></li>').join('') +
          (d.more ? '<li class="note" role="presentation">还有 ' + nf.format(d.more) + ' 个没列出来，输入名称或代码查找。</li>' : list.length ? '' : '<li class="note" role="presentation">没有找到。</li>');
      } catch (e) { if (mine !== seq) return; list = []; ul.innerHTML = '<li class="note" role="presentation">' + esc(e.message) + '。</li>'; }
      ul.hidden = false; ul.scrollIntoView({ block: 'nearest' }); inp.setAttribute('aria-expanded', 'true'); mark(q ? (list.length ? 0 : -1) : list.findIndex((x) => x.code === R.c.code));
    };
    const show = () => { if (ul.hidden) { inp.select(); find(''); } };
    inp.onclick = show;
    inp.oninput = () => { clearTimeout(timer); timer = setTimeout(() => find(inp.value.trim()), 150); };
    inp.onblur = () => { close(); inp.value = codeText(R.c); };
    inp.onkeydown = (e) => {
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); if (ul.hidden) show(); else if (list.length) mark((at + (e.key === 'ArrowDown' ? 1 : -1) + list.length) % list.length); }
      if (e.key === 'Enter' && !e.metaKey && !e.ctrlKey && !e.isComposing && !ul.hidden && list[at]) { e.preventDefault(); setCode(list[at]); }
      if (e.key === 'Escape' && !ul.hidden) { close(); inp.value = codeText(R.c); }
    };
    ul.onmousedown = (e) => { e.preventDefault(); const o = e.target.closest('[data-co]'); if (o) setCode(list[+o.dataset.co]); };
  }
  async function runFill(btn) {
    if (btn.disabled || !checkRule(true)) return;
    btn.disabled = true; btn.textContent = '正在回测…'; $('#go-hint').textContent = '正在用过去的数据一天一天地算…';
    try { showResult(await call('/api/backtest', ruleSpec(S.rule)), false); } catch (e) {
      if (!btn.isConnected) { oops(e); return; }
      btn.disabled = false; btn.textContent = '开始回测'; $('#go-hint').innerHTML = errBox(esc(e.message) + '。');
    }
  }
  // 把一次结果或一条记录的设置放回搭规则页
  async function editResult(X) {
    if (X.rule.template === 'python') { editCode(X); return; }
    const r = X.rule, prev = S.rule;
    try {
      const c = (await findCodes(r.code, r.sample)).codes.find((x) => x.code === r.code) || { code: r.code, name: r.name, kind: r.kind, first: r.start, last: r.end };
      const R = newRule(c, r.sample), p = Object.assign({}, r.params), k = r.costs;
      delete p.direction;
      Object.assign(R, { template: r.template, side: r.params.direction || 'long', start: r.start, end: r.end, cash: r.cash,
        fees: { rate: +(k.commission_rate * 10000).toFixed(4), min: k.min_commission, slip: isF(R) ? k.slippage : +(k.slippage * 100).toFixed(4) } });
      R.params[r.template] = p;
      const same = prev && JSON.stringify(ruleSpec(prev)) === JSON.stringify(ruleSpec(R));
      if (!same) S.rule = R;
      S.mode = 'fill'; location.hash = '#/rules';
      if (prev && !same) toast('已把「' + recTitle(r) + '」的设置放进搭规则。', { label: '撤销', run: () => { S.rule = prev; redraw('rules'); } });
    } catch (e) { oops(e); }
  }
  async function runDemo(btn) {
    btn.disabled = true; btn.textContent = '正在回测…';
    try {
      showResult(await call('/api/backtest', DEMO), true);
    } catch (e) { btn.disabled = false; btn.textContent = '先看一个现成例子'; oops(e); }
  }
  function showResult(X, demo) {
    S.result = X; S.demo = demo; S.sel = S.win = S.one = null;
    if (isMulti(X)) prepMulti(X);
    if (route() === 'results') { render(); $('#content').scrollTop = 0; } else location.hash = '#/results';
  }

  // ---------- 2 搭规则：写 Python ----------
  const FUNCS = [
    ['什么时候运行', [['initialize(context)', '开始时运行一次，在这里做设置'], ["run_daily(函数, time='09:30')", '每个交易日运行'], ['run_weekly(函数, weekday=1)', '每周第几个交易日运行'], ['run_monthly(函数, monthday=1)', '每月第几个交易日运行'], ['handle_data(context, data)', '每个交易日开盘时运行']]],
    ['下单', [['order(股票, 股数)', '买这么多股；负数是卖'], ['order_target(股票, 股数)', '调到这么多股；0 是全卖掉'], ['order_value(股票, 金额)', '买这么多钱的'], ['order_target_value(股票, 金额)', '调到这么多钱']]],
    ['取数据', [['attribute_history(股票, 天数)', '一只股票最近几天的价格'], ['history(天数, 单位, 字段, 股票列表)', '多只股票的同一个字段'], ['get_price(股票, …)', '一段时间的价格'], ['get_current_data()', '今天的开盘价、涨跌停价、是否停牌'], ["get_all_securities(['stock'])", '当时全部股票的名单'], ['get_valuation(股票, …)', '市值、市盈率、市净率']]],
    ['设置、账户和记录', [['set_benchmark(代码)', '和谁比'], ['set_order_cost(…)、set_slippage(…)', '自己写交易成本'], ['context.portfolio', '现金、总资产、手里有什么'], ['g', '自己存东西的地方'], ['log.info(文字)', '写一行日志'], ['record(名字=数字)', '在结果页多画一条线']]],
  ];
  const NO_FUNCS = [['没有这项数据', [['get_index_stocks、get_index_weights', '指数成分股'], ['get_concept_stocks、get_concepts', '概念股'], ['get_factor_values', '因子数据'], ['get_history_fundamentals', '财务报表'], ['get_ticks、get_current_tick', '逐笔数据'], ['get_call_auction', '集合竞价数据'], ['run_query', '财务和宏观数据库']]],
    ['这一版还不支持', [['get_money_flow', '资金流'], ['get_mtss、margincash_open、marginsec_open', '融资融券'], ['get_billboard_list', '龙虎榜'], ['get_industry、get_industry_stocks', '行业'], ['LimitOrderStyle、cancel_order', '限价单和撤单'], ['get_future_contracts', '期货'], ['portfolio_optimizer', '组合优化']]]];
  // 上色只为好认，运行前的检查都在 Python 里做
  const TOK = /(#[^\n]*)|('(?:[^'\\\n]|\\.)*'|"(?:[^"\\\n]|\\.)*")|\b(def|return|if|elif|else|for|while|in|not|and|or|is|None|True|False|import|from|as|lambda|class|try|except|finally|with|pass|break|continue|global|raise|yield)\b|\b(initialize|handle_data|before_trading_start|after_trading_end|run_daily|run_weekly|run_monthly|order|order_target|order_value|order_target_value|attribute_history|history|get_\w+|set_\w+|record|log|context|g)\b/g;
  function paint(line) {
    let out = '', at = 0;
    line.replace(TOK, (m, c, s, k, f, pos) => { out += esc(line.slice(at, pos)) + '<span class="' + (c ? 'c' : s ? 's' : k ? 'k' : 'f') + '">' + esc(m) + '</span>'; at = pos + m.length; return m; });
    return out + esc(line.slice(at));
  }
  const onPy = (D) => route() === 'rules' && S.mode === 'py' && S.py === D && !!$('#code');
  const running = (D) => !!S.run && S.run.D === D && S.run.status === 'running';
  const untrusted = (D) => D.outside && D.trusted !== D.src; // 从文件打开的代码，改过就要重新看一遍
  const pyDoc = (o) => Object.assign({ ex: null, name: '', base: o.src, cash: 100000, sample: !hasDaily(), from: '', to: '', touched: false, range: null, rangeErr: null, whole: false, issues: [], live: false,
    logs: [], say: '', stopped: false, busy: false, onlyBad: false, outside: false, trusted: null }, o);
  const exDoc = (x) => pyDoc({ ex: x.id, name: x.title, src: x.src, cash: x.cash, sample: !!x.sample || !hasDaily() });
  // 刷新页面后，代码还在，正在跑的也接得上
  function keepPy() {
    const D = S.py; if (!D) return;
    const o = {}; ['ex', 'name', 'src', 'base', 'cash', 'sample', 'from', 'to', 'touched', 'outside', 'trusted'].forEach((k) => (o[k] = D[k]));
    try { sessionStorage.setItem('zs-py', JSON.stringify({ doc: o, mode: S.mode, run: running(D) ? S.run.id : null })); } catch (e) { /* 存不了就算了 */ }
  }
  function putPy(D, said) {
    const old = S.py, cut = old && running(old);
    if (cut) stopPy();
    S.py = D; S.mode = 'py'; keepPy();
    if (route() === 'rules') { render(); const c = $('#code'); c && c.focus({ preventScroll: true }); } else location.hash = '#/rules';
    const lost = old && old !== D && old.src !== old.base;
    toast(said + (cut ? '刚才那次回测停了。' : ''), lost ? { label: '换回刚才的代码', run: () => { if (running(D)) stopPy(); S.py = old; keepPy(); redraw('rules'); } } : null);
  }
  async function toPython(btn) {
    if (!checkRule(true)) return;
    const R = S.rule, s = ruleSpec(R); btn.disabled = true;
    try {
      const d = await call('/api/to-code', { template: s.template, params: s.params, code: s.code });
      putPy(pyDoc({ name: TPL[R.template] + ' ' + R.c.name, src: d.src, cash: R.cash, sample: R.sample, from: R.start, to: R.end, touched: true }), '已经变成代码。');
      $('#content').scrollTop = 0;
    } catch (e) { btn.disabled = false; oops(e); }
  }
  function editCode(X, line) {
    const r = X.rule;
    if (!S.py || S.py.src !== X.src) putPy(pyDoc({ name: r.name, src: X.src, cash: r.cash, sample: r.sample, from: r.start, to: r.end, touched: true }), '已换成「' + r.name + '」的代码。');
    else { S.mode = 'py'; location.hash = '#/rules'; }
    if (line) setTimeout(() => $('#code') && goLine(line), 80);
  }
  function renderPy() {
    const D = S.py, c = $('#content'), lead = '用 Python 写规则。写法和常见的回测平台相近，支持哪些看「能用的函数」。';
    if (!S.examples || !D) {
      head('搭规则', lead, '');
      c.innerHTML = modeTabs() + '<div class="panel cmp-empty" id="mode-body" role="tabpanel" aria-labelledby="mode-py">' + (S.exErr ? '<p role="alert">' + esc(S.exErr) + '。</p><button class="btn" style="margin-top:12px" type="button" id="ex-again">再试一次</button>' : '<p role="status">正在读取…</p>') + '</div>';
      if (S.exErr) { $('#ex-again').onclick = () => { S.exErr = null; render(); }; return; }
      call('/api/examples').then((d) => { S.examples = d.examples; if (!S.py) S.py = exDoc(d.examples[0]); }, (e) => (S.exErr = e.message)).then(() => redraw('rules'));
      return;
    }
    if (!D.sample && !hasDaily()) { D.sample = true; D.range = null; } // 日线表移除了
    head('搭规则', lead, '', D.sample);
    const exs = S.examples.map((x) => '<button type="button" class="ex" data-ex="' + esc(x.id) + '" aria-pressed="' + (D.ex === x.id) + '"><b>' + esc(x.title) + '</b><span>' + esc(x.note) + '</span></button>').join('');
    c.innerHTML = modeTabs() + '<div class="rules-grid py" id="mode-body" role="tabpanel" aria-labelledby="mode-py"><div class="col">' +
      '<section class="exs" aria-labelledby="ex-h"><h2 id="ex-h">从例子开始</h2><div class="ex-row">' + exs + '</div></section>' +
      '<section class="panel ed" aria-labelledby="ed-h"><div class="panel-h"><h2 class="grow" id="ed-h"><span class="ed-n">' + esc(D.name) + '</span> <span class="hint" id="ed-state"></span></h2>' +
      '<button class="btn sm ghost" type="button" id="py-funcs">' + ic('info') + '能用的函数</button><button class="btn sm" type="button" id="py-open">' + ic('file') + '打开文件</button><button class="btn sm" type="button" id="py-save">' + ic('save') + '存成文件</button></div>' +
      '<div class="ed-scroll" id="ed-scroll"><div class="ed-body"><div class="gutter" id="gutter" aria-hidden="true"></div><div class="ed-code"><pre id="paint" aria-hidden="true"></pre>' +
      '<textarea id="code" name="code" wrap="off" spellcheck="false" autocapitalize="off" autocomplete="off" autocorrect="off" aria-label="Python 代码" aria-describedby="ed-tip"></textarea></div></div></div>' +
      '<p class="ed-tip" id="ed-tip">Tab 键往右缩进。想用 Tab 键离开这里，先按 <kbd>Esc</kbd>。</p><div id="issues" aria-live="polite"></div></section>' +
      '<section class="panel logs" aria-labelledby="log-h"><div class="panel-h"><h2 id="log-h">日志</h2><span class="hint grow" id="log-none"></span><label class="check small" id="log-only"><input type="checkbox" name="log-bad"' + (D.onlyBad ? ' checked' : '') + '> 只看提醒和出错</label></div><div class="log-b" id="logs" tabindex="0" role="log" aria-label="运行日志"></div></section>' +
      '</div><aside class="rail" aria-label="开始回测"><div class="panel"><div class="panel-h"><h2 class="grow">这次怎么跑</h2></div><div class="panel-b py-set" id="py-set"></div>' +
      '<div class="panel-b go" style="border-top:1px solid var(--border)" id="py-go"></div></div><div id="py-params"></div></aside></div>';
    $('#code').value = D.src;
    drawSet(); drawPy(); bindPy(); prepPy(D);
  }
  const drawPy = () => { paintPy(); drawIssues(); drawLogs(); drawGo(); };
  // 问一声这段代码用不用全部股票，再问从哪天跑到哪天
  async function prepPy(D) {
    const src = D.src, sample = D.sample;
    try {
      const whole = (await call('/api/py/check', { src })).whole_market;
      if (D.src !== src || D.sample !== sample || (D.range && D.whole === whole)) return;
      const r = await call('/api/py/range?sample=' + (sample ? 1 : 0) + '&whole=' + (whole ? 1 : 0));
      if (D.sample !== sample) return;
      D.whole = whole; D.range = r; D.rangeErr = null;
      if (!D.touched) { D.from = r.start; D.to = r.last; }
    } catch (e) { if (D.sample !== sample) return; D.range = null; D.rangeErr = e.message; }
    if (onPy(D)) { drawSet(); drawGo(); }
  }
  function drawSet() {
    const D = S.py, box = $('#py-set'), r = D.range, on = box.contains(document.activeElement) && document.activeElement.name;
    const lim = r ? '" min="' + r.first + '" max="' + r.last : '';
    const ex = S.examples.find((x) => x.id === D.ex), few = D.sample && ex && !ex.sample; // 这个例子要从全部股票里选
    box.innerHTML = (few ? '<p class="small mem">这个例子要从全部 A股里选股，示例数据里只有几只，跑出来只能看看流程。' + (hasDaily() ? '' : '想认真看，先<a class="btn link" href="#/data">放进 A股日线</a>。') + '</p>' : '') + (hasDaily() ? '<div class="field"><span>用哪份数据</span>' + dataSeg(D.sample) + '</div>' : '') +
      '<div class="field"><span id="py-dl">时间段</span><div class="two" role="group" aria-labelledby="py-dl"><input type="date" name="py-from" aria-label="开始日期" autocomplete="off" value="' + D.from + lim + '"><span class="faint">到</span><input type="date" name="py-to" aria-label="结束日期" autocomplete="off" value="' + D.to + lim + '"></div><span id="py-date"></span>' +
      (D.rangeErr ? errBox(esc(D.rangeErr) + '。') : r && r.why ? '<small class="mem">' + esc(r.why) + '。</small>' : '') + '</div>' +
      '<label class="field">本金<span class="unit-in"><input type="number" name="py-cash" min="1000" step="1000" value="' + (D.cash || '') + '" inputmode="numeric" autocomplete="off"> 元</span></label><dl id="py-sum"></dl>';
    if (on) { const el = $('[name="' + on + '"]', box); el && el.focus(); }
    drawSum();
  }
  function drawSum() {
    const D = S.py, ls = D.src.split('\n'), cost = ls.findIndex((l) => /^\s*set_(order_cost|commission|slippage)\(/.test(l)) + 1;
    $('#py-sum').innerHTML = '<dt>数据</dt><dd>' + (D.whole ? 'A股日线，全部股票' : '日线') + '</dd><dt>交易成本</dt><dd>' + (cost ? '用脚本第 ' + cost + ' 行写的' : '用软件默认的') + '</dd>';
    const ps = ls.map((l) => /^([A-Z][A-Z0-9_]*)\s*=\s*(\d+(?:\.\d+)?)\s*(?:#\s*(.*))?$/.exec(l)).filter(Boolean);
    $('#py-params').innerHTML = '<div class="to-code"><h3 class="small">体检会改的数字</h3>' + (ps.length ? '<ul class="ps">' + ps.map((p) => '<li><code>' + p[1] + ' = ' + p[2] + '</code><span>' + esc(p[3] || '') + '</span></li>').join('') + '</ul>' : '<p class="xs muted">没找到。想做「参数改一点点」这项体检，请在脚本开头写成 <code>DAYS = 20</code> 这样，名字用大写字母。</p>') + '</div>';
  }
  function paintPy() {
    const D = S.py, bad = new Set(D.issues.map((x) => x.line)), cls = (i) => (bad.has(i + 1) ? ' class="bad"' : ''), ls = D.src.split('\n');
    $('#paint').innerHTML = ls.map((l, i) => '<div' + cls(i) + '>' + (paint(l) || ' ') + '</div>').join('');
    $('#gutter').innerHTML = ls.map((l, i) => '<div' + cls(i) + '>' + (i + 1) + '</div>').join('');
    $('#ed-state').textContent = D.src === D.base ? '' : '改过';
  }
  function drawIssues() {
    const D = S.py, stop = D.issues.filter((x) => !x.warn).length;
    $('#issues').innerHTML = !D.issues.length ? '' : '<div class="issues"' + (stop ? ' role="alert"' : '') + '><h3>' + (D.live ? '运行到一半出错了，已经停下' : stop ? '有 ' + stop + ' 处要先改，还没有开始跑' : '有 ' + D.issues.length + ' 处提醒，不影响运行') + '</h3><ul>' + D.issues.map((x) =>
      '<li>' + ic(x.warn ? 'info' : 'alert') + '<div>' + (x.line ? '<button type="button" class="btn link" data-line="' + x.line + '">第 ' + x.line + ' 行</button>' : '') + (x.warn && stop ? '提醒：' : '') + esc(x.text) + '。' +
      (x.time ? '这一版写 Python 只能用日线。可以把时间改成 09:30（开盘成交）。<div class="fix"><button type="button" class="btn sm" data-930="' + x.line + '" data-was="' + esc(x.time) + '">改成 09:30 再跑</button><span class="xs">09:30 按开盘价成交，结果会和 ' + esc(x.time) + ' 不一样。</span></div>' : '') + '</div></li>').join('') + '</ul></div>';
  }
  const LOG_MAX = 500;
  const logTitle = (D) => { $('#log-h').textContent = D.logs.length && !running(D) && D.src !== D.ran ? '上次运行的日志（代码后来改过）' : '日志'; };
  function drawLogs() {
    const D = S.py; logTitle(D);
    const box = $('#logs'), ls = D.logs.filter((x) => !D.onlyBad || x.level !== 'info');
    const end = box.scrollHeight - box.scrollTop - box.clientHeight < 30, none = !D.logs.length;
    $('.py').classList.toggle('no-logs', none); box.hidden = none; $('#log-only').hidden = none;
    $('#log-none').textContent = none ? (running(D) ? '还没有写日志。' : '运行以后，脚本写的日志，没买到、没卖出的原因，都会出现在这里。') : '';
    box.innerHTML = (ls.length > LOG_MAX ? '<p class="faint">前面还有 ' + nf.format(ls.length - LOG_MAX) + ' 条没有显示。</p>' : '') + (ls.length ? ls.slice(-LOG_MAX).map((x) => '<div class="' + x.level + '"><span class="num">' + esc(x.day || '') + '</span><span>' + ({ warn: '提醒：', error: '出错：' }[x.level] || '') + esc(x.text) + '</span></div>').join('') : '<p class="faint small">没有提醒，也没有出错。</p>');
    if (end) box.scrollTop = box.scrollHeight;
  }
  function drawGo() {
    const D = S.py, el = $('#py-go'), R = S.run;
    if (running(D)) {
      const p = R.total ? Math.floor(R.done / R.total * 100) : 0;
      if (!$('#py-stop')) { // 按钮不重画，免得光标丢了
        el.innerHTML = '<div class="prog"><div class="prog-t"><b class="num"></b><span class="num"></span></div><progress max="100" aria-label="回测进度"></progress></div><button class="btn lg" type="button" id="py-stop">' + ic('stop') + '停止</button><p class="xs faint">可以先去看别的页面，这里会接着跑。</p>';
      }
      $('.prog-t b', el).textContent = p + '%'; $('.prog-t span', el).textContent = R.total ? R.day || '' : '正在读数据…'; $('progress', el).value = p;
      $('#py-stop').disabled = !!R.stopping;
    } else if (untrusted(D)) {
      el.innerHTML = '<div class="warnbox"><b>先看懂这段代码再运行</b><p>' + (D.trusted === null ? '这是从文件打开的。' : '这段从文件打开的代码又改过了，请再看一遍。') + '代码能读写你电脑上的文件。不是自己写的，先从头看一遍。</p></div><button class="btn lg" type="button" id="py-trust">我看过了，可以运行</button>';
    } else {
      const hc = R && R.status !== 'running' && R.health === 'running', sec = D.range && D.range.last_seconds;
      el.innerHTML = '<button class="btn primary lg" type="button" id="go"' + (D.busy || !D.range ? ' disabled' : '') + '>' + (D.busy ? '正在检查代码…' : D.stopped ? '从头再跑' : '开始回测') + '</button>' +
        (D.fail ? errBox(esc(D.fail) + '。') : '') + '<p class="xs faint" aria-live="polite">' + D.say + (hc ? '上一次的体检还在算，现在开始会先停掉它。' : '') + (sec ? '上次用了' + (sec < 1 ? '不到 1' : ' ' + nf.format(sec)) + ' 秒。' : '') + healthAhead(D) + '先检查代码，再开始跑。也可以按 <kbd>' + MOD + '</kbd> + <kbd>回车</kbd>。</p>';
    }
  }
  // 全市场的体检要跑很久，开始以前先说明白
  function healthAhead(D) {
    if (!D.whole) return '';
    const t = D.range && D.range.last_health;
    return '跑完会自动体检，要把代码再跑好几遍，' + (t ? '上次用了' + (t < 60 ? ' ' + Math.round(t) + ' 秒' : '约 ' + Math.round(t / 60) + ' 分钟') : HEALTH_GUESS) + '，中途可以点「不算了」。';
  }
  const HEALTH_GUESS = '全市场的大约半分钟，电脑慢会久一些'; // 实测：17 年全市场，每月换 20 只，体检 24 秒
  function goLine(n) {
    const c = $('#code'), ls = c.value.split('\n'), at = ls.slice(0, n - 1).join('\n').length + (n > 1 ? 1 : 0);
    c.focus({ preventScroll: true }); c.setSelectionRange(at, at + (ls[n - 1] || '').length);
    const box = $('#ed-scroll'); box.scrollTop = (n - 1) * 20 - box.clientHeight / 2; box.scrollLeft = 0;
  }
  async function runPy() {
    const D = S.py; if (!D || D.busy || running(D) || !D.range) return;
    if (untrusted(D)) { $('#py-trust').focus(); return; }
    const bad = !D.from || !D.to ? '两个日期都要填。' : D.from >= D.to ? '开始日期要早于结束日期。' : '';
    $('#py-date').innerHTML = bad ? errBox(bad) : '';
    if (bad) { $('[name="py-from"]').focus(); return; }
    if (!(D.cash > 0)) { const el = $('[name="py-cash"]'); el.setAttribute('aria-invalid', 'true'); el.focus(); return; }
    Object.assign(D, { busy: true, issues: [], live: false, say: '', fail: '', stopped: false }); drawPy();
    const src = D.src; let started = null;
    try {
      const old = S.run;
      if (old && old.health === 'running') { await call('/api/py/stop', { id: old.id }); await old.over; }
      const c = await call('/api/py/check', { src }); D.issues = c.issues;
      if (!c.issues.some((x) => !x.warn)) {
        const d = await call('/api/py/run', { src, title: D.name + (!D.outside && D.src !== D.base && !D.name.endsWith('（改过）') ? '（改过）' : ''), start: D.from, end: D.to, cash: D.cash, sample: D.sample });
        D.logs = []; D.ran = src; started = d.id;
      }
    } catch (e) { if (e.data && e.data.issues) D.issues = e.data.issues; else D.fail = e.message; }
    D.busy = false;
    if (started) { follow2(started, D); keepPy(); }
    if (!onPy(D)) return;
    drawPy();
    const first = D.issues.find((x) => !x.warn && x.line);
    if (first && D.src === src) { goLine(first.line); $('#issues').scrollIntoView({ block: 'nearest' }); } else if (started) $('#py-stop').focus({ preventScroll: true });
  }
  function stopPy() {
    const R = S.run; if (!R || R.stopping) return;
    R.stopping = true; call('/api/py/stop', { id: R.id }).catch((e) => { R.stopping = false; oops(e); });
  }
  function follow2(id, D) {
    const R = S.run = { id, D, status: 'running', done: 0, total: 0, day: '', health: null, X: null, seen: 0 };
    R.over = watchPy(R).then(() => { keepPy(); if (S.py) { if (onPy(S.py)) drawGo(); } });
  }
  // 每 300 毫秒问一次：跑到哪天、写了什么日志；跑完先打开结果，体检接着等
  async function watchPy(R) {
    const D = R.D, id = R.id;
    for (let miss = 0; ;) {
      await new Promise((ok) => setTimeout(ok, 300));
      let j;
      try { j = await call('/api/py/job?id=' + id + '&after=' + R.seen); miss = 0; } catch (e) {
        if (!(e.status === 404) && ++miss < 5) continue;
        R.status = 'error'; R.health = null; if (R.X) endHealth(R, null); else { D.fail = e.message; if (onPy(D)) drawPy(); } return;
      }
      R.seen += j.logs.length; D.logs.push(...j.logs);
      Object.assign(R, { status: j.status, done: j.done, total: j.total, day: j.day, health: j.health, hd: j.health_done, ht: j.health_total });
      renderNavSub();
      if (j.status === 'running') { if (onPy(D)) { drawGo(); if (j.logs.length) drawLogs(); } continue; }
      if (!R.X && j.result) {
        try { R.X = await call('/api/py/result?id=' + j.result); } catch (e) { D.fail = e.message; if (onPy(D)) drawPy(); return; }
        R.X.hc = { on: j.health === 'running', done: j.health_done, total: j.health_total };
        D.say = '跑完了。'; keepPy(); call('/api/py/range?sample=' + (D.sample ? 1 : 0) + '&whole=' + (D.whole ? 1 : 0)).then((r) => { if (D.range) D.range = r; }, () => {});
        if (onPy(D)) showResult(R.X, false);
        else { if (route() !== 'results') { S.result = R.X; prepMulti(R.X); S.sel = S.win = S.one = null; S.demo = false; renderNav(); } toast('「' + D.name + '」回测跑完了。', { label: '看结果', run: () => showResult(R.X, false) }); }
      }
      if (R.X) {
        if (j.health === 'running') { R.X.hc = { on: true, done: j.health_done, total: j.health_total }; drawHealth(R.X); continue; }
        let h = null;
        if (j.health === 'done') try { h = (await call('/api/py/result?id=' + j.result)).health; } catch (e) { oops(e); }
        endHealth(R, h); return;
      }
      D.stopped = true;
      const said = D.logs.map((x) => x.day || '').pop() || '', day = said > (j.day || '') ? said : j.day; // 进度隔一会儿才报一次，日志里的日子可能更新
      if (j.status === 'error') {
        const er = j.error || { line: 0, text: '出了意外的错误' };
        D.issues = [{ line: er.line, text: er.text, time: '', warn: false }]; D.live = true;
        if (!D.logs.length || D.logs[D.logs.length - 1].level !== 'error') D.logs.push({ day, level: 'error', text: (er.line ? '第 ' + er.line + ' 行，' : '') + er.text });
        if (onPy(D)) { drawPy(); if (er.line && D.src.split('\n').length >= er.line) goLine(er.line); $('#issues').scrollIntoView({ block: 'nearest' }); } else toast('「' + D.name + '」运行出错，已经停下。', { label: '去看看', run: () => { S.mode = 'py'; location.hash = '#/rules'; redraw('rules'); } });
      } else {
        D.say = '已停止，没有生成结果。'; D.logs.push({ day, level: 'warn', text: '你点了停止，跑到这一天为止。' });
        if (onPy(D)) { drawPy(); $('#go') && $('#go').focus(); }
      }
      renderNavSub(); return;
    }
  }
  function endHealth(R, h) { R.health = null; R.X.health = h || R.X.health; R.X.hc = { on: false }; drawHealth(R.X); }
  function bindPy() {
    const D = S.py, c = $('#content'), code = $('#code');
    let wait = null, leave = false;
    c.onclick = async (e) => {
      const b = e.target.closest('button'), d = b && b.dataset; if (!b) return;
      if (d.ex) { const x = S.examples.find((y) => y.id === d.ex); putPy(exDoc(x), '已换成「' + x.title + '」。'); return; }
      if (d.sample) { if (!!+d.sample === D.sample) return; Object.assign(D, { sample: !!+d.sample, range: null, rangeErr: null, touched: false }); head('搭规则', $('.lead').textContent, '', D.sample); drawSet(); drawGo(); $('[data-sample="' + d.sample + '"]').focus(); prepPy(D); keepPy(); return; }
      if (d.line) { goLine(+d.line); return; }
      if (d['930']) {
        const ls = D.src.split('\n'), i = +d['930'] - 1;
        ls[i] = ['"', "'"].reduce((l, k) => l.split(k + d.was + k).join(k + '09:30' + k), ls[i]);
        D.src = ls.join('\n'); code.value = D.src; D.issues = D.issues.filter((x) => x.line !== i + 1 || !x.time); drawPy(); keepPy();
        if (untrusted(D)) $('#py-trust').focus(); else runPy();
        return;
      }
      if (b.id === 'go') runPy();
      if (b.id === 'py-stop') { stopPy(); drawGo(); }
      if (b.id === 'py-trust') { D.trusted = D.src; keepPy(); drawGo(); $('#go').focus(); }
      if (b.id === 'py-open') $('#py-in').click();
      if (b.id === 'py-save') { const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([D.src], { type: 'text/x-python' })); a.download = D.name.replace(/\.py$/, '').replace(/[\\/:*?"<>|]/g, '_') + '.py'; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 1000); }
      if (b.id === 'py-funcs') {
        const part = (g) => '<h3>' + g[0] + '</h3><dl class="fn">' + g[1].map((f) => '<dt><code>' + esc(f[0]) + '</code></dt><dd>' + f[1] + '</dd>').join('') + '</dl>';
        $('#funcs-b').innerHTML = '<p class="small muted">函数名和常见的回测平台一样。股票代码写 600000.SH 或 600000.XSHG 都认。</p>' + FUNCS.map(part).join('') + '<h3>用不了的</h3>' + NO_FUNCS.map(part).join('').replace(/h3>/g, 'h4>');
        $('#dlg-funcs').showModal(); $('#funcs-b').scrollTop = 0;
      }
    };
    c.onchange = (e) => { if (e.target.name === 'log-bad') { D.onlyBad = e.target.checked; drawLogs(); } };
    c.oninput = (e) => {
      const t = e.target;
      if (t.name === 'py-from' || t.name === 'py-to') { D[t.name.slice(3)] = t.value; D.touched = true; $('#py-date').innerHTML = ''; }
      if (t.name === 'py-cash') { D.cash = +t.value; t.removeAttribute('aria-invalid'); }
      if (t === code) { D.src = code.value; D.issues = []; paintPy(); drawIssues(); logTitle(D); drawSum(); if (D.outside) drawGo(); }
      clearTimeout(wait); wait = setTimeout(() => { keepPy(); if (t === code) prepPy(D); }, 600);
    };
    code.onkeydown = (e) => {
      if (e.key === 'Escape') { leave = true; return; }
      if (e.key === 'Tab' && !leave && !e.metaKey && !e.ctrlKey) {
        e.preventDefault();
        const v = code.value, a = v.lastIndexOf('\n', code.selectionStart - 1) + 1, z = code.selectionEnd, block = v.slice(a, z).includes('\n');
        if (!e.shiftKey && !block) { document.execCommand('insertText', false, '    '); return; }
        const p = code.selectionStart, old = v.slice(a, z), next = old.replace(e.shiftKey ? /^ {1,4}/gm : /^(?=.)/gm, e.shiftKey ? '' : '    '); // 选了几行，就一起缩进
        if (next === old && (block || !e.shiftKey)) return;
        const end = v.indexOf('\n', a) < 0 ? v.length : v.indexOf('\n', a), row = v.slice(a, end), cut = row.length - row.replace(/^ {1,4}/, '').length;
        if (block) { code.setSelectionRange(a, z); document.execCommand('insertText', false, next); code.setSelectionRange(a, a + next.length); return; }
        if (cut) { code.setSelectionRange(a, a + cut); document.execCommand('delete'); const k = Math.max(a, p - cut); code.setSelectionRange(k, k); }
        return;
      }
      if (e.key === 'Enter' && !e.metaKey && !e.ctrlKey && !e.isComposing) {
        const line = code.value.slice(code.value.lastIndexOf('\n', code.selectionStart - 1) + 1, code.selectionStart);
        e.preventDefault(); document.execCommand('insertText', false, '\n' + /^ */.exec(line)[0] + (/:\s*(#.*)?$/.test(line) ? '    ' : ''));
      }
      if (e.key !== 'Shift') leave = false;
    };
  }
  $('#py-in').addEventListener('change', async (e) => {
    const f = e.target.files[0]; e.target.value = ''; if (!f) return;
    if (!/\.py$/i.test(f.name) || f.size > 1e6) { toast('只能打开 1 MB 以内的 .py 文件。'); return; }
    putPy(pyDoc({ name: f.name, src: (await f.text()).replace(/^\ufeff/, '').replace(/\r\n?/g, '\n').replace(/\t/g, '    '), outside: true }), '已打开「' + f.name + '」。');
  });
  document.addEventListener('click', (e) => { const b = e.target.closest('[data-mode]'); if (b && b.dataset.mode !== S.mode) { S.mode = b.dataset.mode; keepPy(); render(); $('#mode-' + S.mode).focus(); } });
  document.addEventListener('keydown', (e) => { if (e.target.dataset && e.target.dataset.mode && /^Arrow(Left|Right)$/.test(e.key)) { e.preventDefault(); $('#mode-' + (S.mode === 'py' ? 'fill' : 'py')).click(); } });

  // ---------- 图表 ----------
  function nice(lo, hi, n) {
    const raw = (hi - lo || 1) / n, mag = Math.pow(10, Math.floor(Math.log10(raw)));
    const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((x) => x >= raw);
    const a = Math.floor(lo / step) * step, b = Math.ceil(hi / step) * step, ticks = [];
    for (let v = a; v <= b + step / 2; v += step) ticks.push(+v.toFixed(6));
    return { a, b, ticks };
  }
  // 通用折线图。series: [{vals, color, dash, label, w}]，dates 与 vals 对齐；o.bars：画 K 线；o.xl(日期, 上一个日期)：横轴写什么
  function lineChart(o) {
    const W = o.w, H = o.h, L = 52, Rt = o.padR || 92, T = 10, B = 24, n = o.dates.length;
    let lo = Infinity, hi = -Infinity;
    const see = (v) => { if (v != null) { lo = Math.min(lo, v); hi = Math.max(hi, v); } };
    o.series.forEach((s) => s.vals.forEach(see)); (o.extra || []).forEach(see);
    if (lo === hi) { const d = Math.abs(lo) * 0.1 || 1; lo -= d; hi += d; } // 一直没动过，上下留点空，不然画不出来
    const sc = nice(lo, hi, o.ticks || 4);
    const x = (i) => L + (n === 1 ? 0 : i / (n - 1)) * (W - L - Rt);
    const y = (v) => T + (sc.b - v) / (sc.b - sc.a) * (H - T - B);
    let g = '';
    sc.ticks.forEach((t) => { g += '<line class="grid-l" x1="' + L + '" x2="' + (W - Rt) + '" y1="' + y(t).toFixed(1) + '" y2="' + y(t).toFixed(1) + '"/><text x="' + (L - 6) + '" y="' + (y(t) + 4).toFixed(1) + '" text-anchor="end">' + o.yfmt(t) + '</text>'; });
    const xl = o.xl || ((d, p) => { const k = n < 300 ? 7 : 4; return p && p.slice(0, k) === d.slice(0, k) ? '' : k === 4 ? d.slice(0, 4) : +d.slice(5, 7) + ' 月'; });
    const ls = o.dates.map((d, i) => ({ x: x(i), t: xl(d, o.dates[i - 1]) })).filter((l) => l.t);
    ls.filter((l, k) => !ls[k + 1] || ls[k + 1].x - l.x > 56).forEach((l) => { g += '<line class="grid-l" x1="' + l.x.toFixed(1) + '" x2="' + l.x.toFixed(1) + '" y1="' + (H - B) + '" y2="' + (H - B + 4) + '"/><text x="' + (l.x + 2).toFixed(1) + '" y="' + (H - 6) + '">' + l.t + '</text>'; });
    g += '<line class="axis-l" x1="' + L + '" x2="' + (W - Rt) + '" y1="' + (H - B) + '" y2="' + (H - B) + '"/>';
    if (o.band) {
      const x0 = x(o.band.from), x1 = x(o.band.to), mid = Math.max(L + 52, Math.min(W - Rt - 52, (x0 + x1) / 2));
      g += '<rect x="' + x0.toFixed(1) + '" y="' + T + '" width="' + Math.max(2, x1 - x0).toFixed(1) + '" height="' + (H - T - B) + '" fill="var(--band)"/><text x="' + mid.toFixed(1) + '" y="' + (T + 13) + '" text-anchor="middle" class="lbl-2 band-l">' + o.band.label + '</text>';
    }
    if (o.base != null) g += '<line x1="' + L + '" x2="' + (W - Rt) + '" y1="' + y(o.base).toFixed(1) + '" y2="' + y(o.base).toFixed(1) + '" stroke="var(--border-strong)" stroke-dasharray="1 3"/>';
    if (o.bars) {
      const bw = Math.max(1.2, Math.min(11, (W - L - Rt) / n * 0.68));
      o.bars.forEach((c, i) => {
        if (!c) return;
        const cx = x(i).toFixed(1), left = (x(i) - bw / 2).toFixed(1);
        if (c[4]) { g += '<line x1="' + left + '" x2="' + (x(i) + bw / 2).toFixed(1) + '" y1="' + y(c[3]).toFixed(1) + '" y2="' + y(c[3]).toFixed(1) + '" stroke="var(--text-3)"/>'; return; }
        const up = c[3] >= c[0], col = up ? 'var(--up)' : 'var(--down)', t = y(Math.max(c[0], c[3])), h = Math.max(1, y(Math.min(c[0], c[3])) - t);
        g += '<line x1="' + cx + '" x2="' + cx + '" y1="' + y(c[1]).toFixed(1) + '" y2="' + y(c[2]).toFixed(1) + '" stroke="' + col + '"/><rect x="' + left + '" y="' + t.toFixed(1) + '" width="' + bw.toFixed(1) + '" height="' + h.toFixed(1) + '" fill="' + (up ? 'var(--surface)' : col) + '" stroke="' + col + '"/>';
      });
    }
    const ends = [];
    o.series.forEach((s) => {
      let d = '', pen = false, lv = null;
      s.vals.forEach((v, i) => { if (v == null) { pen = false; return; } d += (pen ? 'L' : 'M') + x(i).toFixed(1) + ' ' + y(v).toFixed(1); pen = true; lv = v; });
      g += '<path d="' + d + '" fill="none" stroke="' + s.color + '" stroke-width="' + (s.w || 2) + '" stroke-linejoin="round"' + (s.dash ? ' stroke-dasharray="' + s.dash + '"' : '') + '/>';
      if (s.label && lv != null) ends.push({ y: y(lv), s });
    });
    // 末端直接标注，避免重叠，也不出图的下边
    ends.sort((a, b) => a.y - b.y);
    for (let i = 1; i < ends.length; i++) ends[i].y = Math.max(ends[i].y, ends[i - 1].y + 30);
    for (let i = ends.length - 1, max = H - 20; i >= 0; i--, max -= 30) ends[i].y = Math.min(ends[i].y, max);
    ends.forEach((e) => { g += '<text x="' + (W - Rt + 8) + '" y="' + (e.y + 1).toFixed(1) + '" class="lbl-strong">' + e.s.label + '</text>' + (e.s.sub ? '<text x="' + (W - Rt + 8) + '" y="' + (e.y + 15).toFixed(1) + '" class="lbl-2">' + e.s.sub + '</text>' : ''); });
    g += '<line class="hair" id="' + o.id + '-hair" x1="0" x2="0" y1="' + T + '" y2="' + (H - B) + '" visibility="hidden"/>';
    return { svg: '<svg class="chart" id="' + o.id + '" viewBox="0 0 ' + W + ' ' + H + '" width="100%" role="img" aria-label="' + esc(o.label) + '" tabindex="0">' + g + '</svg>', x, y, L, Rt, W, H, n };
  }
  // 悬停 / 方向键：十字线 + 提示
  function attachHover(id, geo, info) {
    const svg = document.getElementById(id), hair = document.getElementById(id + '-hair'), n = geo.n;
    const tip = document.createElement('div');
    tip.className = 'tip'; tip.setAttribute('role', 'status'); tip.style.cssText = 'position:absolute;top:0;transform:none;';
    svg.parentElement.style.position = 'relative'; svg.parentElement.appendChild(tip);
    let cur = n - 1;
    const show = (i) => {
      cur = Math.max(0, Math.min(n - 1, i));
      const at = geo.x(cur), left = at / geo.W * 100;
      hair.setAttribute('x1', at); hair.setAttribute('x2', at); hair.setAttribute('visibility', 'visible');
      tip.innerHTML = info(cur);
      tip.style.left = left > 60 ? 'auto' : 'calc(' + left + '% + 10px)'; tip.style.right = left > 60 ? 'calc(' + (100 - left) + '% + 10px)' : 'auto';
      tip.style.opacity = 1; tip.style.visibility = 'visible';
    };
    const hide = () => { hair.setAttribute('visibility', 'hidden'); tip.style.opacity = 0; tip.style.visibility = 'hidden'; };
    svg.addEventListener('mousemove', (e) => { const r = svg.getBoundingClientRect(); show(Math.round(((e.clientX - r.left) / r.width * geo.W - geo.L) / (geo.W - geo.L - geo.Rt) * (n - 1))); });
    svg.addEventListener('mouseleave', hide); svg.addEventListener('blur', hide); svg.addEventListener('focus', () => show(cur));
    svg.addEventListener('keydown', (e) => {
      const to = { ArrowRight: cur + 1, ArrowLeft: cur - 1, PageUp: cur - 20, PageDown: cur + 20, Home: 0, End: n - 1 }[e.key];
      if (e.key === 'Escape') hide(); else if (to != null) { e.preventDefault(); show(to); }
    });
  }

  // ---------- 3 看结果 ----------
  const ST = { pass: ['通过', 'check'], fail: ['没通过', 'x'], na: ['不适用', 'minus'], few: ['样本不足', 'few'] };
  const stateChip = (k) => '<span class="state ' + k + '">' + ic(ST[k][1]) + ST[k][0] + '</span>';
  const FIXED = '历史结果不代表以后，体检只说明这个结果有多可靠，不说该不该买。';
  const how = (r, stamp) => ({
    hold: (isFut(r) ? '股指期货的对照是：第一天开盘同样做多最多 ' + r.lots + ' 手主力连续合约，合约价值不超过本金，一直拿到最后。' : '同一标的、同一段时间、同样的本金和费用，第一天开盘买入，一直拿到最后。') + '比总收益：规则的总收益不低于它，算通过。最多回落一起列出来，方便对比，不参与判断。',
    top3: '把买和卖配成一笔笔完整交易（先买的先卖），最后还拿着的按收盘价算。去掉盈利最多的 3 笔，剩下的合计盈亏大于 0，算通过。完整交易少于 10 笔，算样本不足。原结果没赚钱，算不适用。',
    params: '每个数字分别加减 20%（取整，至少变 1），一次只改一个，全部重跑。改动后的结果都赚钱，算通过。原结果没赚钱，算不适用。',
    split: '把时间段按交易日分成前后两半，各自从本金重新跑。两半都赚钱，算通过。整段不足 480 个交易日，或者有一半的完整交易少于 3 笔，算样本不足。',
    costs: (stamp ? '佣金率、最低佣金、印花税和滑点' : '佣金率、最低佣金和滑点') + '全部翻倍，重跑。仍然赚钱，算通过。原结果没赚钱，算不适用。',
  });
  const words = (r) => (isFut(r) ? (short(r) ? { buy: '平空', sell: '开空' } : { buy: '开多', sell: '平多' }) : { buy: '买入', sell: '卖出' });
  const feeWord = (X) => (X.stamp ? '佣金和印花税' : '佣金');
  const fig = (l, v, sub, cls) => '<div class="fig"><div class="f-l">' + l + '</div><div class="f-v' + (cls ? ' ' + cls : '') + '">' + v + '</div><div class="f-s">' + sub + '</div></div>';
  const signCls = (x) => (x > 0.0005 ? 'pos' : x < -0.0005 ? 'neg' : '');
  const nw = (t) => '<span class="nw">' + t + '</span>';

  function drawdownSeries(equity) {
    let peak = equity[0] || 1;
    return equity.map((v) => { if (v > peak) peak = v; return peak > 0 ? v / peak - 1 : 0; });
  }

  function ddChart(id, dates, equity) {
    const dd = drawdownSeries(equity), W = 720, H = 112, L = 52, Rt = 92, T = 8, B = 22, n = dates.length;
    const minDD = Math.min(-0.02, ...dd), sc = nice(minDD, 0, 2);
    const x = (i) => L + (n === 1 ? 0 : i / (n - 1)) * (W - L - Rt);
    const y = (v) => T + (0 - v) / (0 - sc.a || 1) * (H - T - B);
    let g = '';
    sc.ticks.filter((t) => t <= 0).forEach((t) => {
      g += '<line class="grid-l" x1="' + L + '" x2="' + (W - Rt) + '" y1="' + y(t).toFixed(1) + '" y2="' + y(t).toFixed(1) + '"/><text x="' + (L - 6) + '" y="' + (y(t) + 4).toFixed(1) + '" text-anchor="end">' + Math.round(t * 100) + '%</text>';
    });
    const dLine = dd.map((v, i) => (i ? 'L' : 'M') + x(i).toFixed(1) + ' ' + y(v).toFixed(1)).join('');
    const dArea = dLine + 'L' + x(n - 1).toFixed(1) + ' ' + y(0).toFixed(1) + 'L' + x(0).toFixed(1) + ' ' + y(0).toFixed(1) + 'Z';
    g += '<path class="area-dd" d="' + dArea + '"/><path class="line-dd" d="' + dLine + '"/>';
    g += '<text x="' + (W - Rt + 8) + '" y="' + (y(dd[n - 1]) + 4).toFixed(1) + '" class="lbl-2">当前 ' + pct(dd[n - 1]) + '</text>';
    g += '<line class="hair" id="' + id + '-hair" x1="0" x2="0" y1="' + T + '" y2="' + (H - B) + '" visibility="hidden"/>';
    return { svg: '<svg class="chart" id="' + id + '" viewBox="0 0 ' + W + ' ' + H + '" width="100%" role="img" aria-label="回撤曲线" tabindex="0">' + g + '</svg>', x, y, L, Rt, W, H, n, dd };
  }

  function tradeStats(X) {
    const D = X.dates, n = D.length || 1;
    const yrs = Math.max(1 / 252, (new Date(D[n - 1]) - new Date(D[0])) / 31557600000);
    let emptyDays = 0;
    if (isMulti(X)) {
      for (let i = 0; i < n; i++) if (posAt(X, i)[1].length === 0) emptyDays++;
    } else {
      const byDay = new Map();
      X.trades.forEach((t) => {
        if (t.status !== 'filled' && t.status !== 'delisted') return;
        const arr = byDay.get(t.i) || []; arr.push(t); byDay.set(t.i, arr);
      });
      let qty = 0;
      for (let i = 0; i < n; i++) {
        (byDay.get(i) || []).forEach((t) => {
          if (t.status === 'delisted') qty = 0;
          else qty += (t.side === 'buy' ? 1 : -1) * t.qty;
        });
        if (Math.abs(qty) < 1e-6) emptyDays++;
      }
    }
    const emptyRate = emptyDays / n;
    const freq = X.sum.trades / yrs;
    const friction = X.sum.fees + X.sum.slip;
    const frictionPct = X.rule.cash > 0 ? friction / X.rule.cash : 0;
    const calmar = X.sum.dd > 0.001 ? (X.sum.annual / X.sum.dd).toFixed(2) : '—';
    return { yrs, emptyRate, freq, friction, frictionPct, calmar };
  }

  function openShareCard(X) {
    const r = X.rule, s = X.sum, st = tradeStats(X), D = X.dates, dd = drawdownSeries(X.equity);
    const W = 1200, H = 780, dpr = 2;
    const cv = document.createElement('canvas');
    cv.width = W * dpr; cv.height = H * dpr;
    const ctx = cv.getContext('2d');
    ctx.scale(dpr, dpr);
    const font = '"Inter", -apple-system, BlinkMacSystemFont, "PingFang SC", "Noto Sans CJK SC", sans-serif';
    const rrect = (x, y, w, h, rad) => {
      ctx.beginPath(); ctx.moveTo(x + rad, y); ctx.arcTo(x + w, y, x + w, y + h, rad);
      ctx.arcTo(x + w, y + h, x, y + h, rad); ctx.arcTo(x, y + h, x, y, rad); ctx.arcTo(x, y, x + w, y, rad); ctx.closePath();
    };
    // Background canvas
    ctx.fillStyle = '#F1F5F9'; ctx.fillRect(0, 0, W, H);
    // Main card
    rrect(28, 28, W - 56, H - 56, 20); ctx.fillStyle = '#FFFFFF'; ctx.fill();
    ctx.strokeStyle = '#E2E8F0'; ctx.lineWidth = 1.5; ctx.stroke();

    // Header
    rrect(64, 62, 34, 34, 8); ctx.fillStyle = '#2563EB'; ctx.fill();
    ctx.strokeStyle = '#FFFFFF'; ctx.lineWidth = 2.2; ctx.lineCap = 'round'; ctx.lineJoin = 'round';
    ctx.beginPath(); ctx.moveTo(73, 84); ctx.lineTo(79, 77); ctx.lineTo(84, 81); ctx.lineTo(91, 72); ctx.stroke();
    ctx.fillStyle = '#0F172A'; ctx.font = '700 22px ' + font;
    ctx.fillText(isMulti(X) ? r.name : (TPL[r.template] + ' · ' + r.name), 110, 86);

    // Health badge
    const hTxt = X.health ? '回测体检通过 ' + X.health.passed + ' / ' + X.health.n + ' 项' : '本地回测成绩单';
    ctx.font = '600 13px ' + font;
    const hw = ctx.measureText(hTxt).width + 26;
    rrect(W - 64 - hw, 64, hw, 30, 15); ctx.fillStyle = '#EFF6FF'; ctx.fill();
    ctx.fillStyle = '#1D4ED8'; ctx.fillText(hTxt, W - 64 - hw + 13, 84);

    // Subtitle
    ctx.fillStyle = '#64748B'; ctx.font = '400 14px ' + font;
    const subLine = (isMulti(X) ? 'Python 策略' : ruleDetail(r)) + '   |   ' + r.start + ' 至 ' + r.end + '   |   本金 ' + nf.format(r.cash) + ' 元' + (r.sample ? '   |   示例数据' : '');
    ctx.fillText(subLine, 64, 122);

    // 6 KPI Cards
    const kpis = [
      { l: '总收益', v: pct(s.ret, true), sub: '期末 ' + nf.format(Math.round(s.final)) + ' 元', col: s.ret >= 0 ? '#DC2626' : '#059669' },
      { l: '年化收益', v: pct(s.annual, true), sub: '收益回撤比 ' + st.calmar, col: s.annual >= 0 ? '#DC2626' : '#059669' },
      { l: '最大回撤', v: pct(s.dd), sub: s.dd ? ym(D[s.dd_from]) + ' ~ ' + ym(D[s.dd_to]) : '无回撤', col: '#0F172A' },
      { l: '出手频次 / 空仓率', v: st.freq.toFixed(1) + ' 次/年', sub: '空仓率 ' + (st.emptyRate * 100).toFixed(0) + '% · 共 ' + s.trades + ' 次', col: '#0F172A' },
      { l: '双边摩擦损耗', v: nf.format(Math.round(st.friction)) + ' 元', sub: '占本金 ' + (st.frictionPct * 100).toFixed(2) + '%（费+滑点）', col: '#0F172A' },
      { l: isMulti(X) ? (X.bench ? X.bench.name : '比较基准') : '一直拿着不动', v: isMulti(X) ? (X.bench ? pct(X.bench.ret, true) : '—') : pct(X.hold.ret, true), sub: '同期买入持有对照', col: '#475569' },
    ];
    const gx = 64, gy = 146, gap = 14, cw = (W - 128 - gap * 2) / 3, ch = 84;
    kpis.forEach((k, idx) => {
      const col = idx % 3, row = Math.floor(idx / 3), x0 = gx + col * (cw + gap), y0 = gy + row * (ch + gap);
      rrect(x0, y0, cw, ch, 12); ctx.fillStyle = '#F8FAFC'; ctx.fill();
      ctx.strokeStyle = '#E2E8F0'; ctx.lineWidth = 1; ctx.stroke();
      ctx.fillStyle = '#64748B'; ctx.font = '500 12.5px ' + font; ctx.fillText(k.l, x0 + 16, y0 + 25);
      ctx.fillStyle = k.col; ctx.font = '700 24px ' + font; ctx.fillText(k.v, x0 + 16, y0 + 55);
      ctx.fillStyle = '#64748B'; ctx.font = '400 12px ' + font; ctx.fillText(k.sub, x0 + 16, y0 + 73);
    });

    // Equity + Drawdown Dual Chart Box
    const bx = 64, by = 344, bw = W - 128, bh = 336;
    rrect(bx, by, bw, bh, 14); ctx.fillStyle = '#FFFFFF'; ctx.fill();
    ctx.strokeStyle = '#E2E8F0'; ctx.lineWidth = 1; ctx.stroke();

    // Chart header & legend
    ctx.fillStyle = '#0F172A'; ctx.font = '600 14px ' + font; ctx.fillText('资金净值与回撤轨迹', bx + 20, by + 28);
    ctx.fillStyle = '#2563EB'; ctx.fillRect(bx + bw - 210, by + 21, 16, 3);
    ctx.fillStyle = '#475569'; ctx.font = '500 12px ' + font; ctx.fillText('本策略', bx + bw - 188, by + 27);
    const refVals = isMulti(X) ? (X.bench && X.bench.vals) : X.hold.equity;
    if (refVals) {
      ctx.strokeStyle = '#94A3B8'; ctx.lineWidth = 2; ctx.setLineDash([4, 3]);
      ctx.beginPath(); ctx.moveTo(bx + bw - 126, by + 22); ctx.lineTo(bx + bw - 110, by + 22); ctx.stroke(); ctx.setLineDash([]);
      ctx.fillText(isMulti(X) ? X.bench.name : '一直拿着', bx + bw - 104, by + 27);
    }

    // Draw Equity panel
    const px0 = bx + 68, pw = bw - 92, py0 = by + 44, ph = 178, n = D.length;
    const allV = X.equity.concat(refVals || []).filter((v) => v != null);
    let lo = Math.min(...allV), hi = Math.max(...allV);
    if (lo === hi) { lo *= 0.9; hi *= 1.1; }
    const ex = (i) => px0 + (n <= 1 ? 0 : i / (n - 1)) * pw;
    const ey = (v) => py0 + (hi - v) / (hi - lo) * ph;
    ctx.strokeStyle = '#F1F5F9'; ctx.lineWidth = 1;
    for (let k = 0; k <= 3; k++) {
      const v = lo + (hi - lo) * k / 3, yy = ey(v);
      ctx.beginPath(); ctx.moveTo(px0, yy); ctx.lineTo(px0 + pw, yy); ctx.stroke();
      ctx.fillStyle = '#94A3B8'; ctx.font = '400 11px ' + font; ctx.textAlign = 'right';
      ctx.fillText(wan(v), px0 - 10, yy + 4);
    }
    ctx.textAlign = 'left';
    if (refVals) {
      ctx.strokeStyle = '#94A3B8'; ctx.lineWidth = 1.6; ctx.setLineDash([5, 4]);
      ctx.beginPath();
      refVals.forEach((v, i) => { if (v != null) { if (i === 0) ctx.moveTo(ex(i), ey(v)); else ctx.lineTo(ex(i), ey(v)); } });
      ctx.stroke(); ctx.setLineDash([]);
    }
    // Strategy area + line
    ctx.beginPath();
    X.equity.forEach((v, i) => { if (i === 0) ctx.moveTo(ex(i), ey(v)); else ctx.lineTo(ex(i), ey(v)); });
    ctx.strokeStyle = '#2563EB'; ctx.lineWidth = 2.4; ctx.stroke();
    ctx.lineTo(ex(n - 1), py0 + ph); ctx.lineTo(ex(0), py0 + ph); ctx.closePath();
    const grad = ctx.createLinearGradient(0, py0, 0, py0 + ph);
    grad.addColorStop(0, 'rgba(37,99,235,0.16)'); grad.addColorStop(1, 'rgba(37,99,235,0.0)');
    ctx.fillStyle = grad; ctx.fill();

    // Draw Drawdown panel below
    const dy0 = by + 236, dh = 68, minDD = Math.min(-0.02, ...dd);
    const dy = (v) => dy0 + (0 - v) / (0 - minDD) * dh;
    ctx.strokeStyle = '#E2E8F0'; ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(px0, dy0); ctx.lineTo(px0 + pw, dy0); ctx.stroke();
    ctx.fillStyle = '#94A3B8'; ctx.font = '400 11px ' + font; ctx.textAlign = 'right';
    ctx.fillText('0%', px0 - 10, dy0 + 4); ctx.fillText(Math.round(minDD * 100) + '%', px0 - 10, dy0 + dh + 4);
    ctx.textAlign = 'left';
    ctx.beginPath();
    dd.forEach((v, i) => { if (i === 0) ctx.moveTo(ex(i), dy(v)); else ctx.lineTo(ex(i), dy(v)); });
    ctx.strokeStyle = '#059669'; ctx.lineWidth = 1.6; ctx.stroke();
    ctx.lineTo(ex(n - 1), dy0); ctx.lineTo(ex(0), dy0); ctx.closePath();
    ctx.fillStyle = 'rgba(5,150,105,0.14)'; ctx.fill();

    // Date ticks
    ctx.fillStyle = '#64748B'; ctx.font = '400 11.5px ' + font;
    ctx.fillText(D[0], px0, by + bh - 10);
    ctx.textAlign = 'center'; ctx.fillText(D[Math.floor(n / 2)], px0 + pw / 2, by + bh - 10);
    ctx.textAlign = 'right'; ctx.fillText(D[n - 1], px0 + pw, by + bh - 10);
    ctx.textAlign = 'left';

    // Footer watermark
    ctx.fillStyle = '#0F172A'; ctx.font = '600 13px ' + font;
    ctx.fillText('Powered by AziQuant · Open Source (Apache-2.0)', 64, H - 54);
    ctx.fillStyle = '#64748B'; ctx.font = '400 12.5px ' + font; ctx.textAlign = 'right';
    ctx.fillText('纯本地计算 · 仅供学习研究，不构成投资建议', W - 64, H - 54);
    ctx.textAlign = 'left';

    const url = cv.toDataURL('image/png');
    $('#share-img').src = url;
    $('#share-dl').onclick = () => {
      const a = document.createElement('a');
      a.href = url; a.download = 'AziQuant_' + (isMulti(X) ? r.name : TPL[r.template] + '_' + r.name).replace(/[\\/:*?"<>|\s]+/g, '_') + '.png';
      a.click();
    };
    $('#dlg-share').showModal();
  }

  function renderResults() {
    const X = S.result;
    if (!X) {
      head('看结果', '回测跑完后，结果会出现在这里。', '');
      $('#content').innerHTML = '<div class="panel cmp-empty"><p style="font-size:16px;color:var(--text)">还没跑过回测。</p><p style="margin:8px 0 16px">可以先看一个现成例子，或者从「我的记录」里打开以前存的。</p><button class="btn primary" type="button" id="demo">先看一个现成例子</button> <a class="btn" href="#/rules">去搭规则</a></div>';
      $('#demo').onclick = (e) => runDemo(e.currentTarget);
      return;
    }
    if (isMulti(X)) { renderMulti(); return; }
    const r = X.rule, s = X.sum, H = X.health, D = X.dates, st = tradeStats(X);
    head('看结果', esc(TPL[r.template] + '（' + ruleDetail(r) + '）') + ' · ' + esc(r.name) + (isFut(r) ? (short(r) ? '，做空' : '，做多') : '') + ' · ' + r.start + ' 到 ' + r.end + ' · 本金 ' + nf.format(r.cash) + ' 元',
      '<button class="btn" type="button" data-edit="1">' + ic('back') + '改规则</button>' +
      '<button class="btn" type="button" id="share-btn">' + ic('share') + '导出分享图</button>' +
      (X.saved_at ? '<a class="btn" href="#/records">' + ic('check') + '已存，去我的记录</a>' : '<button class="btn' + (S.demo ? '' : ' primary') + '" type="button" id="save" title="快捷键 ' + MOD + ' + S">' + ic('save') + '存到我的记录</button>'), r.sample);
    const fills = X.trades.filter((t) => t.status === 'filled'), buys = fills.filter((t) => t.side === 'buy').length, sells = fills.length - buys;
    const opens = short(r) ? sells : buys;
    const figs =
      fig('总收益', pct(s.ret, true), nw(nf.format(r.cash) + ' 元') + ' → ' + nw(nf.format(s.final) + ' 元') + (s.open_trips ? '（期末仍持仓）' : '') + '。', signCls(s.ret)) +
      fig('一直拿着不动', pct(X.hold.ret, true), isFut(r) ? '同等最多 ' + r.lots + ' 手做多持有对照。' : '同期买入持有对照，便于衡量超额收益。', signCls(X.hold.ret)) +
      fig('年化收益', pct(s.annual, true), '收益回撤比 ' + nw(st.calmar) + '（年化 ÷ 最大回撤）。', signCls(s.annual)) +
      fig('最大回撤', pct(s.dd), s.dd ? nw(ym(D[s.dd_from]) + ' ~ ' + ym(D[s.dd_to])) + '，高点 ' + nw(nf.format(X.equity[s.dd_from])) + ' → ' + nw(nf.format(X.equity[s.dd_to])) + '。' : '全程无显著回撤。') +
      fig('出手频次 / 空仓率', st.freq.toFixed(1) + '<small>次/年</small>', '空仓率 ' + nw((st.emptyRate * 100).toFixed(0) + '%') + ' · 共 ' + s.trades + ' 次（' + (isFut(r) ? '开 ' + opens + ' 平 ' + (fills.length - opens) : '买 ' + buys + ' 卖 ' + sells) + '，' + s.trips + ' 笔完整）。') +
      fig('双边摩擦损耗', nf.format(st.friction) + '<small>元</small>', '占本金 ' + nw((st.frictionPct * 100).toFixed(2) + '%') + '：' + feeWord(X) + ' ' + nw(nf.format(s.fees)) + ' + 滑点 ' + nw(nf.format(s.slip)) + '。');
    const eq = lineChart({ id: 'eq', w: 720, h: 256, dates: D, label: '资金变化：这条规则和一直拿着不动', base: r.cash, yfmt: wan,
      series: [{ vals: X.hold.equity, color: 'var(--series-ref)', dash: '5 4', w: 1.75, label: '一直拿着', sub: pct(X.hold.ret, true) }, { vals: X.equity, color: 'var(--series-1)', w: 2.2, label: '这条规则', sub: pct(s.ret, true) }],
      band: s.dd > 0.02 ? { from: s.dd_from, to: s.dd_to, label: '最多回落 ' + pct(s.dd) } : null });
    const ddc = ddChart('dd-ch', D, X.equity);
    const HOW = how(r, X.stamp);
    const items = H.items.map((c) => '<li class="h-item"><h3>' + esc(c.title) + '</h3>' + stateChip(c.status) +
      (c.key === 'hold' ? '<table class="mini"><thead><tr><th scope="col"><span class="sr-only">项目</span></th><th scope="col">这条规则</th><th scope="col">一直拿着</th></tr></thead><tbody><tr><th scope="row">总收益</th><td>' + pct(c.numbers.rule, true) + '</td><td>' + pct(c.numbers.hold, true) + '</td></tr><tr><th scope="row">最多从高点回落</th><td>' + pct(c.numbers.rule_dd) + '</td><td>' + pct(c.numbers.hold_dd) + '</td></tr></tbody></table>' : '<p>' + esc(c.text) + '</p>') +
      '<details class="how"><summary>' + ic('chev') + '怎么算的</summary><div>' + HOW[c.key] + '</div></details></li>').join('');
    const health = '<section class="panel health" aria-labelledby="hc-h"><div class="panel-h"><h2 id="hc-h">回测体检</h2><span class="grow"></span><span class="h-score">通过 <span class="num">' + H.passed + ' / ' + H.n + '</span> 项</span>' +
      (H.made ? '' : '<p class="h-lost">这个规则在这段时间没赚钱</p>') + '</div><p class="h-fixed">' + FIXED + '</p><ul class="h-list">' + items + '</ul></section>';
    const demo = S.demo ? '<div class="demo-bar"><div><strong>30 秒体验示例（内置演示数据）</strong><p>左边是净值与回撤双图及摩擦拆解，右边是五项稳健性体检。点击「导出分享图」可一键生成高清成绩单海报。</p></div><button class="btn" type="button" data-edit="1">改改这条规则</button><a class="btn primary" href="#/data">导入我的数据 ' + ic('arrow') + '</a></div>' : '';
    $('#content').innerHTML = demo +
      '<div class="res-top"><section class="panel" aria-labelledby="fig-h"><h2 class="sr-only" id="fig-h">主要数字</h2><div class="figs">' + figs + '</div>' +
      '<div class="chart-wrap"><div class="chart-cap"><span>资金净值变化（元）<a class="btn link xs" href="#tr-h" data-jump style="margin-left:10px">往下看每次买卖的原因 ↓</a></span><span class="legend"><span><i class="sw" style="color:var(--series-1)"></i>这条规则</span><span><i class="sw dash" style="color:var(--series-ref)"></i>一直拿着不动</span><span><i class="sw" style="border-top:8px solid var(--band);vertical-align:-2px"></i>最大回撤区间</span></span></div>' + eq.svg + '</div>' +
      '<div class="dd-wrap"><div class="chart-cap"><span>动态回撤（相对历史高点）</span><span class="xs faint">悬停或用方向键查看当日回撤</span></div>' + ddc.svg + '</div>' +
      X.notes.map((t) => '<p class="limit-note">' + ic('info') + '<span>' + esc(t) + '。</span></p>').join('') + '</section>' + health + '</div>' + tradesPanel();
    attachHover('eq', eq, (i) => '<b>' + D[i] + '</b><br>这条规则 ' + nf.format(X.equity[i]) + ' 元<br>一直拿着 ' + nf.format(X.hold.equity[i]) + ' 元');
    attachHover('dd-ch', ddc, (i) => '<b>' + D[i] + '</b><br>相对高点回撤 ' + pct(ddc.dd[i]));
    bindPx(); bindResults();
  }

  // 图上的标记：成交的买卖，和想买卖但没成交的。one()：多只结果里点开的那一只，或者整份结果
  const one = () => S.one || S.result;
  const KIND = { limitup: '涨停没买进', limitdown: '跌停没卖出', suspend: '停牌，当天作废', poor: '钱不够，没买', other: '没成交' };
  const markKind = (t) => (t.status === 'filled' ? t.side : t.status === 'delisted' ? 'sell' : KIND[t.why_not] ? t.why_not : 'other');
  const kindName = (r, t) => (t.status === 'filled' ? words(r)[t.side] : t.status === 'expired' ? '到期没成交' : t.status === 'adjust' ? t.action || '除权' : t.status === 'delisted' ? '退市' : KIND[markKind(t)]);
  const markers = () => one().trades.map((t, k) => Object.assign({ id: 'm' + k, kind: markKind(t) }, t)).filter((t) => t.status === 'filled' || t.status === 'rejected' || t.status === 'delisted');
  const SPANS = [[21, '1 个月'], [62, '3 个月'], [122, '半年'], [244, '整年']];
  function setWin(from, span) {
    const hi = one().dates.length - 1, a = Math.max(0, Math.min(from, hi - span + 1));
    S.win = { span, a, b: Math.min(hi, a + span - 1) };
  }
  const showBar = (i, span) => setWin(i - Math.floor(span / 2), span);
  const SHAPE = { buy: '<path class="m-buy" d="M0 -6 L6 5 L-6 5 Z"/>', sell: '<path class="m-sell" d="M0 6 L6 -5 L-6 -5 Z"/>', limitup: '<path class="m-limit" d="M0 -6 L6 5 L-6 5 Z"/>', limitdown: '<path class="m-limitdown" d="M0 6 L6 -5 L-6 -5 Z"/>', suspend: '<rect class="m-susp" x="-5" y="-5" width="10" height="10"/>', poor: '<circle class="m-susp" r="5"/>', other: '<circle class="m-susp" r="5"/>' };
  const shape = (k, n) => '<svg width="' + n + '" height="' + n + '" viewBox="-7 -7 14 14" aria-hidden="true">' + SHAPE[k] + '</svg>';
  function tradesPanel() {
    const X = one(), r = X.rule, D = X.dates, M = markers(), W = words(r), P = X.multi ? pxc.bind(null, r.code) : (v) => px(r, v);
    if (!S.win) {
      const m = M.find((x) => x.status === 'rejected') || M[0];
      S.sel = m ? m.id : null; showBar(m ? m.i : 0, 62);
    }
    const { a, b, span } = S.win, K = S.chart === 'k', vis = M.filter((m) => m.i >= a && m.i <= b);
    if (!vis.find((m) => m.id === S.sel)) S.sel = (vis.find((m) => m.status === 'rejected') || vis[0] || {}).id || null;
    const bars = X.bars.slice(a, b + 1), top = (c) => (K ? c[1] : c[3]), low = (c) => (K ? c[2] : c[3]);
    const seenBars = bars.filter(Boolean), lo = Math.min(...seenBars.map(low)), hi = Math.max(...seenBars.map(top));
    // 标记放在左右几根 K 线的最高点上面或最低点下面，不盖住价格；留多宽看一根 K 线占多少
    const near = Math.ceil(12 / (624 / bars.length));
    vis.forEach((m) => {
      const around = bars.slice(Math.max(0, m.i - a - near), m.i - a + near + 1).filter(Boolean);
      m.below = m.kind === 'limitup' || m.kind === 'buy' || (m.kind !== 'limitdown' && m.side === 'buy');
      m.v = !around.length ? m.price || lo : m.below ? Math.min(...around.map(low)) : Math.max(...around.map(top));
    });
    const cols = ['var(--series-2)', 'var(--series-7)'];
    const ch = lineChart({ id: 'px', w: 760, h: 290, dates: D.slice(a, b + 1), padR: 84, ticks: 6, bars: K ? bars : null,
      series: (K ? [] : [{ vals: bars.map((c) => c && c[3]), color: 'var(--text-2)', w: 1.5, label: '收盘价' }]).concat(X.lines.map((l, k) => ({ vals: l.vals.slice(a, b + 1), color: cols[k], w: 1.5, label: l.label }))),
      extra: [lo, hi].concat(vis.map((m) => m.v + (m.below ? -0.16 : 0.16) * (hi - lo))),
      label: r.name + ' ' + D[a] + ' 到 ' + D[b] + ' 的' + (K ? ' K 线' : '收盘价') + '和买卖点',
      xl: (d, p) => { const m = +d.slice(5, 7); if (span <= 21) return !p || +d.slice(8) % 5 === 0 ? m + '-' + d.slice(8) : ''; if (p && p.slice(0, 7) === d.slice(0, 7)) return ''; return m === 1 || !p ? d.slice(0, 7) : span > 130 && m % 2 === 0 ? '' : m + ' 月'; },
      yfmt: (v) => (hi >= 1000 ? nf.format(v) : v.toFixed(hi < 10 ? 2 : 1)) });
    S.px = ch;
    const btns = vis.map((m) => '<button type="button" class="mk-btn" data-mk="' + m.id + '" aria-pressed="' + (m.id === S.sel) + '" style="left:' + (ch.x(m.i - a) / ch.W * 100).toFixed(2) + '%;top:calc(' + (ch.y(m.v) / ch.H * 100).toFixed(2) + '% ' + (m.below ? '+' : '-') + ' 18px)" aria-label="' + D[m.i] + ' ' + kindName(r, m) + '">' + shape(m.kind, 14) + '</button>').join('');
    const cur = D[Math.floor((a + b) / 2)].slice(0, 4), years = [...new Set(D.map((d) => d.slice(0, 4)))];
    const seg = (list, on, key, label) => '<div class="seg" role="group" aria-label="' + label + '">' + list.map((k) => '<button type="button" data-' + key + '="' + k[0] + '" aria-pressed="' + (k[0] === on) + '">' + k[1] + '</button>').join('') + '</div>';
    const pan = (d, dis, t) => '<button class="btn sm" type="button" data-pan="' + d + '" aria-label="' + t + '" title="' + t + '"' + (dis ? ' disabled' : '') + '>' + ic(d < 0 ? 'back' : 'arrow') + '</button>';
    const seen = ['buy', 'sell'].concat(Object.keys(KIND).filter((k) => M.some((m) => m.kind === k)));
    const why = (t) => (X.multi ? (t.status === 'rejected' ? esc(missText(t)) : t.status === 'delisted' ? goneText(t) : t.status === 'adjust' ? esc(t.note || '分红或送股折成了股数。') : '') + (t.line ? '脚本第 ' + t.line + ' 行下的单。' : '') : esc(t.reason) + (t.status === 'filled' || !t.note ? '' : '。' + esc(t.note)));
    const cell = (v, f) => '<td class="n">' + (v ? f(v) : '—') + '</td>';
    const rows = X.trades.map((t) => '<tr><td class="num nw">' + D[t.i] + '</td><td class="nw">' + kindName(r, t) + '</td>' + (t.status === 'filled' ? cell(t.price, P) + cell(t.qty, (v) => nfq.format(v) + ' ' + qtyWord(r)) : '<td class="n">—</td><td class="n">—</td>') + (t.status === 'filled' ? '<td class="n">' + nf2.format(t.fee) + '</td>' : cell(t.fee, (v) => nf2.format(v))) + '<td>' + why(t) + '</td></tr>').join('');
    const other = X.trades.length - X.sum.trades;
    return '<section class="panel trades" aria-labelledby="tr-h"><div class="panel-h">' + (X.multi ? '<button class="btn sm" type="button" id="mv-back">' + ic('back') + '回到' + (S.mv.tab === 'swap' ? '这次换仓' : '这天的持仓') + '</button><h2 id="tr-h" tabindex="-1">' + esc(r.name) + ' <span class="num muted" style="font-weight:400">' + (r.name === r.code ? '' : esc(r.code)) + '</span></h2><span class="hint grow">这一只的全部买卖。点图上的标记看说明。</span>'
      : '<h2 id="tr-h">买卖点</h2><span class="hint grow">点图上的标记，右边会写清楚为什么在这天买卖。</span>') + seg(years.map((y) => [y, y]), cur, 'year', '看哪一年') + '</div>' +
      '<div class="trades-b"><div class="price-area"><div class="px-tools">' + seg([['k', 'K 线'], ['line', '收盘价线']], S.chart, 'chart', '画法') + seg(SPANS, span, 'span', '一次看多长') +
      pan(-1, a <= 0, '往前看') + '<span class="num small muted">' + D[a] + ' 到 ' + D[b] + '</span>' + pan(1, b >= D.length - 1, '往后看') + '</div>' +
      '<div class="chart-cap"><span>价格（' + unit(r) + '）' + (K ? '　空心：收盘比开盘高，实心：收盘比开盘低' : '') + '</span><span class="legend">' + seen.map((k) => '<span class="mk">' + shape(k, 12) + (W[k] || KIND[k]) + '</span>').join('') + '</span></div>' +
      '<div class="plot">' + ch.svg + btns + '</div></div><div class="why" id="why" aria-live="polite">' + whyHtml(M) + '</div></div>' +
      '<details class="tbl-all how"><summary>' + ic('chev') + '用表格看全部 ' + X.sum.trades + ' 次买卖' + (other ? '和 ' + other + ' 条其他记录' : '') + '</summary><div class="tbl-scroll" style="padding:0;background:none" tabindex="0" aria-label="全部买卖"><table class="grid"><thead><tr><th>日期</th><th>动作</th><th class="n">成交价</th><th class="n">数量</th><th class="n">' + feeWord(X) + '（元）</th><th>原因</th></tr></thead><tbody>' + rows + '</tbody></table></div></details></section>';
  }
  const gap = (w) => (/^\d/.test(w) ? ' ' + w : w);
  function whyHtml(M) {
    const X = one(), r = X.rule, D = X.dates, W = words(r), m = M.find((x) => x.id === S.sel);
    const nav = '<div class="nav-mk"><button class="btn sm" type="button" data-step="-1"' + (stepTo(M, -1) ? '' : ' disabled') + '>上一个</button><button class="btn sm" type="button" data-step="1"' + (stepTo(M, 1) ? '' : ' disabled') + '>下一个</button></div>';
    if (!m) return '<p class="muted">这一段没有买卖。点下面的按钮，跳到离这里最近的一次。</p>' + nav;
    if (X.multi) return whyMulti(X, m, nav);
    const act = W[m.side], first = m.sig === m.i; // 第一天开盘就买的，信号和成交是同一天
    const lead = first || m.sig == null ? D[m.i] + ' ' + m.reason + '。' : D[m.sig] + ' 这天' + gap(m.reason) + '，';
    let body, dl = '';
    if (m.status === 'filled') {
      body = lead + (first ? '' : '次日（' + D[m.i] + '）') + '开盘按 ' + px(r, m.price) + ' ' + unit(r) + act + ' ' + nfq.format(m.qty) + ' ' + qtyWord(r) + '，' + (m.side === 'sell' ? feeWord(X) : '佣金') + ' ' + nf2.format(m.fee) + ' 元。';
      dl = '<dl><dt>当天开盘价</dt><dd>' + px(r, m.open) + '</dd><dt>算上滑点的成交价</dt><dd>' + px(r, m.price) + '</dd><dt>成交金额</dt><dd>' + nf.format(m.amount) + ' 元</dd>' + (m.pnl == null ? '' : '<dt>这一笔的盈亏</dt><dd>' + money(m.pnl) + ' 元（已扣成本）</dd>') + '</dl>';
    } else {
      const day = first ? '这天' : '次日（' + D[m.i] + '）';
      body = lead + ({ limitup: '本来次日开盘' + act + '。可是 ' + D[m.i] + ' 一开盘就涨停（' + px(r, m.price) + ' ' + unit(r) + '），排队的人太多，按规则算作没买进。',
        limitdown: '本来次日开盘' + act + '。可是 ' + D[m.i] + ' 一开盘就跌停（' + px(r, m.price) + ' ' + unit(r) + '），很难卖出去，按规则算作没卖出。',
        suspend: '本来次日开盘' + act + '。可是 ' + D[m.i] + ' 停牌，没法成交。' }[m.kind] || day + '没有成交：' + m.note + '。') + '这次信号作废，等下一次。';
    }
    return '<div class="w-date">' + D[m.i] + '</div><div class="w-title">' + shape(m.kind, 14) + kindName(r, m) + '</div><p>' + esc(body) + '</p>' + dl + nav;
  }
  // 没选中标记时，从眼前这一段往前、往后找最近的一个
  function stepTo(M, d) {
    const k = M.findIndex((m) => m.id === S.sel);
    if (k >= 0) return M[k + d];
    return d > 0 ? M.find((m) => m.i > S.win.b) : M.filter((m) => m.i < S.win.a).pop();
  }
  function bindResults() {
    const c = $('#content');
    $('#page-head').onclick = (e) => {
      if (e.target.closest('[data-edit],[data-code]')) editResult(S.result);
      if (e.target.closest('#share-btn')) openShareCard(S.result);
    };
    const press = () => { $$('.mk-btn').forEach((x) => x.setAttribute('aria-pressed', x.dataset.mk === S.sel)); $('#why').innerHTML = whyHtml(markers()); };
    const goYear = (y) => { S.sel = null; setWin(one().dates.findIndex((d) => d.slice(0, 4) === y), S.win.span); redrawTrades(); $('[data-year="' + y + '"]').focus(); };
    c.onkeydown = (e) => {
      const y = e.target.dataset.year, d = { ArrowRight: 1, ArrowLeft: -1 }[e.key]; if (!y || !d) return;
      const ys = $$('[data-year]').map((b) => b.dataset.year), to = ys[ys.indexOf(y) + d];
      if (to) { e.preventDefault(); goYear(to); }
    };
    c.onclick = (e) => {
      if (e.target.closest('[data-jump]')) { e.preventDefault(); $('.trades').scrollIntoView({ block: 'start' }); $('[data-year][aria-pressed="true"]').focus({ preventScroll: true }); return; }
      const b = e.target.closest('button'); if (!b) return;
      const w = S.win, k = b.dataset;
      if (k.edit) { editResult(S.result); return; }
      if (k.year) return goYear(k.year);
      if (k.chart) { S.chart = k.chart; redrawTrades(); $('[data-chart="' + S.chart + '"]').focus(); return; }
      if (k.span) { const m = markers().find((x) => x.id === S.sel); showBar(m ? m.i : Math.floor((w.a + w.b) / 2), +k.span); redrawTrades(); $('[data-span="' + k.span + '"]').focus(); return; }
      if (k.pan) { setWin(w.a + k.pan * Math.ceil(w.span / 2), w.span); redrawTrades(); const nb = $('[data-pan="' + k.pan + '"]'); (nb.disabled ? $('[data-pan]:not([disabled])') || nb : nb).focus(); return; }
      if (k.mk) { S.sel = k.mk; press(); return; }
      if (k.step) {
        const m = stepTo(markers(), +k.step); if (!m) return;
        S.sel = m.id;
        if (m.i < w.a || m.i > w.b) { showBar(m.i, w.span); redrawTrades(); } else press();
        const nb = $('[data-step="' + k.step + '"]'); (nb.disabled ? $('[data-step]:not([disabled])') || nb : nb).focus();
      }
    };
    const sv = $('#save');
    if (sv) sv.onclick = async () => {
      const X = S.result; sv.disabled = true;
      try {
        const rec = await call('/api/records/save', { id: X.id });
        X.saved_at = rec.saved_at; S.records = null; S.app.records++; S.full[X.id] = X;
        const y = $('#content').scrollTop; redraw('results'); $('#content').scrollTop = y;
        toast('已存为「' + recTitle(X.rule) + '」。', { label: '去看看', run: () => (location.hash = '#/records') });
      } catch (e) { sv.disabled = false; oops(e); }
    };
  }
  function redrawTrades() {
    const tmp = document.createElement('div'), open = $('.tbl-all').open;
    tmp.innerHTML = tradesPanel(); $('.trades').replaceWith(tmp.firstChild); $('.tbl-all').open = open; bindPx();
  }
  function bindPx() {
    const X = one(), r = X.rule, a = S.win.a;
    attachHover('px', S.px, (k) => { const b = X.bars[a + k], p = (v) => (X.multi ? pxc(r.code, v) : px(r, v)); return '<b>' + X.dates[a + k] + '</b><br>' + (!b ? '还没上市，或者已经退市' : b[4] ? '停牌' : '开 ' + p(b[0]) + '　收 ' + p(b[3]) + '<br>高 ' + p(b[1]) + '　低 ' + p(b[2])); });
  }

  // ---------- 3b 看结果：写 Python、多只股票 ----------
  const RJ = { limitup: '涨停，没买到', limitdown: '跌停，没卖出', suspend: '停牌，当天作废', poor: '钱不够，没买', other: '没成交' };
  const isMulti = (X) => X.rule.template === 'python';
  const yuan = (v) => nf.format(Math.round(v)) + ' 元';
  const nameOf = (X, c) => X.names[c] || c;
  const pxc = (c, v) => (v == null ? '—' : (/^(DEMOETF|DEMOCB|1[0-9]{5}|5[0-9]{5})/.test(c) ? nf3 : nf2).format(v)); // ETF、可转债写到厘
  const gain = (v) => (v == null ? '—' : '<span class="' + (v >= 0 ? 'g-up' : 'g-dn') + '">' + money(v) + '</span>');
  const total = (a, k) => a.reduce((x, t) => x + (t[k] || 0), 0);
  const stockBtn = (X, c, i) => '<button type="button" class="btn link" data-stock="' + esc(c) + '" data-at="' + i + '">' + esc(nameOf(X, c)) + '</button>' + (nameOf(X, c) === c ? '' : ' <span class="num xs faint">' + esc(c) + '</span>');
  function prepMulti(X) {
    if (!X.days) {
      const at = {}; X.days = []; X.px = {};
      X.trades.forEach((t) => {
        if (t.status === 'adjust') return;
        const g = at[t.i] || (at[t.i] = { i: t.i, sell: [], buy: [], miss: [], gone: [] });
        if (g.sell.length + g.buy.length + g.miss.length + g.gone.length === 0) X.days.push(g);
        (t.status === 'rejected' ? g.miss : t.status === 'delisted' ? g.gone : g[t.side]).push(t);
      });
    }
    const k = Math.max(0, X.days.findIndex((g) => g.miss.length));
    S.mv = { tab: 'swap', k, day: X.days.length ? X.days[k].i : X.dates.length - 1, focus: null };
  }
  // 某天收盘后（before 为真时：开盘前）手里有什么。pos 只记有变化的那些天
  function posAt(X, i, before) { let r = [0, [], X.rule.cash]; for (const p of X.pos) { if (before ? p[0] >= i : p[0] > i) break; r = p; } return r; }
  // K 线按需取，取过的留着
  function needBars(X, codes) {
    return Promise.all(codes.map((c) => X.px[c] || (X.px[c] = call('/api/py/bars?id=' + X.id + '&code=' + encodeURIComponent(c)).then((d) => (X.px[c] = d.bars), (e) => { delete X.px[c]; throw e; }))));
  }
  function missText(t) {
    const n = pxc(t.code, t.open == null ? t.price : t.open);
    return { limitup: '开盘就在涨停价 ' + n + ' 元，买不进。', limitdown: '开盘就在跌停价 ' + n + ' 元，卖不出，继续拿着。',
      suspend: t.side === 'buy' ? '这天买不了，这一单不留到第二天。' : '这天卖不了，继续拿着。这一单不留到第二天。',
      poor: (t.note || '钱不够买一手') + '。' }[t.why_not] || (t.note || '没有成交') + '。';
  }
  const zeroText = (z) => (z ? '<b class="zero">碰到 ' + z.times + ' 次退市。这些股票按 0 算，期末是 ' + yuan(z.final) + '，总收益 ' + pct(z.ret, true) + '。</b>' : '');
  function healthHtml(X) {
    const H = X.health, hc = X.hc || {}, top = '<div class="panel-h"><h2 id="hc-h">体检</h2><span class="grow"></span>', fixed = '<p class="h-fixed">' + FIXED + '</p>';
    if (!H) return top + '</div>' + fixed + '<div class="panel-b" role="status">' + (hc.on ? '<p>体检还在算 <b class="num">' + (hc.done || 0) + (hc.total ? '/' + hc.total : '') + '</b></p>' + (hc.total ? '<progress max="' + hc.total + '" value="' + hc.done + '" aria-label="体检进度"></progress>' : '') + '<p class="small muted" style="margin:var(--s-2) 0">每一项都要把这段代码重新跑几遍。可以先看结果，算好了会自动出现在这里。</p><button class="btn sm" type="button" data-hstop="1">' + ic('stop') + '不算了</button>' : '<p class="small muted">这次的体检没有算完，所以没有结论。</p>') + '</div>';
    return top + '<span class="h-score">能检查的 <span class="num">' + H.n + '</span> 项里通过 <span class="num">' + H.passed + '</span> 项</span>' + (H.made ? '' : '<p class="h-lost">这个脚本在这段时间没赚钱</p>') + '</div>' + fixed +
      '<ul class="h-list">' + H.items.map((c) => '<li class="h-item"><h3>' + esc(c.title) + '</h3>' + stateChip(c.status) + '<p>' + esc(c.text) + '</p></li>').join('') + '</ul>';
  }
  function drawHealth(X) {
    const box = $('#health'); if (route() !== 'results' || S.result !== X || !box) return;
    const had = box.contains(document.activeElement);
    box.innerHTML = healthHtml(X); const b = $('[data-hstop]', box); if (had) (b || $('#main')).focus({ preventScroll: true });
    if (!X.hc.on && $('#save')) { $('#save').disabled = false; $('#save').title = '快捷键 ' + MOD + ' + S'; }
  }
  function renderMulti() {
    const X = S.result, r = X.rule, s = X.sum, B = X.bench, d = X.dates, end = d.length - 1, wait = X.hc && X.hc.on, st = tradeStats(X);
    head('看结果', esc(r.name) + ' · 写 Python · ' + r.start + ' 到 ' + r.end + ' · 本金 ' + nf.format(r.cash) + ' 元',
      '<button class="btn" type="button" data-code="0">' + ic('back') + '改代码</button>' +
      '<button class="btn" type="button" id="share-btn">' + ic('share') + '导出分享图</button>' +
      (X.saved_at ? '<a class="btn" href="#/records">' + ic('check') + '已存，去我的记录</a>' : '<button class="btn primary" type="button" id="save"' + (wait ? ' disabled title="体检算完就能存"' : ' title="快捷键 ' + MOD + ' + S"') + '>' + ic('save') + '存到我的记录</button>'), r.sample);
    const ok = X.trades.filter((t) => t.status === 'filled'), buys = ok.filter((t) => t.side === 'buy').length, held = posAt(X, end)[1].length;
    const figs = fig('总收益', pct(s.ret, true), nw(nf.format(r.cash) + ' 元') + ' → ' + nw(yuan(s.final)) + (held ? '（期末持 ' + held + ' 只）' : '') + '。' + zeroText(s.zero), signCls(s.ret)) +
      (B ? fig(esc(B.name), pct(B.ret, true), '脚本里写的比较对象，同期涨跌。', signCls(B.ret)) : fig('比较对象', '—', /^\s*set_benchmark\(/m.test(X.src) ? '脚本里写了和谁比，可是数据里找不到它。' : '脚本里没写和谁比。写上 <code>set_benchmark</code> 就会比。')) +
      fig('年化收益', pct(s.annual, true), '收益回撤比 ' + nw(st.calmar) + '（年化 ÷ 最大回撤）。', signCls(s.annual)) +
      fig('最大回撤', pct(s.dd), s.dd ? nw(ym(d[s.dd_from]) + ' ~ ' + ym(d[s.dd_to])) + '，高点 ' + nw(yuan(X.equity[s.dd_from])) + ' → ' + nw(yuan(X.equity[s.dd_to])) + '。' : '全程无显著回撤。') +
      fig('出手频次 / 空仓率', st.freq.toFixed(1) + '<small>次/年</small>', '空仓率 ' + nw((st.emptyRate * 100).toFixed(0) + '%') + ' · 买 ' + buys + ' 卖 ' + (ok.length - buys) + ' 次' + (s.missed ? '（' + s.missed + ' 次未成交）' : '') + '。') +
      fig('双边摩擦损耗', nf.format(st.friction) + '<small>元</small>', '占本金 ' + nw((st.frictionPct * 100).toFixed(2) + '%') + '：税费 ' + nw(yuan(s.fees)) + ' + 滑点 ' + nw(yuan(s.slip)) + '。');
    const eq = lineChart({ id: 'eq', w: 720, h: 256, dates: d, label: '资金变化：这个脚本' + (B ? '和' + B.name : ''), base: r.cash, yfmt: wan,
      series: (B ? [{ vals: B.vals, color: 'var(--series-ref)', dash: '5 4', w: 1.75, label: esc(B.name), sub: pct(B.ret, true) }] : []).concat([{ vals: X.equity, color: 'var(--series-1)', w: 2.2, label: '这个脚本', sub: pct(s.ret, true) }]),
      band: s.dd > 0.02 ? { from: s.dd_from, to: s.dd_to, label: '最多回落 ' + pct(s.dd) } : null });
    const ddc = ddChart('dd-ch', d, X.equity);
    // 脚本里 record 记下的数字，每个名字一张小图
    const pos = new Map(d.map((x, i) => [x, i])), recs = Object.keys(X.records || {}).map((k, n) => {
      const vals = d.map(() => null); let last = null, j = 0; const src = X.records[k];
      src.forEach((x) => { const i = pos.get(x[0]); if (i != null) vals[i] = x[1]; });
      for (; j < vals.length; j++) { if (vals[j] == null) vals[j] = last; else last = vals[j]; }
      return { k, vals, ch: lineChart({ id: 'rec' + n, w: 1100, h: 150, dates: d, label: '脚本记下的 ' + k, ticks: 3, padR: 40, yfmt: (v) => (Math.abs(v) >= 10000 ? wan(v) : nfv.format(v)), series: [{ vals, color: 'var(--series-2)', w: 1.75 }] }) };
    }).filter((x) => x.vals.some((v) => v != null));
    const recHtml = recs.length ? '<section class="panel recs-p" aria-labelledby="rec-h"><div class="panel-h"><h2 id="rec-h">脚本记下的数字</h2><span class="hint">用 record 记的，没记的日子沿用前一次。</span></div>' + recs.map((x) => '<div class="chart-wrap"><div class="chart-cap"><span>' + esc(x.k) + '</span></div><div>' + x.ch.svg + '</div></div>').join('') + '</section>' : '';
    $('#content').innerHTML = '<div class="res-top"><section class="panel" aria-labelledby="fig-h"><h2 class="sr-only" id="fig-h">主要数字</h2><div class="figs">' + figs + '</div>' +
      '<div class="chart-wrap"><div class="chart-cap"><span>资金净值变化（元）<a class="btn link xs" href="#tr-h" data-jump="mv" style="margin-left:10px">往下看每次换仓 ↓</a></span></div>' + eq.svg + '</div>' +
      '<div class="dd-wrap"><div class="chart-cap"><span>动态回撤（相对历史高点）</span><span class="xs faint">悬停或用方向键查看当日回撤</span></div>' + ddc.svg + '</div>' +
      X.notes.map((t) => '<p class="limit-note">' + ic('info') + '<span>' + esc(t) + '。</span></p>').join('') + '</section><section class="panel health" id="health" aria-labelledby="hc-h">' + healthHtml(X) + '</section></div>' + recHtml + '<div id="mv"></div>';
    attachHover('eq', eq, (i) => '<b>' + d[i] + '</b><br>这个脚本 ' + yuan(X.equity[i]) + (B && B.vals[i] != null ? '<br>' + esc(B.name) + ' 折算 ' + yuan(B.vals[i]) : ''));
    attachHover('dd-ch', ddc, (i) => '<b>' + d[i] + '</b><br>相对高点回撤 ' + pct(ddc.dd[i]));
    recs.forEach((x, n) => attachHover('rec' + n, x.ch, (i) => '<b>' + d[i] + '</b><br>' + esc(x.k) + ' ' + (x.vals[i] == null ? '—' : nfv.format(x.vals[i]))));
    bindResults(); const old = $('#content').onclick; $('#content').onclick = (e) => { if (!clickMulti(e)) old(e); };
    $('#content').onchange = (e) => { if (e.target.id === 'mv-day' && e.target.value) { S.mv.day = nearDay(X, e.target.value); drawMulti('#mv-day'); } };
    drawMulti();
  }
  const nearDay = (X, v) => { let i = X.dates.length - 1; while (i > 0 && X.dates[i] > v) i--; return i; };
  function drawMulti(focus) {
    const X = S.result, V = S.mv, box = $('#mv');
    if (S.one) { box.innerHTML = tradesPanel(); bindPx(); } else {
      const tabs = [['swap', '每次换仓'], ['hold', '某天手里有什么']].map((t) => '<button type="button" data-mv="' + t[0] + '" aria-pressed="' + (V.tab === t[0]) + '">' + t[1] + '</button>').join('');
      const none = !X.days.length;
      box.innerHTML = '<section class="panel trades" aria-labelledby="tr-h"><div class="panel-h"><h2 id="tr-h" tabindex="-1">买卖和持仓</h2>' + (none ? '' : '<div class="seg" role="group" aria-label="看什么">' + tabs + '</div><span class="hint grow">点股票名，看它的 K 线和买卖点。</span>') + '</div>' + (none ? '<p class="panel-b muted">这段时间一次买卖都没有。</p>' : V.tab === 'swap' ? swapHtml(X, V) : holdHtml(X, V)) + '</section>';
      const on = $('.sw-list [aria-current]'); if (on) { const l = $('.sw-list'); l.scrollTop = on.offsetTop - l.clientHeight / 2; }
    }
    if (focus && $(focus)) $(focus).focus({ preventScroll: true });
  }
  function swapHtml(X, V) {
    const x = X.days[V.k], d = X.dates, end = posAt(X, x.i), before = new Set(posAt(X, x.i, true)[1].map((p) => p[0])), after = new Set(end[1].map((p) => p[0]));
    const list = X.days.map((g, k) => '<li><button type="button" data-swap="' + k + '"' + (g.buy.length + g.sell.length + g.miss.length ? '' : ' class="only-gone"') + (k === V.k ? ' aria-current="true"' : '') + '><b class="num">' + d[g.i] + '</b><span class="small muted">' + (g.buy.length + g.sell.length + g.miss.length ? '买 ' + g.buy.length + ' 只，卖 ' + g.sell.length + ' 只' : g.gone.length + ' 只退市') + '</span>' + (g.miss.length ? '<span class="tag sample">' + g.miss.length + ' 只没成交</span>' : '') + '</button></li>').join('');
    const act = (t) => (t.side === 'buy' ? (before.has(t.code) ? '加仓' : '买进') : after.has(t.code) ? '减仓' : '全部卖出');
    const row = (t) => '<tr><td>' + stockBtn(X, t.code, t.i) + '</td><td class="nw">' + act(t) + '</td><td class="n num">' + pxc(t.code, t.price) + '</td><td class="n num">' + nfq.format(t.qty) + '</td><td class="n num">' + nf.format(t.amount) + '</td><td class="n num">' + nf2.format(t.fee) + '</td><td class="n num">' + gain(t.pnl) + '</td></tr>';
    const group = (name, a, f) => (a.length ? '<tr class="g-h"><th colspan="7" scope="rowgroup">' + name + ' <span class="num">' + a.length + '</span> 只</th></tr>' + a.map(f).join('') : '');
    const say = [x.sell.length ? '卖出 ' + x.sell.length + ' 只，收回 ' + yuan(total(x.sell, 'amount') - total(x.sell, 'fee')) : '', x.buy.length ? '买进 ' + x.buy.length + ' 只，用了 ' + yuan(total(x.buy, 'amount') + total(x.buy, 'fee')) : '', x.gone.length ? x.gone.length + ' 只退市' : '', x.miss.length ? x.miss.length + ' 只没成交' : ''].filter(Boolean).join('；');
    return '<div class="sw"><ol class="sw-list" aria-label="有买卖的日子">' + list + '</ol><div class="sw-b"><div class="sw-h"><h3 class="num" id="sw-day" tabindex="-1">' + d[x.i] + '</h3><span class="grow"></span>' +
      '<button class="btn sm" type="button" data-sw="-1"' + (V.k ? '' : ' disabled') + '>上一次</button><button class="btn sm" type="button" data-sw="1"' + (V.k < X.days.length - 1 ? '' : ' disabled') + '>下一次</button></div>' +
      '<p class="small">' + say + '。收盘时手里 ' + end[1].length + ' 只，现金 ' + yuan(end[2]) + '。<button type="button" class="btn link" data-hold="' + x.i + '">看这天的持仓</button></p>' +
      '<table class="grid sw-t"><thead><tr><th>股票</th><th>动作</th><th class="n">成交价</th><th class="n">股数</th><th class="n">金额（元）</th><th class="n">费用（元）</th><th class="n">这笔赚亏（元）</th></tr></thead><tbody>' +
      group('没成交', x.miss, (t) => '<tr><td>' + stockBtn(X, t.code, t.i) + '</td><td colspan="6"><span class="miss">' + shape(RJ[t.why_not] ? t.why_not : 'other', 14) + '<b>' + (RJ[t.why_not] || RJ.other) + '</b></span> ' + esc(missText(t)) + '</td></tr>') +
      group('退市', x.gone, (t) => '<tr><td>' + stockBtn(X, t.code, t.i) + '</td><td colspan="5">' + goneText(t) + '</td><td class="n num">' + gain(t.pnl) + '</td></tr>') + group('卖出', x.sell, row) + group('买进', x.buy, row) + '</tbody></table></div></div>';
  }
  const goneText = (t) => '按最后一个收盘价 ' + pxc(t.code, t.price) + ' 元折成现金 ' + yuan(t.amount) + '。实际能不能按这个价卖掉说不准。';
  function holdHtml(X, V) {
    const i = V.day, d = X.dates, P = posAt(X, i), all = X.equity[i], codes = P[1].map((p) => p[0]), ready = codes.every((c) => Array.isArray(X.px[c]));
    if (!ready && !V.err) {
      const again = () => { if (S.result === X && !S.one && V === S.mv && V.tab === 'hold' && V.day === i && $('#mv')) { const a = document.activeElement; drawMulti(a && a.id && $('#mv').contains(a) ? '#' + a.id : null); } };
      needBars(X, codes).then(again, (e) => { V.err = e.message; again(); V.err = null; });
    }
    const share = (v) => (all ? (v / all * 100).toFixed(1) + '%' : '—'), next = X.days.find((g) => g.i > i), prev = X.days.filter((g) => g.i < i).pop();
    const rows = !ready ? [] : P[1].map((p) => { const b = X.px[p[0]][i]; return { p, stop: b && b[4], out: p[4], c: b ? b[3] : null, v: b ? p[1] * b[3] : null }; }).sort((a, b) => b.v - a.v);
    return '<div class="hold"><div class="px-tools"><label class="small" for="mv-day">哪一天</label><input type="date" class="num" id="mv-day" name="mv-day" autocomplete="off" value="' + d[i] + '" min="' + d[0] + '" max="' + d[d.length - 1] + '">' +
      '<button class="btn sm" type="button" data-day="' + (i - 1) + '" id="d-prev"' + (i ? '' : ' disabled') + '>前一天</button><button class="btn sm" type="button" data-day="' + (i + 1) + '" id="d-next"' + (i < d.length - 1 ? '' : ' disabled') + '>后一天</button><span class="grow"></span>' +
      '<button class="btn sm" type="button" id="s-prev"' + (prev ? ' data-day="' + prev.i + '"' : ' disabled') + '>上一次换仓</button><button class="btn sm" type="button" id="s-next"' + (next ? ' data-day="' + next.i + '"' : ' disabled') + '>下一次换仓</button></div>' +
      '<p class="small">' + d[i] + ' 收盘时一共 <b class="num">' + yuan(all) + '</b>：' + (codes.length ? codes.length + ' 只股票 ' + yuan(all - P[2]) + '，' : '没有股票，') + '现金 ' + yuan(P[2]) + '。</p>' +
      '<table class="grid"><thead><tr><th>股票</th><th>哪天买的</th><th class="n">股数</th><th class="n">平均买价</th><th class="n">收盘价</th><th class="n">值多少（元）</th><th class="n">占全部的钱</th><th class="n">现在赚亏（元）</th></tr></thead><tbody>' +
      (ready ? rows.map((r) => '<tr><td>' + stockBtn(X, r.p[0], i) + (r.stop ? ' <span class="tag outline">停牌，按停牌前收盘价算</span>' : '') + (r.out ? ' <span class="tag sample">正在退市</span>' : '') + '</td><td class="num nw">' + (d[r.p[3]] || '—') + '</td><td class="n num">' + nfq.format(r.p[1]) + '</td><td class="n num">' + pxc(r.p[0], r.p[2]) + '</td><td class="n num">' + pxc(r.p[0], r.c) + '</td><td class="n num">' + (r.v == null ? '—' : nf.format(r.v)) + '</td><td class="n num">' + (r.v == null ? '—' : share(r.v)) + '</td><td class="n num">' + (r.v == null ? '—' : gain(r.v - r.p[1] * r.p[2])) + '</td></tr>').join('')
        : '<tr><td colspan="8" class="muted" role="status">' + (V.err ? esc(V.err) + '。<button type="button" class="btn link" data-day="' + i + '" id="d-again">再试一次</button>' : '正在读这 ' + codes.length + ' 只的收盘价…') + '</td></tr>') +
      '<tr><td>现金</td><td></td><td></td><td></td><td></td><td class="n num">' + nf.format(P[2]) + '</td><td class="n num">' + share(P[2]) + '</td><td></td></tr></tbody></table>' +
      '<p class="xs faint">「现在赚亏」没扣买进时的佣金。遇到除权，股数和平均买价会一起折算，所以股数可能不是整百。</p></div>';
  }
  async function openStock(X, c, at) {
    try { await needBars(X, [c]); } catch (e) { oops(e); return; }
    if (S.result !== X || route() !== 'results') return;
    const T = X.trades.filter((t) => t.code === c);
    S.one = { id: X.id, multi: true, rule: { template: 'python', name: nameOf(X, c), code: c, kind: /ETF$/.test(c) ? 'etf' : 'stock', params: {} }, dates: X.dates, bars: X.px[c], lines: [], trades: T, stamp: true, sum: { trades: T.filter((t) => t.status === 'filled').length } };
    const M = markers(), m = M.find((x) => x.i === at) || M.filter((x) => x.i <= at).pop();
    S.sel = m ? m.id : null; showBar(m ? m.i : at, 62); drawMulti('#mv-back');
  }
  function whyMulti(X, m, nav) {
    const c = X.rule.code, top = '<div class="w-date num">' + X.dates[m.i] + '</div><div class="w-title">' + shape(m.kind, 14);
    if (m.status === 'delisted') return top + '退市</div><p>这只股票退市了，' + goneText(m) + '</p>' + nav;
    const act = m.side === 'buy' ? '买入' : '卖出', done = m.status === 'filled';
    return top + (done ? act : RJ[m.kind]) + '</div><p>' + (done ? '开盘按 ' + pxc(c, m.price) + ' 元' + act + ' ' + nfq.format(m.qty) + ' 股，' + (m.side === 'buy' ? '佣金 ' : '佣金和印花税 ') + nf2.format(m.fee) + ' 元。' : esc(missText(m))) + '</p>' +
      (m.line ? '<p>是<button type="button" class="btn link" data-code="' + m.line + '">脚本第 ' + m.line + ' 行</button>下的单。</p>' : '') +
      (done ? '<dl><dt>当天开盘价</dt><dd>' + pxc(c, m.open) + '</dd><dt>算上滑点的成交价</dt><dd>' + pxc(c, m.price) + '</dd><dt>成交金额</dt><dd>' + yuan(m.amount) + '</dd>' + (m.pnl != null ? '<dt>这笔赚亏</dt><dd>' + gain(m.pnl) + ' 元</dd>' : '') + '</dl>' : '') +
      '<button type="button" class="btn sm" data-swapday="' + m.i + '">看这天的整次换仓</button>' + nav;
  }
  function clickMulti(e) {
    if (e.target.closest('[data-jump="mv"]')) { e.preventDefault(); $('#mv').scrollIntoView({ block: 'start' }); $('#tr-h').focus({ preventScroll: true }); return true; }
    const b = e.target.closest('button'), V = S.mv, X = S.result; if (!b) return false;
    const D = b.dataset;
    if (D.code) { editCode(X, +D.code); return true; }
    if (D.hstop) { b.disabled = true; stopPy(); return true; }
    if (D.stock) { V.focus = '[data-stock="' + D.stock + '"]'; openStock(X, D.stock, +D.at); return true; }
    if (b.id === 'mv-back') { S.one = null; drawMulti(V.focus); return true; }
    if (D.mv) { V.tab = D.mv; drawMulti('[data-mv="' + D.mv + '"]'); return true; }
    const go = (k, f) => { S.one = null; V.tab = 'swap'; V.k = k; V.day = X.days[k].i; drawMulti(f); return true; };
    if (D.swap) return go(+D.swap, '[data-swap="' + D.swap + '"]');
    if (D.sw) { go(V.k + +D.sw, '[data-sw="' + D.sw + '"]'); if ($('[data-sw="' + D.sw + '"]').disabled) $('#sw-day').focus(); return true; }
    if (D.swapday) return go(X.days.findIndex((g) => g.i === +D.swapday), '#sw-day');
    if (D.hold) { V.tab = 'hold'; V.day = +D.hold; drawMulti('#mv-day'); return true; }
    if (D.day) { V.day = +D.day; const id = '#' + b.id; drawMulti(id); if (!$(id) || $(id).disabled) $('#mv-day').focus(); return true; }
    return false;
  }

  // ---------- 4 我的记录 ----------
  const COLORS = ['var(--series-1)', 'var(--series-2)'];
  async function loadRecords() {
    try {
      const d = await call('/api/records'); S.records = d.records; S.bad = d.bad; S.app.records = d.records.length;
      S.recErr = null;
    } catch (e) { S.recErr = e.message; }
    redraw('records');
  }
  function renderRecords() {
    const R = S.records;
    head('我的记录', '存下来的回测都在这里。勾选两条，右边会并排比较。', '<a class="btn" href="#/rules">' + ic('rule') + '再搭一条规则</a>', R && R.length && R.every((x) => x.rule.sample));
    if (!R) {
      $('#content').innerHTML = '<div class="panel cmp-empty">' + (S.recErr ? '<p role="alert">' + esc(S.recErr) + '。</p><button class="btn" style="margin-top:12px" type="button" id="rec-again">再试一次</button>' : '<p role="status">正在读取…</p>') + '</div>';
      if (S.recErr) $('#rec-again').onclick = () => { S.recErr = null; render(); }; else loadRecords();
      return;
    }
    S.picked = S.picked.filter((id) => R.some((x) => x.id === id));
    const list = R.map((x) => {
      const k = S.picked.indexOf(x.id), off = S.picked.length >= 2 && k < 0;
      return '<li class="rec' + (k >= 0 ? ' picked' : '') + '"><input type="checkbox" name="pick" id="cb-' + x.id + '" data-pick="' + x.id + '"' + (k >= 0 ? ' checked' : '') + (off ? ' disabled aria-describedby="pick-hint"' : '') + '>' +
        '<label class="r-name" for="cb-' + x.id + '">' + (k >= 0 ? '<span class="swatch' + (k ? ' dash' : '') + '" style="color:' + COLORS[k] + '" aria-hidden="true"></span>' : '') + esc(recTitle(x.rule)) + '</label>' +
        '<span class="r-sub">' + esc(ruleDetail(x.rule)) + '</span>' +
        '<span class="r-num">' + nw('总收益 ' + pct(x.sum.ret, true)) + ' · ' + nw(x.health ? '能检查的 ' + x.health.n + ' 项里通过 ' + x.health.passed + ' 项' : '体检没有算完') + '</span>' +
        '<span class="r-num">' + x.rule.start + ' 到 ' + x.rule.end + '</span><span class="r-num">' + nw('本金 ' + nf.format(x.rule.cash) + ' 元') + ' · ' + nw('存于 ' + x.saved_at.slice(0, 16).replace('T', ' ')) + '</span>' +
        '<span class="r-acts"><button class="btn sm" type="button" data-open="' + x.id + '">打开结果</button><button class="btn sm ghost" type="button" data-edit="' + x.id + '">' + (isMulti(x) ? '照这条改代码' : '照这条改规则') + '</button></span>' +
        '<button class="btn sm ghost r-del" type="button" data-del="' + x.id + '" aria-label="删除这条记录：' + esc(recTitle(x.rule)) + '">' + ic('trash') + '</button></li>';
    }).join('');
    const two = S.picked.map((id) => S.full[id]);
    $('#content').innerHTML = '<div class="rec-grid"><section class="panel" aria-labelledby="rl-h"><div class="panel-h"><h2 id="rl-h" class="grow" tabindex="-1">存下来的回测</h2><span class="hint" id="pick-hint">' + (S.picked.length >= 2 ? '已选 2 条。想换一条，先取消一条' : '已选 ' + S.picked.length + ' / 2') + '</span></div>' +
      (S.bad ? '<div class="panel-b"><p class="err">' + ic('alert') + '<span>有 ' + S.bad + ' 条记录的文件坏了，读不出来。</span></p></div>' : '') +
      (R.length ? '<ul class="recs">' + list + '</ul>' : '<div class="panel-b"><p class="muted small">还没有存过。在「看结果」页点「存到我的记录」。</p></div>') + '</section><div id="cmp">' +
      (S.picked.length < 2 ? '<div class="panel cmp-empty"><p style="font-size:16px;color:var(--text)">' + (S.picked.length ? '再勾一条，就能并排比较。' : '在左边勾选两条记录。') + '</p><p style="margin-top:6px">比较会列出主要数字、两条资金曲线和两份体检。</p></div>'
        : two.every(Boolean) ? compareHtml(two) : '<div class="panel cmp-empty"><p role="status">正在读取…</p></div>') + '</div></div>';
    if (two.length === 2 && two.every(Boolean)) {
      const c = S.cmp;
      attachHover('cmp-ch', c.ch, (i) => '<b>' + c.dates[i] + '</b><br>' + c.vals.map((v, k) => 'AB'[k] + ' ' + (v[i] == null ? '—' : nf.format(v[i]) + ' 元')).join('<br>'));
    }
    bindRecords();
  }
  function compareHtml(two) {
    const row = (l, f) => '<tr><th scope="row">' + l + '</th>' + two.map((X) => '<td class="n">' + f(X) + '</td>').join('') + '</tr>';
    const hd = (X, k) => '<th scope="col" class="n"><span class="swatch' + (k ? ' dash' : '') + '" style="color:' + COLORS[k] + ';margin-right:6px" aria-hidden="true"></span>' + 'AB'[k] + '<span class="cn">' + esc(recTitle(X.rule)) + '<br>' + esc(ruleDetail(X.rule)) + '</span></th>';
    const figs = '<section class="panel" aria-labelledby="c1"><div class="panel-h"><h2 id="c1" class="grow">主要数字</h2>' + (two.some((X) => X.rule.sample) ? SAMPLE : '') + '</div><table class="grid"><thead><tr><th scope="col" style="width:30%"><span class="sr-only">项目</span></th>' + two.map(hd).join('') + '</tr></thead><tbody>' +
      row('总收益', (X) => pct(X.sum.ret, true)) + (two.every(isMulti) ? '' : row('一直拿着不动', (X) => (X.hold ? pct(X.hold.ret, true) : '—'))) + (two.some(isMulti) ? row('比较对象', (X) => (X.bench ? pct(X.bench.ret, true) + '<span class="faint xs">（' + esc(X.bench.name) + '）</span>' : '—')) : '') + row('平均每年', (X) => pct(X.sum.annual, true)) +
      row('最多从高点回落', (X) => pct(X.sum.dd) + (X.sum.dd ? '<span class="faint xs">（' + ym(X.dates[X.sum.dd_from]) + ' 到 ' + ym(X.dates[X.sum.dd_to]) + '）</span>' : '')) +
      row('买卖次数', (X) => X.sum.trades + ' 次') + row('交易成本', (X) => nf.format(X.sum.fees + X.sum.slip) + ' 元') + row('本金', (X) => nf.format(X.rule.cash) + ' 元') + row('时间段', (X) => X.rule.start + ' 到 ' + X.rule.end) + '</tbody></table></section>';
    const dates = [...new Set(two[0].dates.concat(two[1].dates))].sort();
    const vals = two.map((X) => { const m = new Map(X.dates.map((d, i) => [d, X.equity[i]])); return dates.map((d) => (m.has(d) ? m.get(d) : null)); });
    const same = ['start', 'end'].every((k) => two[0].rule[k] === two[1].rule[k]), cash = two[0].rule.cash === two[1].rule.cash;
    const ch = lineChart({ id: 'cmp-ch', w: 720, h: 210, dates, label: '两条记录的资金变化', base: cash ? two[0].rule.cash : null, padR: 70, yfmt: wan,
      series: two.map((X, k) => ({ vals: vals[k], color: COLORS[k], dash: k ? '6 4' : '', w: 2, label: 'AB'[k], sub: pct(X.sum.ret, true) })) });
    S.cmp = { ch, dates, vals };
    const hint = (same ? '' : '两条的时间段不一样，按日期对齐。') + (cash ? '' : '两条的本金不一样。');
    const chart = '<section class="panel" aria-labelledby="c2"><div class="panel-h"><h2 id="c2" class="grow">资金变化</h2><span class="hint">' + hint + '</span><span class="legend"><span><i class="sw" style="color:' + COLORS[0] + '"></i>A</span><span><i class="sw dash" style="color:' + COLORS[1] + '"></i>B</span></span></div><div class="chart-wrap">' + ch.svg + '</div></section>';
    const titles = new Map(); // 按 key 配对；两边问法不一样时都写上
    two.forEach((X) => (X.health ? X.health.items : []).forEach((c) => { const t = titles.get(c.key); titles.set(c.key, t && t !== c.title ? t + ' / ' + c.title : c.title); }));
    const hcell = (X, k) => { const c = X.health && X.health.items.find((y) => y.key === k); return '<td class="state-cell">' + (c ? stateChip(c.status) + '<p>' + esc(c.text) + '</p>' : '—') + '</td>'; };
    const hrow = ([k, t]) => '<tr><th scope="row" class="small" style="font-weight:550">' + esc(t) + '</th>' + two.map((X) => hcell(X, k)).join('') + '</tr>';
    const hsum = (X, k) => '<th scope="col">' + 'AB'[k] + '：' + (!X.health ? '体检没有算完' : '能检查的 ' + X.health.n + ' 项里通过 ' + X.health.passed + ' 项' + (X.health.made ? '' : '<br><span class="small" style="font-weight:600">这个' + (isMulti(X) ? '脚本' : '规则') + '在这段时间没赚钱</span>')) + '</th>';
    return '<div class="cmp">' + figs + chart + '<section class="panel" aria-labelledby="c3"><div class="panel-h"><h2 id="c3" class="grow">体检</h2></div><p class="h-fixed">' + FIXED + '</p><table class="grid"><thead><tr><th scope="col" style="width:28%"><span class="sr-only">体检项</span></th>' + two.map(hsum).join('') + '</tr></thead><tbody>' + [...titles].map(hrow).join('') + '</tbody></table></section></div>';
  }
  const full = async (id) => S.full[id] || (S.full[id] = await call('/api/record?id=' + id));
  function bindRecords() {
    const c = $('#content');
    c.onchange = async (e) => {
      const id = e.target.dataset.pick; if (!id) return;
      S.picked = e.target.checked ? S.picked.concat(id).slice(0, 2) : S.picked.filter((x) => x !== id);
      renderRecords(); $('#cb-' + id).focus();
      try { await full(id); } catch (err) { S.picked = S.picked.filter((x) => x !== id); oops(err); }
      if (S.picked.length === 2 && S.picked.every((x) => S.full[x]) && !$('.cmp')) redraw('records');
    };
    c.onclick = async (e) => {
      const o = e.target.closest('[data-open]'), b = e.target.closest('[data-del]'), ed = e.target.closest('[data-edit]');
      try {
        if (o) showResult(await full(o.dataset.open), false);
        if (ed) editResult(await full(ed.dataset.edit));
        if (!b) return;
        const id = b.dataset.del, i = S.records.findIndex((x) => x.id === id), r = S.records[i];
        await call('/api/records/delete', { id });
        S.records.splice(i, 1); S.app.records--; delete S.full[id];
        if (S.result && S.result.id === id) S.result = null;
        redraw('records');
        toast('已删除「' + recTitle(r.rule) + '」。', { label: '撤销', run: async () => { try { await call('/api/records/restore', { id }); S.records = null; S.app.records++; redraw('records'); } catch (err) { oops(err); } } },
          () => $('#cb-' + id) || $$('.rec input')[Math.min(i, $$('.rec input').length - 1)] || $('#rl-h'));
      } catch (err) { oops(err); }
    };
  }

  // ---------- 快捷键 ----------
  document.addEventListener('keydown', (e) => {
    if (!(e.metaKey || e.ctrlKey) || e.altKey || $('dialog[open]')) return;
    if (e.key === 'Enter' && route() === 'rules' && !e.isComposing) { e.preventDefault(); const g = $('#go'); if (S.mode === 'py') runPy(); else if (g) runFill(g); return; }
    if (/^[1-4]$/.test(e.key)) { e.preventDefault(); location.hash = '#/' + ROUTES[+e.key - 1]; }
    if (e.key.toLowerCase() === 's' && route() === 'results') { e.preventDefault(); const sv = $('#save'); if (sv) sv.click(); else if (S.result) toast('这次结果已经存过了，在「我的记录」里。'); }
  });

  // ---------- 启动 ----------
  async function start() {
    try { S.app = await call('/api/state'); S.error = null; $('#version').textContent = '版本 ' + S.app.version; } catch (e) { S.error = e.message; }
    try { // 刷新前写的代码
      const k = !S.py && JSON.parse(sessionStorage.getItem('zs-py'));
      if (k && S.app) { S.py = pyDoc(k.doc); S.mode = k.mode; if (k.run) follow2(k.run, S.py); }
    } catch (e) { /* 读不出来就从例子开始 */ }
    render();
    if (S.app && S.app.job) { // 刷新页面时后台还在做
      const job = await follow(S.app.job);
      if (job.kind === 'import') S.report = job.status === 'done' ? job.result : { error: job.error };
      redraw();
    }
  }
  applyThemeBtn();
  if (!location.hash) history.replaceState(null, '', location.pathname + '#/data');
  start();
})();
