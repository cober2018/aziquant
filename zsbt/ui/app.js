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
  const MOD = /Mac/.test(navigator.platform) ? '⌘' : 'Ctrl';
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
    if (!r.ok) throw new Error(data.error || '没有做完，请再试一次');
    return data;
  }

  // 「先看一个现成例子」跑的规则：均线交叉模板的默认数字
  const DEMO = { sample: true, template: 'ma_cross', code: 'DEMOA', params: { short: 5, long: 20, max_days: 30 }, cash: 10000 };

  // ---------- 状态 ----------
  const S = { app: null, error: null, busy: null, report: null, preview: null, keyEdit: false, grants: null, grantErr: null, sync: {},
    result: null, demo: false, win: null, chart: 'k', sel: null, records: null, bad: 0, full: {}, picked: [] };

  function ruleDetail(r) {
    const p = r.params;
    return { ma_cross: p.short + ' 日和 ' + p.long + ' 日' + (p.max_days ? '，最多拿 ' + p.max_days + ' 天' : ''),
      grid: '每跌 ' + p.step + '% 买一份、每涨 ' + p.step + '% 卖一份，最多 ' + p.units + ' 份' }[r.template] || '没有可以改的数字';
  }
  const TPL = { ma_cross: '均线交叉', grid: '网格', buy_hold: '一直拿着' };
  const recTitle = (r) => TPL[r.template] + ' · ' + r.name + (isFut(r) ? (short(r) ? ' 做空' : ' 做多') : '');

  // ---------- 外框 ----------
  const ROUTES = ['data', 'rules', 'results', 'records'];
  const NAMES = { data: '数据', rules: '搭规则', results: '看结果', records: '我的记录' };
  const route = () => { const r = location.hash.replace('#/', ''); return ROUTES.includes(r) ? r : 'data'; };
  const mainTables = () => S.app.tables.filter((t) => !t.aux);
  function renderNav() {
    const r = route(), n = S.app ? mainTables().length : 0;
    const sub = { data: n ? n + ' 张表' : '还没有数据', rules: '正在做', results: S.result ? '总收益 ' + pct(S.result.sum.ret, true) : '还没跑过',
      records: (S.app ? S.app.records : 0) + ' 条' };
    $('#nav').innerHTML = ROUTES.map((k, i) =>
      '<a href="#/' + k + '" title="快捷键 ' + MOD + ' + ' + (i + 1) + '"' + (k === r ? ' aria-current="page"' : '') + '><span class="step" aria-hidden="true">' + (i + 1) + '</span><span class="lbl">' + NAMES[k] + '</span><span class="sub">' + esc(sub[k]) + '</span></a>').join('');
    const last = n ? mainTables().map((t) => (t.last || '').slice(0, 10)).sort().pop() : '';
    $('#status-left').textContent = (n ? n + ' 张表' + (last ? ' · 数据到 ' + last : '') : '还没有导入数据') + ' · ' + MOD + ' + 1–4 换页';
  }
  function head(title, lead, acts, sample) {
    $('#page-head').innerHTML = '<div class="titles"><h1>' + title + ' ' + (sample ? SAMPLE : '') + '</h1><p class="lead">' + lead + '</p></div><div class="acts">' + (acts || '') + '</div>';
  }
  function render() {
    const r = route();
    renderNav();
    document.title = NAMES[r] + ' · 知数回测';
    const c = $('#content'); c.onclick = c.onchange = c.onkeydown = null;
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
    const T = mainTables(), has = S.app.tables.length > 0;
    head('数据', has ? '这里的表只存在这台电脑上，回测时会用到。' : '第一次用，先看一个例子，再放自己的数据。', '', has && T.every((t) => t.sample));
    $('#content').innerHTML = '<div class="data-grid"><div class="col">' + dropBox(has) + (S.report ? reportPanel(S.report) : '') + (has ? tablesPanel(T) : '') + '</div><div class="col">' + keyPanel() + '</div></div>';
    bindData();
    if (S.app.key_tail && !S.grants && !S.grantErr) loadGrants();
  }
  function dropBox(small) {
    if (S.busy) {
      return '<div class="drop' + (small ? '' : ' big') + '" id="drop" role="status"><div class="ico" aria-hidden="true">' + ic('refresh', 'spin') + '</div><div class="txt"><strong>' + esc(S.busy.title) + '…</strong><p>' + esc(S.busy.text) + '</p></div></div>';
    }
    const demo = '<button class="btn' + (small ? ' ghost' : ' primary lg') + '" type="button" data-act="demo">先看一个现成例子</button>';
    const pick = '<button class="btn' + (small ? '' : ' lg') + '" type="button" data-act="pick">' + ic('file') + '选择文件…</button>';
    if (small) {
      return '<div class="drop" id="drop"><div class="ico" aria-hidden="true">' + ic('upload') + '</div>' +
        '<div class="txt"><strong>把数据包拖到这里</strong><p>我们的数据包（.zip）会自动认出是哪类数据。分钟数据包会先让你选年份和代码。自己的 CSV、Excel 还不支持。</p></div><div class="acts">' + pick + demo + '</div></div>';
    }
    return '<div class="drop big" id="drop"><div class="ico" aria-hidden="true">' + ic('upload') + '</div>' +
      '<div class="txt"><strong>先看一个例子，再换成你的数据</strong><p>点一下，软件用自带的示例数据跑完一条规则，直接给你看结果。</p><p>已经有数据了？把我们的数据包（.zip）拖到这里。自己的 CSV、Excel 还不支持。</p></div>' +
      '<div class="acts">' + demo + pick + '</div>' +
      '<p class="flow" aria-label="接下来的步骤"><b>1 看例子</b>' + ic('chev') + '<span>2 换成你的数据</span>' + ic('chev') + '<span>3 搭自己的规则</span></p></div>';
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
        '<p class="keynote">' + ic('lock') + '<span>Key 会保存在系统钥匙串里，不会写进软件的文件。</span></p></div>';
    } else {
      tag = S.grants ? '<span class="tag blue">' + ic('check') + '已连接</span>' : '<span class="tag">已存 Key</span>';
      const on = S.grants ? S.grants.filter((g) => g.state === '可以更新') : [];
      body = '<div class="panel-b"><div class="key-row"><span class="mask" aria-label="已保存的 Key，只显示最后 4 位">zsdk_••••••••' + esc(A.key_tail) + '</span>' +
        '<button class="btn sm" type="button" data-act="key-change">更换</button><button class="btn sm ghost" type="button" data-act="key-remove">移除</button></div>' +
        '<p class="keynote">' + ic('lock') + '<span>Key 保存在系统钥匙串里，不会写进软件的文件，这里也只显示最后 4 位。</span></p></div>' +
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
      redraw(); toast('Key 已保存到系统钥匙串。');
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
    S.busy = null; S.preview = null;
    try { S.app = await call('/api/state'); } catch (e) { S.error = e.message; }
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
        if (!(await sure('移除 Key？', '会从系统钥匙串里删掉这把 Key。已经下载的数据还在，要更新时再粘贴一次。', '移除'))) return;
        try { await call('/api/key/forget', {}); S.app.key_tail = null; S.grants = S.grantErr = null; render(); toast('Key 已从系统钥匙串移除。'); } catch (err) { oops(err); }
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

  // ---------- 2 搭规则：还没做 ----------
  function renderRules() {
    head('搭规则', '选一个模板，把空格里的数字改成想试的。', '');
    $('#content').innerHTML = '<div class="panel cmp-empty"><p style="font-size:16px;color:var(--text)">这一页正在做，还不能用。</p><p style="margin:8px 0 16px">可以先用自带的示例数据跑一条现成的规则，看看结果是什么样子。</p><button class="btn primary" type="button" id="demo">先看一个现成例子</button></div>';
    $('#demo').onclick = (e) => runDemo(e.currentTarget);
  }
  async function runDemo(btn) {
    btn.disabled = true; btn.textContent = '正在回测…';
    try {
      showResult(await call('/api/backtest', DEMO), true);
    } catch (e) { btn.disabled = false; btn.textContent = '先看一个现成例子'; oops(e); }
  }
  function showResult(X, demo) {
    S.result = X; S.demo = demo; S.sel = S.win = null;
    if (route() === 'results') render(); else location.hash = '#/results';
  }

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
  const fig = (l, v, sub) => '<div class="fig"><div class="f-l">' + l + '</div><div class="f-v">' + v + '</div><div class="f-s">' + sub + '</div></div>';
  const nw = (t) => '<span class="nw">' + t + '</span>';

  function renderResults() {
    const X = S.result;
    if (!X) {
      head('看结果', '回测跑完后，结果会出现在这里。', '');
      $('#content').innerHTML = '<div class="panel cmp-empty"><p style="font-size:16px;color:var(--text)">还没跑过回测。</p><p style="margin:8px 0 16px">可以先看一个现成例子，或者从「我的记录」里打开以前存的。</p><button class="btn primary" type="button" id="demo">先看一个现成例子</button></div>';
      $('#demo').onclick = (e) => runDemo(e.currentTarget);
      return;
    }
    const r = X.rule, s = X.sum, H = X.health, D = X.dates;
    head('看结果', esc(TPL[r.template] + '（' + ruleDetail(r) + '）') + ' · ' + esc(r.name) + (isFut(r) ? (short(r) ? '，做空' : '，做多') : '') + ' · ' + r.start + ' 到 ' + r.end + ' · 本金 ' + nf.format(r.cash) + ' 元',
      X.saved_at ? '<a class="btn" href="#/records">' + ic('check') + '已存，去我的记录</a>' : '<button class="btn' + (S.demo ? '' : ' primary') + '" type="button" id="save" title="快捷键 ' + MOD + ' + S">' + ic('save') + '存到我的记录</button>', r.sample);
    const fills = X.trades.filter((t) => t.status === 'filled'), buys = fills.filter((t) => t.side === 'buy').length, sells = fills.length - buys;
    const opens = short(r) ? sells : buys;
    const figs =
      fig('总收益', pct(s.ret, true), nw(nf.format(r.cash) + ' 元') + '最后变成 ' + nw(nf.format(s.final) + ' 元') + (s.open_trips ? '（最后一天还拿着，按收盘价算）' : '') + '。') +
      fig('一直拿着不动', pct(X.hold.ret, true), isFut(r) ? '同样最多 ' + r.lots + ' 手，第一天开盘做多，一直拿到最后。' : '同样的本金，第一天开盘买入，一直拿到最后。') +
      fig('平均每年', pct(s.annual, true), '也叫「年化」：如果每年都按同样的速度涨跌，平均一年是这么多。') +
      fig('最多从高点回落', pct(s.dd), s.dd ? '从最高的 ' + nw(nf.format(X.equity[s.dd_from]) + ' 元') + '跌到 ' + nw(nf.format(X.equity[s.dd_to]) + ' 元') + '，发生在 ' + nw(ym(D[s.dd_from]) + ' 到 ' + ym(D[s.dd_to])) + '。' : '一直没有从高点回落过。') +
      fig('买卖次数', s.trades + '<small>次</small>', (isFut(r) ? '开仓 ' + opens + ' 次，平仓 ' + (fills.length - opens) : '买 ' + buys + ' 次，卖 ' + sells) + ' 次，配成 ' + s.trips + ' 笔完整买卖' + (s.open_trips ? '，其中 ' + s.open_trips + ' 笔还拿着' : '') + '。') +
      fig('交易成本', nf.format(s.fees + s.slip) + '<small>元</small>', feeWord(X) + ' ' + nw(nf.format(s.fees) + ' 元') + '，滑点约 ' + nw(nf.format(s.slip) + ' 元') + '。');
    const eq = lineChart({ id: 'eq', w: 720, h: 300, dates: D, label: '资金变化：这条规则和一直拿着不动', base: r.cash, yfmt: wan,
      series: [{ vals: X.hold.equity, color: 'var(--series-ref)', dash: '5 4', w: 1.75, label: '一直拿着', sub: pct(X.hold.ret, true) }, { vals: X.equity, color: 'var(--series-1)', w: 2, label: '这条规则', sub: pct(s.ret, true) }],
      band: s.dd > 0.02 ? { from: s.dd_from, to: s.dd_to, label: '最多回落 ' + pct(s.dd) } : null });
    const HOW = how(r, X.stamp);
    const items = H.items.map((c) => '<li class="h-item"><h3>' + esc(c.title) + '</h3>' + stateChip(c.status) +
      (c.key === 'hold' ? '<table class="mini"><thead><tr><th scope="col"><span class="sr-only">项目</span></th><th scope="col">这条规则</th><th scope="col">一直拿着</th></tr></thead><tbody><tr><th scope="row">总收益</th><td>' + pct(c.numbers.rule, true) + '</td><td>' + pct(c.numbers.hold, true) + '</td></tr><tr><th scope="row">最多从高点回落</th><td>' + pct(c.numbers.rule_dd) + '</td><td>' + pct(c.numbers.hold_dd) + '</td></tr></tbody></table>' : '<p>' + esc(c.text) + '</p>') +
      '<details class="how"><summary>' + ic('chev') + '怎么算的</summary><div>' + HOW[c.key] + '</div></details></li>').join('');
    const health = '<section class="panel health" aria-labelledby="hc-h"><div class="panel-h"><h2 id="hc-h">体检</h2><span class="grow"></span><span class="h-score">能检查的 <span class="num">' + H.n + '</span> 项里通过 <span class="num">' + H.passed + '</span> 项</span>' +
      (H.made ? '' : '<p class="h-lost">这个规则在这段时间没赚钱</p>') + '</div><p class="h-fixed">' + FIXED + '</p><ul class="h-list">' + items + '</ul></section>';
    const demo = S.demo ? '<div class="demo-bar"><div><strong>这是一个例子，用的是编出来的示例数据。</strong><p>左边是这条规则过去的结果，右边的体检说这个结果有多可靠。你自己的数据可以先导入，等「搭规则」那一页做好就能用上。</p></div><a class="btn primary" href="#/data">放进你的数据 ' + ic('arrow') + '</a></div>' : '';
    $('#content').innerHTML = demo +
      '<div class="res-top"><section class="panel" aria-labelledby="fig-h"><h2 class="sr-only" id="fig-h">主要数字</h2><div class="figs">' + figs + '</div>' +
      '<div class="chart-wrap"><div class="chart-cap"><span>资金变化（元）<a class="btn link xs" href="#tr-h" data-jump style="margin-left:10px">往下看每次买卖的原因 ↓</a></span><span class="legend"><span><i class="sw" style="color:var(--series-1)"></i>这条规则</span><span><i class="sw dash" style="color:var(--series-ref)"></i>一直拿着不动</span><span><i class="sw" style="border-top:8px solid var(--band);vertical-align:-2px"></i>最多回落的那段</span></span></div>' + eq.svg + '</div>' +
      X.notes.map((t) => '<p class="limit-note">' + ic('info') + '<span>' + esc(t) + '。</span></p>').join('') + '</section>' + health + '</div>' + tradesPanel();
    attachHover('eq', eq, (i) => '<b>' + D[i] + '</b><br>这条规则 ' + nf.format(X.equity[i]) + ' 元<br>一直拿着 ' + nf.format(X.hold.equity[i]) + ' 元');
    bindPx(); bindResults();
  }

  // 图上的标记：成交的买卖，和想买卖但没成交的
  const KIND = { limitup: '涨停没买进', limitdown: '跌停没卖出', suspend: '停牌没成交', other: '没成交' };
  const markKind = (t) => (t.status === 'filled' ? t.side : t.why_not);
  const kindName = (r, t) => (t.status === 'filled' ? words(r)[t.side] : t.status === 'expired' ? '到期没成交' : t.status === 'adjust' ? t.action : KIND[t.why_not]);
  const markers = () => S.result.trades.map((t, k) => Object.assign({ id: 'm' + k, kind: markKind(t) }, t)).filter((t) => t.status === 'filled' || t.status === 'rejected');
  const SPANS = [[21, '1 个月'], [62, '3 个月'], [122, '半年'], [244, '整年']];
  const yearOf = (i) => S.result.dates[i].slice(0, 4);
  function setWin(from, span) {
    const hi = S.result.dates.length - 1, a = Math.max(0, Math.min(from, hi - span + 1));
    S.win = { span, a, b: Math.min(hi, a + span - 1) };
  }
  const showBar = (i, span) => setWin(i - Math.floor(span / 2), span);
  const SHAPE = { buy: '<path class="m-buy" d="M0 -6 L6 5 L-6 5 Z"/>', sell: '<path class="m-sell" d="M0 6 L6 -5 L-6 -5 Z"/>', limitup: '<path class="m-limit" d="M0 -6 L6 5 L-6 5 Z"/>', limitdown: '<path class="m-limitdown" d="M0 6 L6 -5 L-6 -5 Z"/>', suspend: '<rect class="m-susp" x="-5" y="-5" width="10" height="10"/>', other: '<circle class="m-susp" r="5"/>' };
  const shape = (k, n) => '<svg width="' + n + '" height="' + n + '" viewBox="-7 -7 14 14" aria-hidden="true">' + SHAPE[k] + '</svg>';
  function tradesPanel() {
    const X = S.result, r = X.rule, D = X.dates, M = markers(), W = words(r);
    if (!S.win) {
      const m = M.find((x) => x.status === 'rejected') || M[0];
      S.sel = m ? m.id : null; showBar(m ? m.i : 0, 62);
    }
    const { a, b, span } = S.win, K = S.chart === 'k', vis = M.filter((m) => m.i >= a && m.i <= b);
    if (!vis.find((m) => m.id === S.sel)) S.sel = (vis.find((m) => m.status === 'rejected') || vis[0] || {}).id || null;
    const bars = X.bars.slice(a, b + 1), top = (c) => (K ? c[1] : c[3]), low = (c) => (K ? c[2] : c[3]);
    const lo = Math.min(...bars.map(low)), hi = Math.max(...bars.map(top));
    // 标记放在左右几根 K 线的最高点上面或最低点下面，不盖住价格；留多宽看一根 K 线占多少
    const near = Math.ceil(12 / (624 / bars.length));
    vis.forEach((m) => {
      const around = bars.slice(Math.max(0, m.i - a - near), m.i - a + near + 1);
      m.below = m.kind === 'limitup' || m.kind === 'buy' || (m.kind !== 'limitdown' && m.side === 'buy');
      m.v = m.below ? Math.min(...around.map(low)) : Math.max(...around.map(top));
    });
    const cols = ['var(--series-2)', 'var(--series-7)'];
    const ch = lineChart({ id: 'px', w: 760, h: 290, dates: D.slice(a, b + 1), padR: 84, ticks: 6, bars: K ? bars : null,
      series: (K ? [] : [{ vals: bars.map((c) => c[3]), color: 'var(--text-2)', w: 1.5, label: '收盘价' }]).concat(X.lines.map((l, k) => ({ vals: l.vals.slice(a, b + 1), color: cols[k], w: 1.5, label: l.label }))),
      extra: [lo, hi].concat(vis.map((m) => m.v + (m.below ? -0.16 : 0.16) * (hi - lo))),
      label: r.name + ' ' + D[a] + ' 到 ' + D[b] + ' 的' + (K ? ' K 线' : '收盘价') + '和买卖点',
      xl: (d, p) => { const m = +d.slice(5, 7); if (span <= 21) return !p || +d.slice(8) % 5 === 0 ? m + '-' + d.slice(8) : ''; if (p && p.slice(0, 7) === d.slice(0, 7)) return ''; return m === 1 || !p ? d.slice(0, 7) : span > 130 && m % 2 === 0 ? '' : m + ' 月'; },
      yfmt: (v) => (hi >= 1000 ? nf.format(v) : v.toFixed(hi < 10 ? 2 : 1)) });
    S.px = ch;
    const btns = vis.map((m) => '<button type="button" class="mk-btn" data-mk="' + m.id + '" aria-pressed="' + (m.id === S.sel) + '" style="left:' + (ch.x(m.i - a) / ch.W * 100).toFixed(2) + '%;top:calc(' + (ch.y(m.v) / ch.H * 100).toFixed(2) + '% ' + (m.below ? '+' : '-') + ' 18px)" aria-label="' + D[m.i] + ' ' + kindName(r, m) + '">' + shape(m.kind, 14) + '</button>').join('');
    const cur = yearOf(Math.floor((a + b) / 2)), years = [...new Set(D.map((d) => d.slice(0, 4)))];
    const seg = (list, on, key, label) => '<div class="seg" role="group" aria-label="' + label + '">' + list.map((k) => '<button type="button" data-' + key + '="' + k[0] + '" aria-pressed="' + (k[0] === on) + '">' + k[1] + '</button>').join('') + '</div>';
    const pan = (d, dis, t) => '<button class="btn sm" type="button" data-pan="' + d + '" aria-label="' + t + '" title="' + t + '"' + (dis ? ' disabled' : '') + '>' + ic(d < 0 ? 'back' : 'arrow') + '</button>';
    const seen = ['buy', 'sell'].concat(Object.keys(KIND).filter((k) => M.some((m) => m.kind === k)));
    const why = (t) => esc(t.reason) + (t.status === 'filled' || !t.note ? '' : '。' + esc(t.note));
    const cell = (v, f) => '<td class="n">' + (v ? f(v) : '—') + '</td>';
    const rows = X.trades.map((t) => '<tr><td class="num nw">' + D[t.i] + '</td><td class="nw">' + kindName(r, t) + '</td>' + (t.status === 'filled' ? cell(t.price, (v) => px(r, v)) + cell(t.qty, (v) => nfq.format(v) + ' ' + qtyWord(r)) : '<td class="n">—</td><td class="n">—</td>') + (t.status === 'filled' ? '<td class="n">' + nf2.format(t.fee) + '</td>' : cell(t.fee, (v) => nf2.format(v))) + '<td>' + why(t) + '</td></tr>').join('');
    const other = X.trades.length - X.sum.trades;
    return '<section class="panel trades" aria-labelledby="tr-h"><div class="panel-h"><h2 id="tr-h">买卖点</h2><span class="hint grow">点图上的标记，右边会写清楚为什么在这天买卖。</span>' + seg(years.map((y) => [y, y]), cur, 'year', '看哪一年') + '</div>' +
      '<div class="trades-b"><div class="price-area"><div class="px-tools">' + seg([['k', 'K 线'], ['line', '收盘价线']], S.chart, 'chart', '画法') + seg(SPANS, span, 'span', '一次看多长') +
      pan(-1, a <= 0, '往前看') + '<span class="num small muted">' + D[a] + ' 到 ' + D[b] + '</span>' + pan(1, b >= D.length - 1, '往后看') + '</div>' +
      '<div class="chart-cap"><span>价格（' + unit(r) + '）' + (K ? '　空心：收盘比开盘高，实心：收盘比开盘低' : '') + '</span><span class="legend">' + seen.map((k) => '<span class="mk">' + shape(k, 12) + (W[k] || KIND[k]) + '</span>').join('') + '</span></div>' +
      '<div class="plot">' + ch.svg + btns + '</div></div><div class="why" id="why" aria-live="polite">' + whyHtml(M) + '</div></div>' +
      '<details class="tbl-all how"><summary>' + ic('chev') + '用表格看全部 ' + X.sum.trades + ' 次买卖' + (other ? '和 ' + other + ' 条其他记录' : '') + '</summary><div class="tbl-scroll" style="padding:0;background:none" tabindex="0" aria-label="全部买卖"><table class="grid"><thead><tr><th>日期</th><th>动作</th><th class="n">成交价</th><th class="n">数量</th><th class="n">' + feeWord(X) + '（元）</th><th>原因</th></tr></thead><tbody>' + rows + '</tbody></table></div></details></section>';
  }
  const gap = (w) => (/^\d/.test(w) ? ' ' + w : w);
  function whyHtml(M) {
    const X = S.result, r = X.rule, D = X.dates, W = words(r), m = M.find((x) => x.id === S.sel);
    const nav = '<div class="nav-mk"><button class="btn sm" type="button" data-step="-1"' + (stepTo(M, -1) ? '' : ' disabled') + '>上一个</button><button class="btn sm" type="button" data-step="1"' + (stepTo(M, 1) ? '' : ' disabled') + '>下一个</button></div>';
    if (!m) return '<p class="muted">这一段没有买卖。点下面的按钮，跳到离这里最近的一次。</p>' + nav;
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
        suspend: '本来次日开盘' + act + '。可是 ' + D[m.i] + ' 停牌，没法成交。', other: day + '没有成交：' + m.note + '。' }[m.kind]) + '这次信号作废，等下一次。';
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
    const press = () => { $$('.mk-btn').forEach((x) => x.setAttribute('aria-pressed', x.dataset.mk === S.sel)); $('#why').innerHTML = whyHtml(markers()); };
    const goYear = (y) => { S.sel = null; setWin(S.result.dates.findIndex((d) => d.slice(0, 4) === y), S.win.span); redrawTrades(); $('[data-year="' + y + '"]').focus(); };
    c.onkeydown = (e) => {
      const y = e.target.dataset.year, d = { ArrowRight: 1, ArrowLeft: -1 }[e.key]; if (!y || !d) return;
      const ys = $$('[data-year]').map((b) => b.dataset.year), to = ys[ys.indexOf(y) + d];
      if (to) { e.preventDefault(); goYear(to); }
    };
    c.onclick = (e) => {
      if (e.target.closest('[data-jump]')) { e.preventDefault(); $('.trades').scrollIntoView({ block: 'start' }); $('[data-year][aria-pressed="true"]').focus({ preventScroll: true }); return; }
      const b = e.target.closest('button'); if (!b) return;
      const w = S.win, k = b.dataset;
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
    const X = S.result, r = X.rule, a = S.win.a;
    attachHover('px', S.px, (k) => { const b = X.bars[a + k], p = (v) => px(r, v); return '<b>' + X.dates[a + k] + '</b><br>' + (b[4] ? '停牌' : '开 ' + p(b[0]) + '　收 ' + p(b[3]) + '<br>高 ' + p(b[1]) + '　低 ' + p(b[2])); });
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
    head('我的记录', '存下来的回测都在这里。勾选两条，右边会并排比较。', '', R && R.length && R.every((x) => x.rule.sample));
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
        '<span class="r-num">' + nw('总收益 ' + pct(x.sum.ret, true)) + ' · ' + nw('能检查的 ' + x.health.n + ' 项里通过 ' + x.health.passed + ' 项') + '</span>' +
        '<span class="r-num">' + x.rule.start + ' 到 ' + x.rule.end + '</span><span class="r-num">' + nw('本金 ' + nf.format(x.rule.cash) + ' 元') + ' · ' + nw('存于 ' + x.saved_at.slice(0, 16).replace('T', ' ')) + '</span>' +
        '<span class="r-acts"><button class="btn sm" type="button" data-open="' + x.id + '">打开结果</button></span>' +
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
      row('总收益', (X) => pct(X.sum.ret, true)) + row('一直拿着不动', (X) => pct(X.hold.ret, true)) + row('平均每年', (X) => pct(X.sum.annual, true)) +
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
    const hrow = (c, k) => '<tr><th scope="row" class="small" style="font-weight:550">' + esc(c.title) + '</th>' + two.map((X) => '<td class="state-cell">' + stateChip(X.health.items[k].status) + '<p>' + esc(X.health.items[k].text) + '</p></td>').join('') + '</tr>';
    const hsum = (X, k) => '<th scope="col">' + 'AB'[k] + '：能检查的 ' + X.health.n + ' 项里通过 ' + X.health.passed + ' 项' + (X.health.made ? '' : '<br><span class="small" style="font-weight:600">这个规则在这段时间没赚钱</span>') + '</th>';
    return '<div class="cmp">' + figs + chart + '<section class="panel" aria-labelledby="c3"><div class="panel-h"><h2 id="c3" class="grow">体检</h2></div><p class="h-fixed">' + FIXED + '</p><table class="grid"><thead><tr><th scope="col" style="width:28%"><span class="sr-only">体检项</span></th>' + two.map(hsum).join('') + '</tr></thead><tbody>' + two[0].health.items.map(hrow).join('') + '</tbody></table></section></div>';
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
      const o = e.target.closest('[data-open]'), b = e.target.closest('[data-del]');
      try {
        if (o) showResult(await full(o.dataset.open), false);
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
    if (/^[1-4]$/.test(e.key)) { e.preventDefault(); location.hash = '#/' + ROUTES[+e.key - 1]; }
    if (e.key.toLowerCase() === 's' && route() === 'results') { e.preventDefault(); const sv = $('#save'); if (sv) sv.click(); else if (S.result) toast('这次结果已经存过了，在「我的记录」里。'); }
  });

  // ---------- 启动 ----------
  async function start() {
    try { S.app = await call('/api/state'); S.error = null; } catch (e) { S.error = e.message; }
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
