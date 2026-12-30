/* 知数回测 AziQuant Pro 专业量化桌面工作台前端
   所有核心回测撮合、ODS->HFQ 管道、契约校验与归因指标均由本机 Python + DuckDB 引擎计算返回。 */
(function () {
  'use strict';

  const $ = (sel, root) => (root || document).querySelector(sel);
  const $$ = (sel, root) => Array.from((root || document).querySelectorAll(sel));
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const ic = (id, cls) => '<svg class="icon' + (cls ? ' ' + cls : '') + '" aria-hidden="true"><use href="#i-' + id + '"/></svg>';

  const fmt = (a, b) => new Intl.NumberFormat('zh-CN', { minimumFractionDigits: a, maximumFractionDigits: b });
  const nf0 = fmt(0, 0), nf1 = fmt(1, 1), nf2 = fmt(2, 2), nf3 = fmt(3, 3), nf4 = fmt(0, 4), nfq = fmt(0, 2);
  const pct = (x, signed, digits) => {
    if (x == null || !Number.isFinite(x)) return '—';
    const d = digits == null ? 2 : digits;
    const v = Math.abs(x * 100).toFixed(d);
    const zero = +v === 0;
    return (!zero && x < 0 ? '−' : !zero && signed && x > 0 ? '+' : '') + v + '%';
  };
  const money = (x, signed) => {
    if (x == null || !Number.isFinite(x)) return '—';
    const v = Math.round(x);
    return (v < 0 ? '−' : signed && v > 0 ? '+' : '') + nf0.format(Math.abs(v));
  };
  const money2 = (x, signed) => {
    if (x == null || !Number.isFinite(x)) return '—';
    const abs = nf2.format(Math.abs(x));
    return (x < -0.004 ? '−' : signed && x > 0.004 ? '+' : '') + abs;
  };
  const wan = (v) => (Math.abs(v) >= 10000 ? nfq.format(v / 10000) + '万' : nf0.format(v));
  const size = (b) => (b >= 1e9 ? (b / 1e9).toFixed(2) + ' GB' : b >= 1e6 ? (b / 1e6).toFixed(1) + ' MB' : b >= 1024 ? Math.round(b / 1024) + ' KB' : (b || 0) + ' B');
  const signCls = (x) => (x > 0.0001 ? 'pos' : x < -0.0001 ? 'neg' : '');
  const MAC = /Mac/.test(navigator.platform), MOD = MAC ? '⌘' : 'Ctrl';
  const VAULT = MAC ? '系统钥匙串' : /Win/.test(navigator.platform) ? 'Windows 凭据库' : '系统密钥环';

  // ---------- Token & RPC ----------
  const qs = new URLSearchParams(location.search);
  if (qs.get('token')) {
    sessionStorage.setItem('zs-token', qs.get('token'));
    history.replaceState(null, '', location.pathname + location.hash);
  }
  async function call(path, body, raw) {
    let r;
    try {
      r = await fetch(path, {
        method: body === undefined ? 'GET' : 'POST',
        headers: { 'X-Zsbt-Token': sessionStorage.getItem('zs-token') || '' },
        body: body === undefined ? undefined : raw ? body : JSON.stringify(body),
      });
    } catch (e) {
      throw new Error('本地回测服务未响应，请确认后台进程处于运行态');
    }
    const data = await r.json();
    if (!r.ok) throw Object.assign(new Error(data.error || '请求执行失败'), { status: r.status, data });
    return data;
  }

  // ---------- 常量与字典 ----------
  const ROUTES = ['data', 'rules', 'results', 'records'];
  const NAV_META = {
    data: { name: '数据管道', ico: 'data' },
    rules: { name: '策略工作台', ico: 'code' },
    results: { name: '回测终端', ico: 'chart' },
    records: { name: '回测归档', ico: 'list' },
  };
  const TPL = {
    ma_cross: '双均线交叉',
    donchian: '唐奇安通道突破',
    rsi: 'RSI 极值回归',
    boll: '布林带突破',
    price_ma: '单均线趋势',
    momentum: '区间动量择时',
    grid: '等比网格交易',
    streak: '连跌反转择时',
    dca: '定额分批建仓',
    buy_hold: '基准买入持有',
  };
  const TPL_SPEC = {
    ma_cross: 'MA(short) 上穿/下穿 MA(long)',
    donchian: '突破 N 日高点买入 / 跌破 M 日低点平仓',
    rsi: 'RSI(N) < low 超卖入场 / > high 止盈',
    boll: '跌破中轨 − K·σ 买入 / 突破上轨平仓',
    price_ma: '收盘站上 MA(N) 做多 / 跌破离场',
    momentum: 'N 日涨幅 > up% 追趋势 / 跌幅 > down% 止损',
    grid: '按 step% 等比网格分 units 档吸筹派发',
    streak: '连续阴线 N 日反转入场 / 连阳 M 日兑现',
    dca: '每 every 交易日定额建仓，上限 times 笔',
    buy_hold: '首 Bar 开盘全仓建仓持有至期末',
  };
  const PARAM_META = {
    ma_cross: [['short', '快线周期', 1, 250], ['long', '慢线周期', 2, 250], ['max_days', '最大持仓(0不限)', 0, 999]],
    donchian: [['buy_days', '突破高点窗口', 2, 250], ['sell_days', '跌破低点窗口', 2, 250]],
    rsi: [['days', 'RSI 周期', 2, 250], ['low', '超卖阈值', 5, 49], ['high', '超买阈值', 51, 95]],
    boll: [['days', '布林中轨周期', 2, 250], ['width', '标准差倍数', 1, 5]],
    price_ma: [['days', '均线周期', 2, 250]],
    momentum: [['days', '动量观察窗', 2, 250], ['up', '买入阈值(%)', 1, 100], ['down', '止损阈值(%)', 1, 100]],
    grid: [['step', '网格步长(%)', 1, 50], ['units', '网格总档数', 2, 50]],
    streak: [['down_days', '连跌天数', 1, 20], ['up_days', '连涨天数', 1, 20]],
    dca: [['every', '定投间隔(Bar)', 1, 250], ['times', '总建仓次数', 2, 100]],
    buy_hold: [],
  };
  const KINDS = { stock: 'A股', etf: 'ETF', cb: '可转债', future: '期指主力', index: '指数' };

  // ---------- 全局终端状态 ----------
  const S = {
    app: null,
    error: null,
    busy: null,
    report: null,
    preview: null,
    // ODS -> HFQ 数据管道状态
    pipe: {
      path: '',
      inspected: null,
      mapping: {},
      validation: null,
      materialized: null,
      busy: false,
      err: '',
    },
    // 主控栏全局回测配置（显眼直出，绝不折叠）
    cfg: {
      sample: true,
      code: 'DEMOA',
      codeObj: null,
      start: '2021-01-04',
      end: '2025-12-31',
      period: '1d',
      adj_mode: 'hfq',
      cash: 500000,
      exec_mode: 'next_open',
      slip_mode: 'bps',
      slip_val: 10,       // 10 bps = 0.10%
      comm_bps: 2.5,      // 2.5 bps = 万2.5
      min_comm: 5.0,
      stamp_bps: 5.0,     // 5.0 bps = 0.05%
      t_plus: true,
      limit_check: true,
      benchmark: 'DEMOIDX',
      direction: 'long',
    },
    // 策略工作台状态（默认进入自定义 Python 策略 IDE）
    mode: 'py', // 'py' | 'fill'
    showSpec: true,
    scripts: null, // { presets, custom, skeleton, spec }
    py: null,      // 当前编辑的脚本对象
    contract: null,
    run: null,
    tpl: 'ma_cross',
    tplParams: {
      ma_cross: { short: 5, long: 20, max_days: 35 },
      donchian: { buy_days: 20, sell_days: 10 },
      rsi: { days: 14, low: 30, high: 70 },
      boll: { days: 20, width: 2 },
      price_ma: { days: 20 },
      momentum: { days: 20, up: 5, down: 5 },
      grid: { step: 3, units: 10 },
      streak: { down_days: 3, up_days: 3 },
      dca: { every: 20, times: 12 },
      buy_hold: {},
    },
    // 回测终端分析状态
    result: null,
    resTab: 'all',        // 'all' | 'kline' | 'attr' | 'ledger'
    ledgerTab: 'trips',   // 'trips' | 'orders' | 'health'
    ledgerTag: '',
    ledgerFilter: 'all',  // 'all' | 'win' | 'loss' | 'open'
    activeCode: null,
    codeBarsCache: {},
    win: null,            // { span, a, b }
    selMarkerId: null,
    selTripId: null,
    // 归档对比状态
    records: null,
    bad: 0,
    full: {},
    picked: [],
    // 数据服务可选面板
    keyEdit: false,
    grants: null,
    grantErr: null,
    sync: {},
  };

  const codeDisplay = (x) => (!x ? '' : (x.name && x.name !== x.code ? (x.code + ' · ' + x.name) : x.code));
  const route = () => {
    const r = location.hash.replace('#/', '');
    return ROUTES.includes(r) ? r : 'data';
  };
  const mainTables = () => (S.app ? S.app.tables.filter((t) => !t.aux) : []);
  const hasOwnDaily = () => (S.app ? S.app.tables.some((t) => t.runnable && t.id !== 'index_daily') : false);

  // ---------- 主题切换 ----------
  const isDark = () => document.documentElement.dataset.theme !== 'light';
  function applyThemeBtn() {
    const dark = isDark();
    const btn = $('#theme-btn');
    if (!btn) return;
    btn.innerHTML = ic(dark ? 'sun' : 'moon') + '<span>' + (dark ? '浅色主题' : '暗色主题') + '</span>';
    btn.setAttribute('aria-label', dark ? '切换为浅色主题' : '切换为暗色主题');
    const meta = $('meta[name="theme-color"]');
    if (meta) meta.content = dark ? '#090d14' : '#eef2f6';
  }
  $('#theme-btn').addEventListener('click', () => {
    const next = isDark() ? 'light' : 'dark';
    document.documentElement.dataset.theme = next;
    try { localStorage.setItem('zs-theme', next); } catch (e) {}
    applyThemeBtn();
  });
  $('#gloss-btn').addEventListener('click', () => $('#dlg-gloss').showModal());
  $$('kbd.mod').forEach((k) => (k.textContent = MOD));

  // ---------- Toast & Confirm ----------
  function toast(msg, action) {
    const el = document.createElement('div');
    el.className = 'toast';
    el.innerHTML = '<span>' + esc(msg) + '</span>' +
      (action ? '<button class="btn sm primary" type="button">' + esc(action.label) + '</button>' : '') +
      '<button class="btn sm ghost t-x" type="button" aria-label="关闭通知">' + ic('x') + '</button>';
    $('#toasts').appendChild(el);
    let closed = false;
    const close = () => { if (closed) return; closed = true; el.remove(); };
    const timer = setTimeout(close, action ? 8000 : 4200);
    el.querySelector('.t-x').onclick = () => { clearTimeout(timer); close(); };
    if (action) {
      el.querySelector('.btn.primary').onclick = () => { clearTimeout(timer); action.run(); close(); };
    }
  }
  const oops = (e) => toast(e.message || String(e));
  function sure(title, text, goLabel) {
    const d = $('#dlg-sure');
    $('#sure-title').textContent = title;
    $('#sure-text').textContent = text;
    $('#sure-go').textContent = goLabel;
    d.returnValue = '';
    return new Promise((resolve) => {
      d.onclose = () => resolve(d.returnValue === 'ok');
      d.showModal();
    });
  }

  // ---------- 顶部栏与侧边导航渲染 ----------
  function renderNav() {
    const cur = route();
    const T = mainTables();
    const hfqReady = S.app && S.app.tables.some((t) => t.id === 'daily_hfq');
    const subs = {
      data: T.length ? (T.length + ' 表' + (hfqReady ? ' · HFQ 就绪' : '')) : '待绑定 ODS 源',
      rules: S.run && S.run.status === 'running'
        ? ('运行中 ' + (S.run.total ? Math.floor((S.run.done / S.run.total) * 100) : 0) + '%')
        : (S.mode === 'py' ? (S.py ? S.py.name : 'Python IDE') : TPL[S.tpl]),
      results: S.result ? ('Net ' + pct(S.result.sum.ret, true, 1) + ' · DD ' + pct(S.result.sum.dd, false, 1)) : '待执行回测',
      records: (S.app ? S.app.records : 0) + ' 份归档',
    };
    $('#nav').innerHTML = ROUTES.map((k, i) =>
      '<a href="#/' + k + '" title="' + MOD + '+' + (i + 1) + '"' + (k === cur ? ' aria-current="page"' : '') + '>' +
      '<span class="nav-ico">' + ic(NAV_META[k].ico) + '</span>' +
      '<span class="lbl">' + NAV_META[k].name + '</span>' +
      '<span class="sub">' + esc(subs[k]) + '</span></a>'
    ).join('');

    const totalRows = S.app ? S.app.tables.reduce((acc, t) => acc + (t.rows || 0), 0) : 0;
    const latest = T.length ? T.map((t) => (t.last || '').slice(0, 10)).sort().pop() : '';
    $('#status-left').textContent =
      'ENGINE READY · ' +
      (T.length ? ('DuckDB ' + T.length + ' 主表 / ' + nf0.format(totalRows) + ' 行' + (latest ? ' · 最新交易日 ' + latest : '')) : '本地库空载（支持直连 ODS Parquet 或内置示例库）') +
      ' · ' + MOD + '+1~4 切换工作区';
  }

  function setHead(title, lead, actsHtml, badgesHtml) {
    $('#page-head').innerHTML =
      '<div class="titles"><h1>' + esc(title) + (badgesHtml ? ' ' + badgesHtml : '') + '</h1>' +
      (lead ? '<p class="lead">' + esc(lead) + '</p>' : '') +
      '</div><div class="acts">' + (actsHtml || '') + '</div>';
  }

  function render() {
    const cur = route();
    renderNav();
    document.title = NAV_META[cur].name + ' · 知数回测 AziQuant Pro';
    const c = $('#content');
    c.onclick = c.onchange = c.oninput = c.onkeydown = null;
    $('#page-head').onclick = null;

    if (S.error) {
      setHead(NAV_META[cur].name, '后台连接异常', '');
      c.innerHTML = '<div class="panel cmp-empty" role="alert"><p style="font-size:15px;font-weight:600;color:var(--text)">本地引擎连接中断</p><p class="small muted" style="margin:8px 0 14px">' + esc(S.error) + '</p><button class="btn primary" type="button" id="retry-boot">重新连接</button></div>';
      $('#retry-boot').onclick = () => boot();
      return;
    }
    ({ data: renderData, rules: renderRules, results: renderResults, records: renderRecords })[cur]();
  }
  window.addEventListener('hashchange', () => {
    render();
    $('#content').scrollTop = 0;
    $('#main').focus({ preventScroll: true });
  });

  // =========================================================================
  // 1. 数据管道工作区 (ODS Parquet -> Schema Mapping -> DuckDB HFQ Materialize)
  // =========================================================================
  function renderData() {
    renderNav();
    const T = mainTables();
    const P = S.pipe;
    const step1Done = !!P.inspected;
    const step2Done = !!(P.validation && P.validation.passed);
    const step3Done = !!P.materialized || S.app.tables.some((t) => t.id === 'daily_hfq');

    setHead(
      '本地数据管道 (ODS → HFQ)',
      '直连本地 ODS Parquet 目录 · 字段契约映射 · DuckDB 后复权与涨跌停状态派生',
      (S.result ? '<a class="btn ok" href="#/results">' + ic('chart') + '查看 HFQ 回测报告</a>' : '') +
      '<button class="btn" type="button" data-act="ods-demo">' + ic('folder') + '加载内置 ODS Parquet 示例源</button>' +
      '<button class="btn" type="button" data-act="pick">' + ic('upload') + '导入单文件 / ZIP</button>' +
      '<a class="btn primary" href="#/rules">策略工作台 ' + ic('arrow') + '</a>',
      step3Done ? '<span class="tag ok">' + ic('check') + 'HFQ 管道已就绪</span>' : '<span class="tag blue">DuckDB Engine</span>'
    );

    const stepsHtml =
      '<div class="pipe-steps" aria-label="ODS 数据管道闭环步骤">' +
        '<div class="pipe-step-pill ' + (step1Done ? 'done' : 'active') + '"><span class="idx">STEP 01</span><span>绑定本地 ODS Parquet 数据源目录</span></div>' +
        '<div class="pipe-step-pill ' + (step2Done ? 'done' : step1Done ? 'active' : '') + '"><span class="idx">STEP 02</span><span>确认 / 微调 ODS 核心字段映射</span></div>' +
        '<div class="pipe-step-pill ' + (step3Done ? 'done' : step2Done ? 'active' : '') + '"><span class="idx">STEP 03</span><span>连续性与复权因子检验 → HFQ 落库回测</span></div>' +
      '</div>';

    const insp = P.inspected;
    const chips = insp
      ? '<div class="file-chips">' +
          '<span class="tag blue">周期 ' + esc(insp.frequency.toUpperCase()) + '</span>' +
          '<span class="tag outline">分片 ' + insp.files_count + ' 个 · ' + size(insp.total_bytes) + '</span>' +
          insp.quote_files.slice(0, 4).map((f) => '<span class="tag mono">' + esc(f) + '</span>').join('') +
          (insp.has_adj_table ? '<span class="tag ok">' + ic('check') + '独立 adj_factor 表已关联</span>' : '') +
          insp.aux_tables.filter((a) => a !== 'adj_factor').map((a) => '<span class="tag">' + esc(a) + '</span>').join('') +
        '</div>'
      : '';

    const bindBox =
      '<section class="panel" id="drop">' +
        '<div class="panel-h"><h2>① 本地 ODS Parquet 数据源目录绑定</h2><span class="grow"></span><span class="hint">支持网盘同步到本地的 ODS 原始行情目录或单文件 (.parquet / .csv)</span></div>' +
        '<div class="panel-b">' +
          '<div class="source-bar">' +
            '<input type="text" id="ods-path" class="mono-path" autocomplete="off" spellcheck="false" placeholder="/path/to/local/ods_parquet_folder 或 .parquet 文件路径…" value="' + esc(P.path) + '" aria-label="本地 ODS Parquet 数据源路径">' +
            '<button class="btn primary" type="button" data-act="ods-inspect"' + (P.busy ? ' disabled' : '') + '>' + ic('refresh', P.busy ? 'spin' : '') + '扫描数据源</button>' +
            '<button class="btn" type="button" data-act="ods-demo"' + (P.busy ? ' disabled' : '') + '>' + ic('bolt') + '一键绑定内置 ODS 示例目录</button>' +
          '</div>' +
          (P.err ? '<div class="err" style="margin-top:8px" role="alert">' + ic('alert') + '<span>' + esc(P.err) + '</span></div>' : '') +
          chips +
        '</div>' +
      '</section>';

    let workbenchHtml = '';
    if (insp) {
      const colOpts = (selected, key) => {
        let opts = '<option value="">— 未映射 / 自动派生 —</option>';
        if (key === 'adj_factor' && insp.has_adj_table) {
          opts += '<option value="__EXTERNAL_ADJ_TABLE__"' + (selected === '__EXTERNAL_ADJ_TABLE__' ? ' selected' : '') + '>[独立 adj_factor Parquet 表关联]</option>';
        }
        insp.columns.forEach((col) => {
          opts += '<option value="' + esc(col) + '"' + (selected === col ? ' selected' : '') + '>' + esc(col) + ' (' + esc(insp.column_types[col] || '') + ')</option>';
        });
        return opts;
      };

      const mapRows = insp.field_specs.map((fs) => {
        const cur = P.mapping[fs.key] || '';
        const ok = !!cur;
        const badge = cur === '__EXTERNAL_ADJ_TABLE__'
          ? '<span class="tag ok">JOIN ADJ</span>'
          : ok
            ? '<span class="tag ok">MAPPED</span>'
            : fs.required
              ? '<span class="tag fail">REQUIRED</span>'
              : '<span class="tag">DERIVED</span>';
        return '<tr>' +
          '<td class="mono" style="font-weight:600">' + esc(fs.key) + '</td>' +
          '<td>' + esc(fs.label) + (fs.required ? ' <span class="pos">*</span>' : '') + '</td>' +
          '<td><select data-map-key="' + esc(fs.key) + '" aria-label="映射 ' + esc(fs.label) + '">' + colOpts(cur, fs.key) + '</select></td>' +
          '<td class="n">' + badge + '</td>' +
        '</tr>';
      }).join('');

      const V = P.validation;
      const auditBody = !V
        ? '<div class="panel-b"><p class="small muted">正在执行 DuckDB 字段与连续性扫描…</p></div>'
        : '<div class="audit-kpis">' +
            '<div class="audit-kpi"><div class="k-lbl">有效记录行数</div><div class="k-val num">' + nf0.format(V.rows_total) + '</div></div>' +
            '<div class="audit-kpi"><div class="k-lbl">覆盖标的数</div><div class="k-val num">' + nf0.format(V.symbol_count) + '</div></div>' +
            '<div class="audit-kpi"><div class="k-lbl">时间区间</div><div class="k-val num" style="font-size:12px">' + esc((V.min_date || '—') + ' ~ ' + (V.max_date || '—')) + '</div></div>' +
            '<div class="audit-kpi"><div class="k-lbl">复权因子完整率</div><div class="k-val num ' + (V.adj_factor_coverage >= 0.999 ? 'g-dn' : '') + '">' + (V.adj_factor_coverage * 100).toFixed(2) + '% <span class="xs faint">(' + V.ex_rights_events + '次除权)</span></div></div>' +
          '</div>' +
          '<ul class="check-list">' +
            V.checks.map((ck) => {
              const stTag = ck.status === 'pass'
                ? '<span class="tag ok">' + ic('check') + 'PASS</span>'
                : ck.status === 'warn'
                  ? '<span class="tag warn">WARN</span>'
                  : '<span class="tag fail">' + ic('x') + 'FAIL</span>';
              return '<li class="check-item">' + stTag +
                '<div><div class="c-title">' + esc(ck.label) + '</div><div class="c-desc">' + esc(ck.detail) + '</div></div>' +
                '<span class="mono xs faint">' + esc(ck.key.toUpperCase()) + '</span></li>';
            }).join('') +
          '</ul>' +
          '<div class="panel-b" style="border-top:1px solid var(--border);display:flex;justify-content:space-between;align-items:center;gap:8px">' +
            '<span class="xs muted">' + (P.materialized ? ('已落盘 HFQ 宽表 ' + nf0.format(P.materialized.rows_materialized) + ' 行 · 可直接回测') : (V.passed ? '所有必检项通过，可执行 DuckDB 后复权落表' : '请修正标红字段映射后再执行入库')) + '</span>' +
            '<div style="display:flex;gap:8px">' +
              '<button class="btn" type="button" data-act="ods-validate"' + (P.busy ? ' disabled' : '') + '>' + ic('refresh') + '复核检验</button>' +
              '<button class="btn primary" type="button" data-act="ods-materialize"' + (P.busy || !V.passed ? ' disabled' : '') + '>' + ic('layers') + '执行 ODS → HFQ 管道入库</button>' +
            '</div>' +
          '</div>';

      workbenchHtml =
        '<div class="pipe-workbench">' +
          '<section class="panel map-table">' +
            '<div class="panel-h"><h2>② ODS 核心字段契约映射</h2><span class="grow"></span><span class="hint">自动匹配标准 ODS 字段，支持手动改绑源列</span></div>' +
            '<table class="grid"><thead><tr><th>标准字段</th><th>语义职责</th><th>源 Parquet 列名 (DuckDB Type)</th><th class="n">状态</th></tr></thead><tbody>' + mapRows + '</tbody></table>' +
          '</section>' +
          '<section class="panel" style="display:flex;flex-direction:column">' +
            '<div class="panel-h"><h2>③ 字段完整性、连续性与 HFQ 后复权管道校验</h2><span class="grow"></span>' +
              (V ? (V.passed ? '<span class="tag ok">' + ic('check') + 'ALL CHECKS GREEN</span>' : '<span class="tag fail">VALIDATION FAILED</span>') : '') +
            '</div>' +
            auditBody +
          '</section>' +
        '</div>';
    }

    const reportHtml = S.report ? renderImportReport(S.report) : '';
    const tablesHtml = renderTablesPanel(T);

    $('#content').innerHTML = stepsHtml + bindBox + workbenchHtml + reportHtml + tablesHtml;
    bindDataEvents();
  }

  function renderImportReport(R) {
    const closeBtn = '<button class="btn sm ghost" type="button" data-act="report-x" aria-label="关闭入库回执">' + ic('x') + '</button>';
    if (R.error) {
      return '<section class="panel" role="alert"><div class="panel-h"><h2 class="grow">数据入库异常</h2>' + closeBtn + '</div><div class="panel-b"><div class="err">' + ic('alert') + '<span>' + esc((R.file ? R.file + '：' : '') + R.error) + '</span></div></div></section>';
    }
    const items = (R.tables || []).map((t) =>
      '<li><b>' + esc(t.label) + '</b>：新增 <span class="num">' + nf0.format(t.rows_added) + '</span> 行（总计 <span class="num">' + nf0.format(t.rows_total) + '</span> 行）' +
      (t.gaps && t.gaps.length ? ' · 检测到 ' + t.gaps.length + ' 个交易日缺口' : '') + '</li>'
    ).join('');
    return '<section class="panel"><div class="panel-h"><h2 class="grow">数据包入库回执 · ' + esc(R.package || R.file || '') + '</h2>' + closeBtn + '</div>' +
      '<div class="panel-b">' + (items ? '<ul style="margin:0;padding-left:18px;font-size:12px">' + items + '</ul>' : '<p class="xs muted">哈希一致，无增量行写入。</p>') + '</div></section>';
  }

  function renderTablesPanel(T) {
    const allTables = S.app ? S.app.tables : [];
    if (!allTables.length) {
      return '<section class="panel"><div class="panel-h"><h2>本地 DuckDB 引擎仓表清单</h2><span class="grow"></span><span class="hint">当前尚无落盘用户表；可点击上方「一键绑定内置 ODS 示例目录」体验完整 ODS→HFQ 管道，或在策略工作台使用内置示例库</span></div></section>';
    }
    const rowHtml = (t) => {
      const open = S.preview && S.preview.id === t.id;
      const span = t.first ? (esc(t.first.slice(0, 10)) + ' ~ ' + esc(t.last.slice(0, 10))) : '—';
      const badge = t.id === 'daily_hfq'
        ? '<span class="tag ok">HFQ 后复权宽表</span>'
        : t.aux
          ? '<span class="tag">辅助元数据</span>'
          : '<span class="tag blue">ODS 主行情</span>';
      return '<tr' + (open ? ' class="active-row"' : '') + '>' +
        '<td><b class="mono">' + esc(t.id) + '</b> <span class="muted">(' + esc(t.label) + ')</span> ' + badge + '</td>' +
        '<td class="n num">' + (t.codes ? nf0.format(t.codes) : '—') + '</td>' +
        '<td class="mono xs">' + span + '</td>' +
        '<td class="n num">' + nf0.format(t.rows) + '</td>' +
        '<td class="n num muted">' + size(t.bytes) + '</td>' +
        '<td class="n">' +
          '<button class="btn sm" type="button" data-prev="' + esc(t.id) + '">' + (open ? '收起' : '抽样预览') + '</button> ' +
          '<button class="btn sm ghost" type="button" data-exp="' + esc(t.id) + '">' + ic('download') + 'CSV</button>' +
          (t.aux ? '' : ' <button class="btn sm ghost" type="button" data-del="' + esc(t.id) + '" aria-label="删除表 ' + esc(t.id) + '">' + ic('trash') + '</button>') +
        '</td></tr>' +
        (open ? '<tr class="preview-row"><td colspan="6">' + renderPreviewHtml(t, S.preview.data) + '</td></tr>' : '');
    };
    return '<section class="panel">' +
      '<div class="panel-h"><h2 class="grow">本地 DuckDB 已就绪行情与派生表 (' + allTables.length + ')</h2><span class="hint">库文件体积 ' + size(S.app.size) + '</span></div>' +
      '<table class="grid"><thead><tr><th>物理表名 (语义)</th><th class="n">标的数</th><th>时间覆盖区间</th><th class="n">总行数</th><th class="n">存储占用</th><th class="n">操作</th></tr></thead>' +
      '<tbody>' + allTables.map(rowHtml).join('') + '</tbody></table></section>';
  }

  function renderPreviewHtml(t, d) {
    if (!d) return '<div class="preview plain"><p class="xs muted">正在查询 DuckDB 样本…</p></div>';
    if (d.columns) {
      return '<div class="preview plain"><table class="grid"><thead><tr>' + d.columns.map((c) => '<th>' + esc(c) + '</th>').join('') + '</tr></thead><tbody>' +
        d.rows.map((r) => '<tr>' + r.map((v) => '<td class="mono num">' + (v == null ? '—' : esc(v)) + '</td>').join('') + '</tr>').join('') + '</tbody></table></div>';
    }
    const bars = (d.bars || []).filter((b) => b.slice(1, 5).every((v) => v != null));
    const rows = (d.bars || []).slice(-6).map((b) =>
      '<tr><td class="mono">' + esc(b[0].slice(0, 16)) + '</td>' + b.slice(1, 5).map((v) => '<td class="n num">' + nf4.format(v) + '</td>').join('') + '<td class="n num">' + (b[5] ? nf0.format(b[5]) : '—') + '</td></tr>'
    ).join('');
    return '<div class="preview"><div><table class="grid"><thead><tr><th>交易时间</th><th class="n">Open</th><th class="n">High</th><th class="n">Low</th><th class="n">Close</th><th class="n">Volume</th></tr></thead><tbody>' + rows + '</tbody></table></div>' +
      '<div class="kbox"><div class="cap"><span class="mono">' + esc(d.code) + ' · ' + esc(d.name) + '</span><span>尾部 ' + bars.length + ' Bar</span></div>' + miniKlineSvg(bars) + '</div></div>';
  }

  function miniKlineSvg(bars) {
    if (!bars.length) return '';
    const W = 244, H = 104, pad = 5;
    const lo = Math.min(...bars.map((b) => b[3])), hi = Math.max(...bars.map((b) => b[2]));
    const bw = (W - pad * 2) / bars.length;
    const y = (v) => pad + ((hi - v) / (hi - lo || 1)) * (H - pad * 2);
    const g = bars.map((b, i) => {
      const cx = pad + i * bw + bw / 2, up = b[4] >= b[1], col = up ? 'var(--up)' : 'var(--down)';
      const top = y(Math.max(b[1], b[4])), bot = y(Math.min(b[1], b[4]));
      return '<line x1="' + cx.toFixed(1) + '" x2="' + cx.toFixed(1) + '" y1="' + y(b[2]).toFixed(1) + '" y2="' + y(b[3]).toFixed(1) + '" stroke="' + col + '"/>' +
        '<rect x="' + (cx - bw * 0.34).toFixed(1) + '" y="' + top.toFixed(1) + '" width="' + (bw * 0.68).toFixed(1) + '" height="' + Math.max(1.2, bot - top).toFixed(1) + '" fill="' + col + '"/>';
    }).join('');
    return '<svg viewBox="0 0 ' + W + ' ' + H + '" width="100%" role="img" aria-label="近期K线缩略图">' + g + '</svg>';
  }

  async function inspectOdsSource(useDemo) {
    const P = S.pipe;
    const pathVal = $('#ods-path') ? $('#ods-path').value.trim() : P.path;
    if (!useDemo && !pathVal) {
      P.err = '请输入本地 ODS Parquet 目录或文件路径';
      renderData();
      return;
    }
    P.busy = true; P.err = ''; P.materialized = null;
    if (route() === 'data') renderData();
    try {
      const insp = await call('/api/pipeline/inspect', useDemo ? { demo: true } : { path: pathVal });
      P.path = insp.path;
      P.inspected = insp;
      P.mapping = Object.assign({}, insp.mapping);
      P.validation = await call('/api/pipeline/validate', { path: P.path, mapping: P.mapping });
    } catch (e) {
      P.err = e.message;
    } finally {
      P.busy = false;
      if (route() === 'data') renderData();
    }
  }

  async function validateOdsSource() {
    const P = S.pipe;
    if (!P.path) return;
    P.busy = true; P.err = '';
    if (route() === 'data') renderData();
    try {
      P.validation = await call('/api/pipeline/validate', { path: P.path, mapping: P.mapping });
    } catch (e) {
      P.err = e.message;
    } finally {
      P.busy = false;
      if (route() === 'data') renderData();
    }
  }

  async function materializeOdsSource() {
    const P = S.pipe;
    if (!P.path) return;
    P.busy = true; P.err = '';
    if (route() === 'data') renderData();
    try {
      const mat = await call('/api/pipeline/materialize', { path: P.path, mapping: P.mapping });
      P.materialized = mat;
      S.app = await call('/api/state');
      // 自动将主控栏切换到刚入库的本地 ODS->HFQ 库
      S.cfg.sample = false;
      if (mat.symbols_preview && mat.symbols_preview.length) {
        S.cfg.code = mat.symbols_preview[0];
        S.cfg.codeObj = null;
      }
      if (mat.min_date && mat.max_date) {
        S.cfg.start = mat.min_date;
        S.cfg.end = mat.max_date;
      }
      if (S.app.tables.some((t) => t.id === 'index_daily')) {
        S.cfg.benchmark = '000300.SH';
      }
      toast('ODS → HFQ 后复权管道入库完成：' + nf0.format(mat.rows_materialized) + ' 行已就绪', {
        label: '前往回测',
        run: () => { location.hash = '#/rules'; },
      });
    } catch (e) {
      P.err = e.message;
    } finally {
      P.busy = false;
      if (route() === 'data') renderData(); else renderNav();
    }
  }

  async function followJob(job) {
    S.busy = { title: job.title, text: job.text || '' };
    if (route() === 'data') renderData();
    try {
      while (job.status === 'running') {
        await new Promise((ok) => setTimeout(ok, 350));
        job = await call('/api/job?id=' + job.id);
        S.busy = { title: job.title, text: job.text || '' };
      }
    } catch (e) {
      job = { status: 'error', error: e.message };
    }
    S.busy = null; S.preview = null;
    try { S.app = await call('/api/state'); } catch (e) { S.error = e.message; }
    return job;
  }

  async function importSingleFile(f) {
    if (S.busy) return;
    if (!/\.(zip|parquet|parq|csv)$/i.test(f.name)) {
      S.report = { file: f.name, error: '仅支持 .parquet / .parq / .csv / .zip 数据文件' };
      if (route() === 'data') renderData();
      return;
    }
    S.report = null;
    try {
      const up = await call('/api/upload?name=' + encodeURIComponent(f.name), f, true);
      let pick = {};
      if (up.minute) {
        pick = await askMinutesModal(up);
        if (!pick) { call('/api/upload/cancel', { upload: up.upload }).catch(() => {}); return; }
      }
      const job = await followJob(await call('/api/import', Object.assign({ upload: up.upload }, pick)));
      S.report = job.status === 'done' ? job.result : { file: f.name, error: job.error };
      if (job.status === 'done' && hasOwnDaily()) S.cfg.sample = false;
    } catch (e) {
      S.report = { file: f.name, error: e.message };
    }
    if (route() === 'data') renderData(); else renderNav();
  }

  function askMinutesModal(up) {
    const d = $('#dlg-mins'), years = new Set(up.years.slice(-1)), codes = new Set(up.codes.length <= 12 ? up.codes : []);
    const pick = () => ({ upload: up.upload, years: years.size === up.years.length ? null : [...years], codes: codes.size === up.codes.length ? null : [...codes] });
    $('#mins-file').textContent = up.name;
    const box = (name, v, on, txt) => '<label class="check"><input type="checkbox" name="' + name + '" value="' + esc(v) + '"' + (on ? ' checked' : '') + '> ' + esc(txt) + '</label>';
    $('#mins-years-l').innerHTML = up.years.length ? up.years.map((y) => box('y', y, years.has(y), y + '')).join('') : '<p class="xs muted">全量年份</p>';
    $('#mins-find').hidden = up.codes.length <= 12; $('#mins-find').value = '';
    $('.mins-all').hidden = !up.codes.length;
    const renderList = () => {
      const kw = $('#mins-find').value.trim().toUpperCase();
      const hit = up.codes.filter((c) => c.toUpperCase().includes(kw));
      $('#mins-codes-l').innerHTML = !up.codes.length ? '<p class="xs muted">全量标的</p>' : hit.slice(0, 100).map((c) => box('c', c, codes.has(c), c)).join('');
    };
    let seq = 0;
    const calc = async () => {
      const go = $('#mins-go'), mine = ++seq, ok = (years.size || !up.years.length) && (codes.size || !up.codes.length);
      go.disabled = true;
      $('#mins-n').textContent = codes.size + '/' + up.codes.length;
      if (!ok) { $('#mins-size').textContent = '—'; $('#mins-hint').textContent = '至少勾选 1 个年份与 1 只标的'; return; }
      try {
        const r = await call('/api/inspect', pick());
        if (mine !== seq) return;
        $('#mins-size').textContent = size(r.bytes);
        $('#mins-free').textContent = '(可用磁盘 ' + size(r.free) + ')';
        $('#mins-hint').textContent = nf0.format(r.rows) + ' 行';
        go.disabled = r.bytes >= r.free;
      } catch (e) { if (mine === seq) $('#mins-hint').textContent = e.message; }
    };
    d.oninput = (e) => {
      const t = e.target;
      if (t.name === 'find') { renderList(); return; }
      const set = t.name === 'y' ? years : codes, v = t.name === 'y' ? +t.value : t.value;
      if (t.checked) set.add(v); else set.delete(v);
      calc();
    };
    $('#mins-all').onclick = () => { up.codes.forEach((c) => codes.add(c)); renderList(); calc(); };
    $('#mins-none').onclick = () => { codes.clear(); renderList(); calc(); };
    renderList(); calc(); d.returnValue = '';
    return new Promise((done) => { d.onclose = () => { seq++; done(d.returnValue === 'ok' ? pick() : null); }; d.showModal(); });
  }

  function bindDataEvents() {
    const c = $('#content');
    const handleDataClick = async (e) => {
      const b = e.target.closest('button');
      if (!b) return;
      const act = b.dataset.act;
      if (act === 'ods-inspect') return inspectOdsSource(false);
      if (act === 'ods-demo') return inspectOdsSource(true);
      if (act === 'ods-validate') return validateOdsSource();
      if (act === 'ods-materialize') return materializeOdsSource();
      if (act === 'pick') return $('#file-in').click();
      if (act === 'report-x') { S.report = null; renderData(); return; }
      if (b.dataset.prev) {
        const id = b.dataset.prev;
        if (S.preview && S.preview.id === id) { S.preview = null; renderData(); return; }
        S.preview = { id, data: null }; renderData();
        try { S.preview.data = await call('/api/table?table=' + encodeURIComponent(id)); } catch (err) { S.preview = null; oops(err); }
        if (route() === 'data') renderData();
        return;
      }
      if (b.dataset.exp) {
        try {
          const job = await followJob(await call('/api/table/export', { table: b.dataset.exp }));
          if (job.status !== 'done') throw new Error(job.error);
          toast('已导出 ' + job.result.file, { label: '定位文件', run: () => call('/api/table/reveal', {}).catch(oops) });
        } catch (err) { oops(err); }
        return;
      }
      if (b.dataset.del) {
        const t = S.app.tables.find((x) => x.id === b.dataset.del);
        if (!t) return;
        if (!(await sure('删除本地物理表 ' + t.id + '？', '将从本地 DuckDB 移除 ' + nf0.format(t.rows) + ' 行记录，源磁盘 Parquet 文件不受影响。', '确认删除'))) return;
        try {
          await call('/api/table/delete', { table: t.id });
          S.app = await call('/api/state'); S.preview = null;
          if (!hasOwnDaily()) S.cfg.sample = true;
          renderData(); toast('已删除表 ' + t.id);
        } catch (err) { oops(err); }
      }
    };
    c.onclick = handleDataClick;
    $('#page-head').onclick = handleDataClick;
    c.onchange = (e) => {
      const sel = e.target.closest('select[data-map-key]');
      if (sel) {
        S.pipe.mapping[sel.dataset.mapKey] = sel.value;
        validateOdsSource();
      }
    };
    c.onkeydown = (e) => {
      if (e.key === 'Enter' && e.target.id === 'ods-path') {
        e.preventDefault();
        inspectOdsSource(false);
      }
    };
    const drop = $('#drop');
    if (drop) {
      drop.ondragover = (e) => { e.preventDefault(); };
      drop.ondrop = (e) => { e.preventDefault(); const f = e.dataTransfer.files[0]; if (f) importSingleFile(f); };
    }
  }
  $('#file-in').addEventListener('change', (e) => { const f = e.target.files[0]; e.target.value = ''; if (f) importSingleFile(f); });
  ['dragover', 'drop'].forEach((ev) => window.addEventListener(ev, (e) => e.preventDefault()));

  // =========================================================================
  // 2. 策略工作台：显式摩擦主控栏 + 自定义 Python 策略 IDE + 必写契约规范面板
  // =========================================================================
  const PY_TOK = /(#[^\n]*)|('''[\s\S]*?'''|"""[\s\S]*?"""|'(?:[^'\\\n]|\\.)*'|"(?:[^"\\\n]|\\.)*")|\b(def|return|if|elif|else|for|while|in|not|and|or|is|None|True|False|import|from|as|lambda|class|try|except|finally|with|pass|break|continue|global|raise|yield)\b|\b(initialize|on_bar|handle_data|before_trading_start|after_trading_end|on_strategy_end|run_daily|run_weekly|run_monthly|order|order_target|order_value|order_target_value|attribute_history|history|get_\w+|set_\w+|record|log|context|g)\b/g;

  function highlightLine(line) {
    let out = '', at = 0;
    line.replace(PY_TOK, (m, c, s, k, f, pos) => {
      out += esc(line.slice(at, pos)) + '<span class="' + (c ? 'c' : s ? 's' : k ? 'k' : 'f') + '">' + esc(m) + '</span>';
      at = pos + m.length;
      return m;
    });
    return out + esc(line.slice(at));
  }

  async function ensureStrategyWorkspace() {
    if (!S.scripts) {
      S.scripts = await call('/api/scripts');
    }
    if (hasOwnDaily() && S.cfg.code === 'DEMOA' && S.pipe.materialized) {
      S.cfg.sample = false;
    } else if (!hasOwnDaily()) {
      S.cfg.sample = true;
    }
    const codesRes = await call('/api/codes?q=&sample=' + (S.cfg.sample ? 1 : 0));
    const tradables = codesRes.codes.filter((x) => x.kind !== 'index');
    const indices = codesRes.codes.filter((x) => x.kind === 'index');
    if (tradables.length) {
      const hit = tradables.find((x) => x.code === S.cfg.code) || tradables[0];
      S.cfg.code = hit.code;
      S.cfg.codeObj = hit;
      S.cfg.start = hit.first;
      S.cfg.end = hit.last;
    }
    if (indices.length && (!S.cfg.benchmark || (S.cfg.sample && S.cfg.benchmark === '000300.SH') || (!S.cfg.sample && S.cfg.benchmark === 'DEMOIDX'))) {
      S.cfg.benchmark = indices[0].code;
    }
    S._availCodes = tradables;
    S._availIndices = indices;

    if (!S.py && S.scripts.presets.length) {
      const p0 = S.scripts.presets[0];
      S.py = {
        id: p0.id,
        name: p0.name,
        title: p0.title,
        src: syncScriptSymbol(p0.src, S.cfg.code, S.cfg.benchmark),
        base: p0.src,
        isCustom: false,
        logs: [],
      };
      S.contract = await call('/api/py/contract', { src: S.py.src });
    }
  }

  function syncScriptSymbol(src, code, bench) {
    let out = src;
    if (code) out = out.replace(/^SYMBOL\s*=\s*['"][^'"]+['"]/m, "SYMBOL = '" + code + "'");
    if (bench && bench !== 'hold') out = out.replace(/set_benchmark\(\s*['"][^'"]+['"]\s*\)/, "set_benchmark('" + bench + "')");
    return out;
  }

  function renderMasterBar() {
    const C = S.cfg;
    const ownOk = hasOwnDaily();
    const isRunning = S.run && S.run.status === 'running';
    const benchOpts = [
      ...(S._availIndices || []).map((ix) => [ix.code, ix.name && ix.name !== ix.code ? (ix.code + ' (' + ix.name + ')') : ix.code]),
      ['hold', 'HOLD (标的买入持有)'],
    ];
    if (!benchOpts.some((b) => b[0] === C.benchmark)) {
      benchOpts.unshift([C.benchmark, C.benchmark]);
    }

    return '<section class="master-bar" aria-label="回测核心因子与摩擦参数主控栏">' +
      '<div class="mb-row">' +
        '<div class="ctrl"><span class="c-lbl">数据源 (DATA SOURCE)</span>' +
          '<div class="seg" role="group" aria-label="数据源切换">' +
            '<button type="button" data-mb-sample="0" aria-pressed="' + (!C.sample) + '"' + (ownOk ? '' : ' title="请先在数据管道绑定本地 ODS Parquet"') + '>本地 ODS/HFQ 库</button>' +
            '<button type="button" data-mb-sample="1" aria-pressed="' + (!!C.sample) + '">内置示例库</button>' +
          '</div>' +
        '</div>' +
        '<div class="ctrl"><label class="c-lbl" for="f-code">标的 / 主合约 (SYMBOL)</label>' +
          '<div class="combo">' +
            '<input type="text" id="f-code" autocomplete="off" spellcheck="false" value="' + esc(C.codeObj ? codeDisplay(C.codeObj) : C.code) + '" aria-label="选择回测标的">' +
            ic('chev') +
            '<ul id="code-l" role="listbox" hidden></ul>' +
          '</div>' +
        '</div>' +
        '<div class="ctrl"><span class="c-lbl">回测时间区间 (START ~ END)</span>' +
          '<div class="inline-pair">' +
            '<input type="date" id="mb-start" value="' + esc(C.start) + '" aria-label="开始日期">' +
            '<span class="faint">~</span>' +
            '<input type="date" id="mb-end" value="' + esc(C.end) + '" aria-label="结束日期">' +
            '<button class="btn sm ghost" type="button" data-mb-range="0">ALL</button>' +
            '<button class="btn sm ghost" type="button" data-mb-range="3">3Y</button>' +
            '<button class="btn sm ghost" type="button" data-mb-range="1">1Y</button>' +
          '</div>' +
        '</div>' +
        '<div class="ctrl"><label class="c-lbl" for="mb-period">K线周期 (BAR)</label>' +
          '<select id="mb-period">' +
            ['1d', '30m', '15m', '5m', '1m'].map((p) => '<option value="' + p + '"' + (C.period === p ? ' selected' : '') + '>' + p + '</option>').join('') +
          '</select>' +
        '</div>' +
        '<div class="ctrl"><span class="c-lbl">复权模式 (PRICE ADJ)</span>' +
          '<div class="seg" role="group" aria-label="复权模式">' +
            '<button type="button" data-mb-adj="hfq" aria-pressed="' + (C.adj_mode === 'hfq') + '">后复权 HFQ</button>' +
            '<button type="button" data-mb-adj="raw" aria-pressed="' + (C.adj_mode === 'raw') + '">原始价 Raw</button>' +
          '</div>' +
        '</div>' +
        '<div class="ctrl w-cap"><label class="c-lbl" for="mb-cash">初始资金 (CAPITAL ¥)</label>' +
          '<input type="number" id="mb-cash" min="1000" step="10000" value="' + C.cash + '">' +
        '</div>' +
      '</div>' +

      '<div class="mb-row">' +
        '<div class="ctrl"><label class="c-lbl" for="mb-exec">成交基准价 (EXEC)</label>' +
          '<select id="mb-exec">' +
            '<option value="next_open"' + (C.exec_mode === 'next_open' ? ' selected' : '') + '>次日开盘 (Next Open)</option>' +
            '<option value="same_close"' + (C.exec_mode === 'same_close' ? ' selected' : '') + '>当日收盘 (Same Close)</option>' +
          '</select>' +
        '</div>' +
        '<div class="ctrl"><label class="c-lbl" for="mb-slip">滑点摩擦 (SLIPPAGE)</label>' +
          '<div class="inline-pair">' +
            '<input type="number" id="mb-slip" min="0" max="200" step="0.5" value="' + C.slip_val + '" style="width:68px">' +
            '<select id="mb-slip-mode">' +
              '<option value="bps"' + (C.slip_mode === 'bps' ? ' selected' : '') + '>bps (基点)</option>' +
              '<option value="ticks"' + (C.slip_mode === 'ticks' ? ' selected' : '') + '>Ticks (跳)</option>' +
            '</select>' +
          '</div>' +
        '</div>' +
        '<div class="ctrl"><label class="c-lbl" for="mb-comm">佣金费率 (bps / 万)</label>' +
          '<input type="number" id="mb-comm" min="0" max="30" step="0.1" value="' + C.comm_bps + '" style="width:78px">' +
        '</div>' +
        '<div class="ctrl"><label class="c-lbl" for="mb-min-comm">最低佣金 (MIN ¥)</label>' +
          '<input type="number" id="mb-min-comm" min="0" max="50" step="1" value="' + C.min_comm + '" style="width:72px">' +
        '</div>' +
        '<div class="ctrl"><label class="c-lbl" for="mb-stamp">印花税率 (STAMP bps)</label>' +
          '<input type="number" id="mb-stamp" min="0" max="50" step="0.5" value="' + C.stamp_bps + '" style="width:78px">' +
        '</div>' +
        '<div class="ctrl"><label class="c-lbl" for="mb-bench">对比基准 (BENCHMARK)</label>' +
          '<select id="mb-bench">' +
            benchOpts.map((b) => '<option value="' + esc(b[0]) + '"' + (C.benchmark === b[0] ? ' selected' : '') + '>' + esc(b[1]) + '</option>').join('') +
          '</select>' +
        '</div>' +
        '<div class="ctrl"><span class="c-lbl">A 股制度约束 (EXCHANGE RULES)</span>' +
          '<div class="ctrl switches">' +
            '<label class="check"><input type="checkbox" id="mb-tplus"' + (C.t_plus ? ' checked' : '') + '> T+1 交收</label>' +
            '<label class="check"><input type="checkbox" id="mb-limit"' + (C.limit_check ? ' checked' : '') + '> 涨跌停限制</label>' +
          '</div>' +
        '</div>' +
        '<div class="mb-actions">' +
          (isRunning
            ? '<button class="btn lg" type="button" id="py-stop">' + ic('stop') + '终止运行</button>'
            : '<button class="btn primary lg" type="button" id="go" title="' + MOD + '+Enter">' + ic('play') + '运行回测</button>') +
        '</div>' +
      '</div>' +
    '</section>';
  }

  async function renderRules() {
    const modeSwitch =
      '<div class="seg" role="tablist" aria-label="策略开发模式">' +
        '<button type="button" role="tab" data-mode="py" aria-selected="' + (S.mode === 'py') + '">自定义 Python 策略 (IDE)</button>' +
        '<button type="button" role="tab" data-mode="fill" aria-selected="' + (S.mode === 'fill') + '">参数化因子模板 (10 套)</button>' +
      '</div>';

    setHead(
      '策略研发与回测主控工作台',
      '显式双边摩擦建模 · 标准策略代码契约 · 进程级沙箱防未来函数执行',
      modeSwitch +
      (S.mode === 'py'
        ? '<button class="btn' + (S.showSpec ? ' primary' : '') + '" type="button" id="toggle-spec">' + ic('book') + '接口规范 (API Spec)</button>'
        : '')
    );

    if (!S.scripts) {
      $('#content').innerHTML = '<div class="panel cmp-empty"><p class="small muted">正在初始化策略工作区与合约字典…</p></div>';
      try {
        await ensureStrategyWorkspace();
      } catch (e) {
        $('#content').innerHTML = '<div class="panel cmp-empty"><div class="err">' + ic('alert') + '<span>' + esc(e.message) + '</span></div></div>';
        return;
      }
      if (route() !== 'rules') return;
    }

    if (S.mode === 'fill') {
      renderTemplateMode();
    } else {
      renderPythonIdeMode();
    }
    bindMasterBarEvents();
  }

  function renderPythonIdeMode() {
    const D = S.py;
    const CT = S.contract || { ok: true, hooks: {}, tagged_orders: 0, untagged_orders: 0, issues: [] };
    const spec = S.scripts.spec;

    const presetItems = S.scripts.presets.map((p) =>
      '<li><button type="button" class="script-item" data-preset="' + esc(p.id) + '"' + (D.id === p.id ? ' aria-current="true"' : '') + '>' +
        '<span class="s-name">' + esc(p.name) + '</span>' +
        '<span class="s-sub">' + esc(p.title) + '</span>' +
      '</button></li>'
    ).join('');

    const customItems = S.scripts.custom.length
      ? S.scripts.custom.map((cs) =>
          '<li><button type="button" class="script-item" data-custom="' + esc(cs.name) + '"' + (D.id === cs.id ? ' aria-current="true"' : '') + '>' +
            '<span class="s-name">' + esc(cs.name) + '</span>' +
            '<span class="s-sub">' + esc(cs.title) + ' · ' + esc(cs.updated_at.slice(5, 16).replace('T', ' ')) + '</span>' +
          '</button></li>'
        ).join('')
      : '<li style="padding:4px 8px;font-size:11px;color:var(--text-3)">尚无自建保存脚本</li>';

    const contractBadge = CT.ok
      ? '<span class="tag ok" id="contract-badge">' + ic('check') + '契约通过 · initialize + ' + (CT.hooks.on_bar ? 'on_bar' : 'schedule') + ' · 归因标签 ' + CT.tagged_orders + ' 处</span>'
      : '<span class="tag fail" id="contract-badge">' + ic('alert') + '契约未就绪 (' + CT.issues.filter((x) => !x.warn).length + ' 项错误)</span>';

    const specHtml = !S.showSpec ? '' :
      '<aside class="panel spec-pane" aria-label="策略代码架构与必写模块规范">' +
        '<div class="panel-h"><h2>接口规范 (API Spec)</h2><span class="grow"></span><span class="tag blue">Contract v2.0</span></div>' +
        '<div class="spec-scroll">' +
          '<div class="spec-block">' +
            '<h3><span>1. 必写生命周期模块 (Required Hooks)</span><span class="tag fail">MUST</span></h3>' +
            spec.required_hooks.map((h) =>
              '<div class="hook-card">' +
                '<code class="sig">' + esc(h.signature) + '</code>' +
                '<p>' + esc(h.duty) + '</p>' +
                '<div class="meta-kv"><b>时点：</b>' + esc(h.phase) + ' · <b>入参：</b>' + esc(h.params) + '</div>' +
              '</div>'
            ).join('') +
          '</div>' +

          '<div class="spec-block">' +
            '<h3><span>2. 下单与买卖原因标签契约 (Attribution)</span><button class="btn sm" type="button" id="insert-order-snip">+ 插入范例</button></h3>' +
            spec.order_api.map((o) =>
              '<div class="hook-card"><code class="sig">' + esc(o.signature) + '</code><p>' + esc(o.duty) + '</p></div>'
            ).join('') +
            '<div class="hook-card">' +
              '<p><b>tag</b> (<code>str</code>)：归因分类聚合短标签（如 <code>唐奇安通道突破</code> / <code>ATR动态止损</code>）</p>' +
              '<p><b>reason</b> (<code>str</code>)：K 线 B/S 悬浮框与逐笔交割单展示的具体触发条件</p>' +
            '</div>' +
            '<div class="code-snip">' + esc(spec.attribution_contract.example) + '</div>' +
          '</div>' +

          '<div class="spec-block">' +
            '<h3><span>3. 时点隔离行情与指标叠加 (Data APIs)</span><span class="tag ok">NO-LOOKAHEAD</span></h3>' +
            spec.data_api.map((d) =>
              '<div class="hook-card"><code class="sig">' + esc(d.signature) + '</code><p>' + esc(d.duty) + '</p></div>'
            ).join('') +
          '</div>' +
        '</div>' +
      '</aside>';

    $('#content').innerHTML =
      renderMasterBar() +
      '<div class="ide-grid' + (S.showSpec ? '' : ' no-spec') + '">' +
        '<aside class="panel script-list-pane" aria-label="策略脚本工作区">' +
          '<div class="panel-h"><h2 class="grow">策略脚本库</h2><button class="btn sm primary" type="button" id="py-new">' + ic('plus') + '新建</button></div>' +
          '<div class="script-sec-lbl">标准架构示范策略</div>' +
          '<ul class="script-ul">' + presetItems + '</ul>' +
          '<div class="script-sec-lbl">工作区自定义脚本 (.py)</div>' +
          '<ul class="script-ul">' + customItems + '</ul>' +
          '<div style="margin-top:auto;padding:8px;border-top:1px solid var(--border);display:flex;gap:6px">' +
            '<button class="btn sm" style="flex:1" type="button" id="py-import-disk">' + ic('upload') + '导入 .py</button>' +
            '<button class="btn sm" style="flex:1" type="button" id="py-export-disk">' + ic('download') + '导出 .py</button>' +
          '</div>' +
        '</aside>' +

        '<section class="panel ed-pane" aria-label="Python 策略代码编辑器">' +
          '<div class="ed-toolbar">' +
            '<input type="text" id="script-fname" class="script-fname" value="' + esc(D.name) + '" aria-label="脚本文件名" spellcheck="false">' +
            contractBadge +
            '<span class="grow"></span>' +
            '<button class="btn sm" type="button" id="py-validate-btn">' + ic('check') + '校验契约</button>' +
            '<button class="btn sm" type="button" id="py-save-ws" title="' + MOD + '+S">' + ic('save') + '保存脚本</button>' +
            (D.isCustom ? '<button class="btn sm ghost" type="button" id="py-del-ws" aria-label="删除当前自定义脚本">' + ic('trash') + '</button>' : '') +
          '</div>' +
          '<div class="ed-scroll" id="ed-scroll">' +
            '<div class="ed-body">' +
              '<div class="gutter" id="gutter" aria-hidden="true"></div>' +
              '<div class="ed-code"><pre id="paint" aria-hidden="true"></pre>' +
                '<textarea id="code" name="code" wrap="off" spellcheck="false" autocapitalize="off" autocomplete="off" autocorrect="off" aria-label="Python 策略源码"></textarea>' +
              '</div>' +
            '</div>' +
          '</div>' +
          '<div id="issues-box"></div>' +
          '<div class="log-strip">' +
            '<div class="log-strip-h">' +
              '<span id="run-progress-txt">' + (S.run && S.run.status === 'running' ? ('回测执行中：' + (S.run.day || '加载面板…')) : '执行控制台 (Console & Diagnostics)') + '</span>' +
              '<span class="mono">Tab 缩进 · ' + MOD + '+Enter 运行</span>' +
            '</div>' +
            '<div class="log-b" id="logs" role="log" aria-label="策略运行日志"></div>' +
          '</div>' +
        '</section>' +

        specHtml +
      '</div>';

    $('#code').value = D.src;
    paintEditor();
    renderContractIssues();
    renderConsoleLogs();
    bindPythonEditorEvents();
  }

  function paintEditor() {
    const D = S.py;
    if (!D || !$('#paint')) return;
    const issues = (S.contract && S.contract.issues) || [];
    const badLines = new Set(issues.filter((x) => !x.warn).map((x) => x.line));
    const lines = D.src.split('\n');
    $('#paint').innerHTML = lines.map((l, i) => '<div' + (badLines.has(i + 1) ? ' class="bad"' : '') + '>' + (highlightLine(l) || ' ') + '</div>').join('');
    $('#gutter').innerHTML = lines.map((_, i) => '<div' + (badLines.has(i + 1) ? ' class="bad"' : '') + '>' + (i + 1) + '</div>').join('');
  }

  function renderContractIssues() {
    const box = $('#issues-box');
    if (!box) return;
    const issues = (S.contract && S.contract.issues) || [];
    if (!issues.length) {
      box.innerHTML = '';
      return;
    }
    box.innerHTML = '<div class="issues-bar"><ul>' +
      issues.map((x) =>
        '<li class="' + (x.warn ? 'muted' : 'pos') + '">' +
          ic(x.warn ? 'info' : 'alert') +
          (x.line ? '<button type="button" class="btn link xs mono" data-goto-line="' + x.line + '">L' + x.line + '</button>' : '') +
          '<span>' + esc(x.text) + '</span>' +
        '</li>'
      ).join('') +
      '</ul></div>';
  }

  function renderConsoleLogs() {
    const box = $('#logs');
    if (!box || !S.py) return;
    const logs = S.py.logs || [];
    if (!logs.length) {
      box.innerHTML = '<div class="faint"><span>[READY]</span><span>沙箱就绪。点击右上角「运行回测」启动逐日无未来函数撮合。</span></div>';
      return;
    }
    box.innerHTML = logs.slice(-200).map((x) =>
      '<div class="' + esc(x.level || 'info') + '"><span class="faint">' + esc(x.day || '') + '</span><span>' + esc(x.text) + '</span></div>'
    ).join('');
    box.scrollTop = box.scrollHeight;
  }

  function jumpToEditorLine(lineNo) {
    const ta = $('#code');
    if (!ta) return;
    const ls = ta.value.split('\n');
    const offset = ls.slice(0, lineNo - 1).join('\n').length + (lineNo > 1 ? 1 : 0);
    ta.focus({ preventScroll: true });
    ta.setSelectionRange(offset, offset + (ls[lineNo - 1] || '').length);
    const sc = $('#ed-scroll');
    if (sc) sc.scrollTop = Math.max(0, (lineNo - 1) * 19 - sc.clientHeight / 2);
  }

  let _contractTimer = null;
  function scheduleContractCheck() {
    clearTimeout(_contractTimer);
    _contractTimer = setTimeout(async () => {
      if (!S.py) return;
      const snap = S.py.src;
      try {
        const res = await call('/api/py/contract', { src: snap });
        if (S.py && S.py.src === snap) {
          S.contract = res;
          paintEditor();
          renderContractIssues();
          const badge = $('#contract-badge');
          if (badge) {
            badge.className = 'tag ' + (res.ok ? 'ok' : 'fail');
            badge.innerHTML = res.ok
              ? (ic('check') + '契约通过 · initialize + ' + (res.hooks.on_bar ? 'on_bar' : 'schedule') + ' · 归因标签 ' + res.tagged_orders + ' 处')
              : (ic('alert') + '契约未就绪 (' + res.issues.filter((x) => !x.warn).length + ' 项错误)');
          }
        }
      } catch (e) {}
    }, 320);
  }

  function bindPythonEditorEvents() {
    const ta = $('#code');
    if (!ta) return;
    let escTab = false;
    ta.oninput = () => {
      S.py.src = ta.value;
      paintEditor();
      scheduleContractCheck();
    };
    ta.onkeydown = (e) => {
      if (e.key === 'Escape') { escTab = true; return; }
      if (e.key === 'Tab' && !escTab && !e.metaKey && !e.ctrlKey) {
        e.preventDefault();
        document.execCommand('insertText', false, '    ');
        return;
      }
      if (e.key === 'Enter' && !e.metaKey && !e.ctrlKey && !e.isComposing) {
        const before = ta.value.slice(ta.value.lastIndexOf('\n', ta.selectionStart - 1) + 1, ta.selectionStart);
        const indent = (/^ */.exec(before) || [''])[0] + (/:\s*(#.*)?$/.test(before) ? '    ' : '');
        e.preventDefault();
        document.execCommand('insertText', false, '\n' + indent);
      }
      if (e.key !== 'Shift') escTab = false;
    };
  }

  function renderTemplateMode() {
    const tplsHtml = Object.keys(TPL).map((k) =>
      '<button type="button" class="tpl-card" role="radio" aria-checked="' + (S.tpl === k) + '" data-tpl="' + k + '">' +
        '<b><span>' + esc(TPL[k]) + '</span>' + (S.tpl === k ? ic('check') : '') + '</b>' +
        '<span>' + esc(TPL_SPEC[k]) + '</span>' +
      '</button>'
    ).join('');

    const pMeta = PARAM_META[S.tpl] || [];
    const curP = S.tplParams[S.tpl] || {};
    const fieldsHtml = pMeta.length
      ? pMeta.map((m) =>
          '<div class="ctrl"><label class="c-lbl" for="tp-' + m[0] + '">' + esc(m[1]) + ' [' + m[2] + '~' + m[3] + ']</label>' +
          '<input type="number" id="tp-' + m[0] + '" data-tp="' + m[0] + '" min="' + m[2] + '" max="' + m[3] + '" step="1" value="' + curP[m[0]] + '"></div>'
        ).join('')
      : '<span class="xs muted">基准买入持有策略无额外可调因子参数</span>';

    const isFut = S.cfg.codeObj && S.cfg.codeObj.kind === 'future';
    const dirHtml = isFut && S.tpl === 'ma_cross'
      ? '<div class="ctrl"><span class="c-lbl">多空方向</span><div class="seg">' +
          '<button type="button" data-dir="long" aria-pressed="' + (S.cfg.direction === 'long') + '">LONG 做多</button>' +
          '<button type="button" data-dir="short" aria-pressed="' + (S.cfg.direction === 'short') + '">SHORT 做空</button>' +
        '</div></div>'
      : '';

    $('#content').innerHTML =
      renderMasterBar() +
      '<section class="panel">' +
        '<div class="panel-h"><h2 class="grow">内置因子策略矩阵</h2><button class="btn sm" type="button" id="tpl-to-py">' + ic('code') + '转写为标准 Python 策略脚本</button></div>' +
        '<div class="panel-b"><div class="tpl-grid" role="radiogroup" aria-label="参数化策略模板">' + tplsHtml + '</div></div>' +
        '<div class="panel-b" style="border-top:1px solid var(--border)"><div class="param-form">' + fieldsHtml + dirHtml + '</div></div>' +
      '</section>';
  }

  function bindMasterBarEvents() {
    const head = $('#page-head');
    head.onclick = (e) => {
      const mb = e.target.closest('[data-mode]');
      if (mb && mb.dataset.mode !== S.mode) {
        S.mode = mb.dataset.mode;
        renderRules();
        return;
      }
      if (e.target.closest('#toggle-spec')) {
        S.showSpec = !S.showSpec;
        renderRules();
      }
    };

    // 标的下拉检索框
    const codeIn = $('#f-code'), codeUl = $('#code-l');
    if (codeIn && codeUl) {
      const showList = async (kw) => {
        try {
          const res = await call('/api/codes?q=' + encodeURIComponent(kw) + '&sample=' + (S.cfg.sample ? 1 : 0));
          const list = res.codes.filter((x) => x.kind !== 'index');
          S._availCodes = list;
          codeUl.innerHTML = list.length
            ? list.map((x, idx) =>
                '<li role="option" data-cidx="' + idx + '"><span class="mono">' + esc(codeDisplay(x)) + '</span><span class="xs faint">' + esc(KINDS[x.kind] || x.kind) + '</span></li>'
              ).join('')
            : '<li class="note">无匹配标的</li>';
          codeUl.hidden = false;
        } catch (err) {}
      };
      codeIn.onfocus = () => { codeIn.select(); showList(''); };
      codeIn.oninput = () => showList(codeIn.value.trim());
      codeIn.onblur = () => {
        setTimeout(() => {
          codeUl.hidden = true;
          codeIn.value = S.cfg.codeObj ? codeDisplay(S.cfg.codeObj) : S.cfg.code;
        }, 160);
      };
      codeUl.onmousedown = (e) => {
        e.preventDefault();
        const li = e.target.closest('[data-cidx]');
        if (!li) return;
        const picked = (S._availCodes || [])[+li.dataset.cidx];
        if (!picked) return;
        S.cfg.code = picked.code;
        S.cfg.codeObj = picked;
        S.cfg.start = picked.first;
        S.cfg.end = picked.last;
        if (picked.kind === 'future') S.cfg.cash = 2000000;
        if (S.py) {
          S.py.src = syncScriptSymbol(S.py.src, picked.code, S.cfg.benchmark);
        }
        codeUl.hidden = true;
        renderRules();
      };
    }

    const c = $('#content');
    c.oninput = (e) => {
      const t = e.target;
      if (t.id === 'mb-start') S.cfg.start = t.value;
      else if (t.id === 'mb-end') S.cfg.end = t.value;
      else if (t.id === 'mb-period') S.cfg.period = t.value;
      else if (t.id === 'mb-cash') S.cfg.cash = +t.value;
      else if (t.id === 'mb-exec') S.cfg.exec_mode = t.value;
      else if (t.id === 'mb-slip') S.cfg.slip_val = +t.value;
      else if (t.id === 'mb-slip-mode') S.cfg.slip_mode = t.value;
      else if (t.id === 'mb-comm') S.cfg.comm_bps = +t.value;
      else if (t.id === 'mb-min-comm') S.cfg.min_comm = +t.value;
      else if (t.id === 'mb-stamp') S.cfg.stamp_bps = +t.value;
      else if (t.id === 'mb-bench') {
        S.cfg.benchmark = t.value;
        if (S.py && t.value !== 'hold') {
          S.py.src = syncScriptSymbol(S.py.src, null, t.value);
          if ($('#code')) { $('#code').value = S.py.src; paintEditor(); }
        }
      }
      else if (t.id === 'mb-tplus') S.cfg.t_plus = t.checked;
      else if (t.id === 'mb-limit') S.cfg.limit_check = t.checked;
      else if (t.id === 'script-fname' && S.py) S.py.name = t.value;
      else if (t.dataset.tp) S.tplParams[S.tpl][t.dataset.tp] = +t.value;
    };

    c.onclick = async (e) => {
      const b = e.target.closest('button');
      if (!b) return;
      const d = b.dataset;

      if (d.mbSample !== undefined) {
        const wantSample = d.mbSample === '1';
        if (!wantSample && !hasOwnDaily()) {
          toast('本地 DuckDB 尚无行情表，请先在数据管道入库 ODS Parquet', { label: '去绑定', run: () => { location.hash = '#/data'; } });
          return;
        }
        S.cfg.sample = wantSample;
        S.scripts = null;
        await ensureStrategyWorkspace();
        if (S.py) {
          S.py.src = syncScriptSymbol(S.py.src, S.cfg.code, S.cfg.benchmark);
          S.contract = await call('/api/py/contract', { src: S.py.src });
        }
        renderRules();
        return;
      }
      if (d.mbAdj) { S.cfg.adj_mode = d.mbAdj; renderRules(); return; }
      if (d.mbRange !== undefined) {
        const hi = (S.cfg.codeObj && S.cfg.codeObj.last) || S.cfg.end;
        const lo = (S.cfg.codeObj && S.cfg.codeObj.first) || S.cfg.start;
        const yrs = +d.mbRange;
        S.cfg.end = hi;
        if (!yrs) S.cfg.start = lo;
        else {
          const cand = (+hi.slice(0, 4) - yrs) + (hi.slice(4) === '-02-29' ? '-02-28' : hi.slice(4));
          S.cfg.start = cand < lo ? lo : cand;
        }
        renderRules();
        return;
      }
      if (d.tpl) { S.tpl = d.tpl; renderRules(); return; }
      if (d.dir) { S.cfg.direction = d.dir; renderRules(); return; }
      if (d.gotoLine) { jumpToEditorLine(+d.gotoLine); return; }

      if (d.preset) {
        const p = S.scripts.presets.find((x) => x.id === d.preset);
        if (!p) return;
        S.py = { id: p.id, name: p.name, title: p.title, src: syncScriptSymbol(p.src, S.cfg.code, S.cfg.benchmark), base: p.src, isCustom: false, logs: [] };
        S.contract = await call('/api/py/contract', { src: S.py.src });
        renderRules();
        return;
      }
      if (d.custom) {
        const cs = S.scripts.custom.find((x) => x.name === d.custom);
        if (!cs) return;
        S.py = { id: cs.id, name: cs.name, title: cs.title, src: cs.src, base: cs.src, isCustom: true, logs: [] };
        S.contract = await call('/api/py/contract', { src: S.py.src });
        renderRules();
        return;
      }
      if (b.id === 'py-new') {
        const idx = (S.scripts.custom.length || 0) + 1;
        const src = syncScriptSymbol(S.scripts.skeleton, S.cfg.code, S.cfg.benchmark);
        S.py = { id: 'new_' + idx, name: 'custom_alpha_' + idx + '.py', title: '自定义策略 #' + idx, src, base: src, isCustom: false, logs: [] };
        S.contract = await call('/api/py/contract', { src });
        renderRules();
        return;
      }
      if (b.id === 'py-validate-btn') {
        S.contract = await call('/api/py/contract', { src: S.py.src });
        paintEditor(); renderContractIssues(); renderRules();
        toast(S.contract.ok ? '策略契约校验绿灯通过' : '发现必写契约缺失，请按提示修复');
        return;
      }
      if (b.id === 'py-save-ws') {
        await saveWorkspaceScript();
        return;
      }
      if (b.id === 'py-del-ws' && S.py && S.py.isCustom) {
        if (!(await sure('删除脚本 ' + S.py.name + '？', '将从本地策略工作区移除该 .py 文件。', '删除'))) return;
        await call('/api/scripts/delete', { name: S.py.name });
        S.scripts = await call('/api/scripts');
        const p0 = S.scripts.presets[0];
        S.py = { id: p0.id, name: p0.name, title: p0.title, src: syncScriptSymbol(p0.src, S.cfg.code, S.cfg.benchmark), base: p0.src, isCustom: false, logs: [] };
        S.contract = await call('/api/py/contract', { src: S.py.src });
        renderRules();
        toast('已删除脚本');
        return;
      }
      if (b.id === 'py-import-disk') { $('#py-in').click(); return; }
      if (b.id === 'py-export-disk' && S.py) {
        const a = document.createElement('a');
        a.href = URL.createObjectURL(new Blob([S.py.src], { type: 'text/x-python' }));
        a.download = S.py.name.endsWith('.py') ? S.py.name : (S.py.name + '.py');
        a.click();
        setTimeout(() => URL.revokeObjectURL(a.href), 1000);
        return;
      }
      if (b.id === 'insert-order-snip' && $('#code')) {
        const snip = "\n    order_target_value(g.symbol, context.portfolio.available_cash * 0.95, tag='信号突破买入', reason='满足策略量化入场条件')\n";
        const ta = $('#code');
        ta.focus();
        document.execCommand('insertText', false, snip);
        return;
      }
      if (b.id === 'tpl-to-py') {
        try {
          const params = Object.assign({}, S.tplParams[S.tpl]);
          const res = await call('/api/to-code', { template: S.tpl, params, code: S.cfg.code });
          S.py = { id: 'gen_' + S.tpl, name: S.tpl + '_' + S.cfg.code.toLowerCase().replace('.', '_') + '.py', title: TPL[S.tpl], src: res.src, base: res.src, isCustom: false, logs: [] };
          S.contract = await call('/api/py/contract', { src: res.src });
          S.mode = 'py';
          renderRules();
          toast('已转写为 Python 策略源码');
        } catch (err) { oops(err); }
        return;
      }
      if (b.id === 'go') {
        if (S.mode === 'py') await executePythonBacktest(b);
        else await executeTemplateBacktest(b);
        return;
      }
      if (b.id === 'py-stop' && S.run) {
        call('/api/py/stop', { id: S.run.id }).catch(oops);
      }
    };
  }

  async function saveWorkspaceScript() {
    if (!S.py) return;
    try {
      const saved = await call('/api/scripts/save', {
        name: S.py.name,
        title: S.py.title || S.py.name.replace(/\.py$/, ''),
        src: S.py.src,
      });
      S.scripts = await call('/api/scripts');
      S.py.id = saved.script.id;
      S.py.name = saved.script.name;
      S.py.isCustom = true;
      S.contract = saved.contract;
      renderRules();
      toast('已保存至策略工作区：' + saved.script.name);
    } catch (e) {
      oops(e);
    }
  }

  $('#py-in').addEventListener('change', async (e) => {
    const f = e.target.files[0]; e.target.value = '';
    if (!f) return;
    const text = (await f.text()).replace(/^\ufeff/, '').replace(/\r\n?/g, '\n');
    S.py = { id: 'disk_' + f.name, name: f.name, title: f.name.replace(/\.py$/, ''), src: text, base: text, isCustom: false, logs: [] };
    S.contract = await call('/api/py/contract', { src: text });
    S.mode = 'py';
    if (route() === 'rules') renderRules(); else location.hash = '#/rules';
    toast('已载入脚本 ' + f.name);
  });

  async function executeTemplateBacktest(btn) {
    const C = S.cfg;
    const params = Object.assign({}, S.tplParams[S.tpl]);
    if (S.tpl === 'ma_cross' && C.codeObj && C.codeObj.kind === 'future') {
      params.direction = C.direction;
    }
    btn.disabled = true;
    btn.innerHTML = ic('refresh', 'spin') + '撮合中…';
    try {
      const payload = {
        template: S.tpl,
        params,
        code: C.code,
        sample: C.sample,
        cash: C.cash,
        start: C.start,
        end: C.end,
        period: C.period,
        adj_mode: C.adj_mode,
        exec_mode: C.exec_mode,
        slip_mode: C.slip_mode,
        costs: {
          commission_rate: C.comm_bps / 10000,
          min_commission: C.min_comm,
          slippage: C.slip_val,
        },
        stamp_rate: C.stamp_bps / 10000,
        t_plus: C.t_plus,
        limit_check: C.limit_check,
        benchmark: C.benchmark,
      };
      const out = await call('/api/backtest', payload);
      openBacktestResult(out);
    } catch (e) {
      btn.disabled = false;
      btn.innerHTML = ic('play') + '运行回测';
      oops(e);
    }
  }

  async function executePythonBacktest(btn) {
    const C = S.cfg, D = S.py;
    if (!D) return;
    if (C.period !== '1d') {
      toast('Python 多标的脚本当前按 1d 日频面板撮合；分钟周期可在参数化因子模式运行');
    }
    btn.disabled = true;
    btn.innerHTML = ic('refresh', 'spin') + '校验契约…';
    try {
      const ct = await call('/api/py/contract', { src: D.src });
      S.contract = ct;
      if (!ct.ok) {
        btn.disabled = false;
        btn.innerHTML = ic('play') + '运行回测';
        paintEditor(); renderContractIssues();
        const firstErr = ct.issues.find((x) => !x.warn);
        if (firstErr && firstErr.line) jumpToEditorLine(firstErr.line);
        toast('策略契约校验未通过：' + (firstErr ? firstErr.text : '请检查必写函数'));
        return;
      }
      if (S.run && S.run.health === 'running') {
        await call('/api/py/stop', { id: S.run.id }).catch(() => {});
      }
      const res = await call('/api/py/run', {
        src: D.src,
        title: D.title || D.name,
        start: C.start,
        end: C.end,
        cash: C.cash,
        sample: C.sample,
        adj_mode: C.adj_mode,
        slip_mode: C.slip_mode,
        costs: {
          commission_rate: C.comm_bps / 10000,
          min_commission: C.min_comm,
          slippage: C.slip_val,
        },
        stamp_rate: C.stamp_bps / 10000,
        t_plus: C.t_plus,
        limit_check: C.limit_check,
        benchmark: C.benchmark,
      });
      D.logs = [];
      S.run = { id: res.id, status: 'running', done: 0, total: 0, day: '', seen: 0, health: null };
      renderRules();
      pollPythonJob(S.run, D);
    } catch (e) {
      btn.disabled = false;
      btn.innerHTML = ic('play') + '运行回测';
      if (e.data && e.data.issues) {
        S.contract = { ok: false, hooks: {}, tagged_orders: 0, untagged_orders: 0, issues: e.data.issues };
        paintEditor(); renderContractIssues();
      }
      oops(e);
    }
  }

  async function pollPythonJob(R, D) {
    while (true) {
      await new Promise((ok) => setTimeout(ok, 240));
      let j;
      try {
        j = await call('/api/py/job?id=' + R.id + '&after=' + R.seen);
      } catch (e) {
        R.status = 'error';
        if (route() === 'rules') renderRules();
        oops(e);
        return;
      }
      R.seen += j.logs.length;
      D.logs.push(...j.logs);
      Object.assign(R, { status: j.status, done: j.done, total: j.total, day: j.day, health: j.health });
      renderNav();

      if (j.status === 'running') {
        const pt = $('#run-progress-txt');
        if (pt) {
          const p = R.total ? Math.floor((R.done / R.total) * 100) : 0;
          pt.textContent = '回测执行中 ' + p + '% · ' + (R.day || '预热面板…');
        }
        if (j.logs.length) renderConsoleLogs();
        continue;
      }

      if (j.status === 'error') {
        const er = j.error || { line: 0, text: '脚本运行异常' };
        S.contract = { ok: false, hooks: {}, tagged_orders: 0, untagged_orders: 0, issues: [{ line: er.line, text: er.text, warn: false }] };
        D.logs.push({ day: R.day || '', level: 'error', text: (er.line ? 'L' + er.line + ': ' : '') + er.text });
        if (route() === 'rules') {
          renderRules();
          if (er.line) jumpToEditorLine(er.line);
        }
        toast('策略运行中断：' + er.text);
        return;
      }

      if (j.status === 'stopped') {
        toast('已手动终止回测进程');
        if (route() === 'rules') renderRules();
        return;
      }

      if (j.result && !R.openedResult) {
        R.openedResult = true;
        try {
          const out = await call('/api/py/result?id=' + j.result);
          out._hcRunning = j.health === 'running';
          openBacktestResult(out);
        } catch (e) { oops(e); return; }
      }

      if (j.health === 'running') continue;
      if (j.health === 'done' && S.result && j.result === S.result.id) {
        try {
          const refreshed = await call('/api/py/result?id=' + j.result);
          S.result.health = refreshed.health;
          S.result._hcRunning = false;
          if (route() === 'results' && S.ledgerTab === 'health') renderResults();
        } catch (e) {}
      }
      return;
    }
  }

  function openBacktestResult(X) {
    S.result = X;
    S.activeCode = X.primary_code || X.rule.code || (Object.keys(X.names || {})[0] || '');
    S.codeBarsCache = {};
    if (S.activeCode && X.bars && X.bars.length) {
      S.codeBarsCache[S.activeCode] = { bars: X.bars, raw_bars: X.raw_bars || X.bars, factors: X.factors || [] };
    }
    S.win = null;
    S.selMarkerId = null;
    S.selTripId = null;
    S.ledgerTag = '';
    S.ledgerFilter = 'all';
    if (route() === 'results') {
      renderResults();
      $('#content').scrollTop = 0;
    } else {
      location.hash = '#/results';
    }
  }

  // =========================================================================
  // 3. 回测终端：14 项量化指标 + K线 B/S 买卖点 + 净值/回撤联动 + 买卖归因 + 交割单
  // =========================================================================
  function getActiveSeries(X) {
    const code = S.activeCode || X.primary_code || X.rule.code;
    const cached = S.codeBarsCache[code] || { bars: X.bars || [], raw_bars: X.raw_bars || X.bars || [], factors: X.factors || [] };
    const trades = X.rule.template === 'python' && code
      ? X.trades.filter((t) => t.code === code)
      : X.trades;
    return { code, bars: cached.bars, raw_bars: cached.raw_bars, factors: cached.factors, trades };
  }

  function buildMarkers(X) {
    const ser = getActiveSeries(X);
    return ser.trades
      .map((t, idx) => Object.assign({ mid: 'mk_' + idx, _idx: idx }, t))
      .filter((t) => t.status === 'filled' || t.status === 'rejected' || t.status === 'delisted');
  }

  function ensureChartWindow(X, M) {
    const total = X.dates.length;
    if (!S.win) {
      const span = Math.min(total, 120);
      const firstFill = M.find((m) => m.status === 'filled') || M[0];
      S.selMarkerId = firstFill ? firstFill.mid : null;
      const center = firstFill ? firstFill.i : Math.max(0, total - Math.floor(span / 2));
      const a = Math.max(0, Math.min(center - Math.floor(span / 3), total - span));
      S.win = { span, a, b: Math.min(total - 1, a + span - 1) };
    }
  }

  function renderQuantMetricsMatrix(X) {
    const q = X.quant_metrics || {};
    const s = X.sum;
    const cells = [
      ['NET RETURN · 净收益', pct(q.net_return != null ? q.net_return : s.ret, true), '期末 ¥' + nf0.format(Math.round(s.final)), signCls(s.ret)],
      ['CAGR · 年化收益', pct(q.cagr != null ? q.cagr : s.annual, true), X.rule.start + ' ~ ' + X.rule.end, signCls(s.annual)],
      ['ALPHA · 年化超额', pct(q.alpha, true), X.bench ? ('vs ' + X.bench.name) : 'vs 买入持有基准', signCls(q.alpha)],
      ['BETA · 基准弹性', q.beta != null ? nf2.format(q.beta) : '1.00', '基准收益 ' + pct(X.bench ? X.bench.ret : (X.hold && X.hold.ret), true, 1), ''],
      ['SHARPE · 夏普比率', q.sharpe != null ? nf2.format(q.sharpe) : '—', '风险调整后超额比', signCls(q.sharpe)],
      ['SORTINO · 索提诺', q.sortino != null ? nf2.format(q.sortino) : '—', '下行波动惩罚比', signCls(q.sortino)],
      ['CALMAR · 卡玛比率', q.calmar != null ? nf2.format(q.calmar) : '—', 'CAGR ÷ MaxDD', signCls(q.calmar)],
      ['MAX DD · 最大回撤', pct(-(q.max_dd != null ? q.max_dd : s.dd), false), s.dd_from != null && X.dates[s.dd_from] ? (X.dates[s.dd_from].slice(2, 10) + '→' + X.dates[s.dd_to].slice(2, 10)) : '无回撤', 'neg'],
      ['WIN RATE · 回合胜率', pct(q.win_rate, false, 1), (X.round_trips ? X.round_trips.length : s.trips) + ' 笔完结/盯市回合', ''],
      ['PAYOFF · 平均盈亏比', q.payoff_ratio != null ? nf2.format(q.payoff_ratio) : '—', '均盈 ÷ 均亏', ''],
      ['PROFIT FACTOR · 获利因子', q.profit_factor != null ? nf2.format(q.profit_factor) : '—', '总毛利 ÷ 总毛损', ''],
      ['TURNOVER · 年化换手', q.turnover != null ? nf2.format(q.turnover) + 'x' : '—', '成交 ' + s.trades + ' 笔委托', ''],
      ['EXPOSURE / CASH · 暴露', pct(q.exposure, false, 0) + ' / ' + pct(q.cash_ratio, false, 0), '持仓暴露率 / 空仓率', ''],
      ['FRICTION DRAG · 摩擦损耗', pct(q.friction_drag, false, 2), '税费 ¥' + nf0.format(s.fees) + ' + 滑点 ¥' + nf0.format(s.slip), ''],
    ];

    return '<section class="qm-grid" aria-label="14项核心量化绩效指标矩阵">' +
      cells.map((c) =>
        '<div class="qm-cell">' +
          '<div class="qm-lbl">' + esc(c[0]) + '</div>' +
          '<div class="qm-val num ' + c[3] + '">' + esc(c[1]) + '</div>' +
          '<div class="qm-sub num">' + esc(c[2]) + '</div>' +
        '</div>'
      ).join('') +
    '</section>';
  }

  function renderChartTerminal(X) {
    const ser = getActiveSeries(X);
    const M = buildMarkers(X);
    ensureChartWindow(X, M);

    const D = X.dates;
    const { a, b, span } = S.win;
    const sliceDates = D.slice(a, b + 1);
    const sliceBars = (ser.bars || []).slice(a, b + 1);
    const visM = M.filter((m) => m.i >= a && m.i <= b);
    if (!visM.some((m) => m.mid === S.selMarkerId) && visM.length) {
      const f = visM.find((m) => m.status === 'filled') || visM[0];
      S.selMarkerId = f.mid;
    }

    const validBars = sliceBars.filter((c) => c && c[0] != null);
    let lo = validBars.length ? Math.min(...validBars.map((c) => c[2])) : 10;
    let hi = validBars.length ? Math.max(...validBars.map((c) => c[1])) : 20;

    const adjMode = X.rule.adj_mode || 'hfq';
    const markerVal = (m) => (adjMode === 'hfq' && m.hfq_price ? m.hfq_price : m.price);

    // 计算每个可视 B/S 锚点在蜡烛高低影线外侧的安全坐标，绝不遮挡实体
    const near = Math.max(1, Math.ceil(10 / Math.max(1, 720 / Math.max(1, sliceBars.length))));
    visM.forEach((m) => {
      const around = sliceBars.slice(Math.max(0, m.i - a - near), m.i - a + near + 1).filter(Boolean);
      m.isBuy = m.side === 'buy';
      if (around.length) {
        m.anchorY = m.isBuy ? Math.min(...around.map((c) => c[2])) : Math.max(...around.map((c) => c[1]));
      } else {
        m.anchorY = markerVal(m) || lo;
      }
    });

    const lineColors = ['var(--series-2)', 'var(--series-3)', 'var(--series-4)'];
    const activeLines = (X.rule.template === 'python' && ser.code !== X.primary_code) ? [] : (X.lines || []);
    const padSpan = (hi - lo) || 1;
    const kChart = buildSvgChart({
      id: 'kline-svg',
      w: 880,
      h: 256,
      L: 58,
      Rt: 66,
      dates: sliceDates,
      bars: sliceBars,
      ticks: 5,
      extra: [lo - padSpan * 0.14, hi + padSpan * 0.14],
      series: activeLines.slice(0, 3).map((ln, idx) => ({
        vals: ln.vals.slice(a, b + 1),
        color: lineColors[idx % lineColors.length],
        w: 1.45,
        label: ln.label,
      })),
      yfmt: (v) => (hi >= 1000 ? nf0.format(v) : nf2.format(v)),
      ariaLabel: ser.code + ' 后复权 K 线与 B/S 买卖点',
    });
    S._kGeo = kChart;

    const pinsHtml = visM.map((m) => {
      const leftPct = (kChart.x(m.i - a) / kChart.W) * 100;
      const topPct = (kChart.y(m.anchorY) / kChart.H) * 100;
      const filled = m.status === 'filled' || m.status === 'delisted';
      const cls = !filled ? 'rej' : m.isBuy ? 'buy' : 'sell';
      const letter = !filled ? '×' : m.isBuy ? 'B' : 'S';
      const yOffset = m.isBuy ? '+ 14px' : '- 14px';
      const tipTitle = D[m.i] + ' ' + (m.isBuy ? 'BUY ' : 'SELL ') + (m.tag ? '[' + m.tag + '] ' : '') + m.reason;
      return '<button type="button" class="bs-pin ' + cls + '" data-mk="' + m.mid + '" aria-pressed="' + (m.mid === S.selMarkerId) + '" title="' + esc(tipTitle) + '" style="left:' + leftPct.toFixed(2) + '%;top:calc(' + topPct.toFixed(2) + '% ' + yOffset + ')">' +
        (m.isBuy ? '<span class="ptr"></span><span class="pill">' + letter + '</span>' : '<span class="pill">' + letter + '</span><span class="ptr"></span>') +
      '</button>';
    }).join('');

    // 联动资金净值曲线（标注当前 K 线视窗所在高亮带）
    const refVals = X.bench ? X.bench.vals : (X.hold ? X.hold.equity : null);
    const refName = X.bench ? X.bench.name : '买入持有基准';
    const navChart = buildSvgChart({
      id: 'nav-svg',
      w: 880,
      h: 138,
      L: 58,
      Rt: 66,
      dates: D,
      ticks: 3,
      base: X.rule.cash,
      winBand: span < D.length ? { from: a, to: b } : null,
      band: X.sum.dd > 0.02 && X.sum.dd_from != null ? { from: X.sum.dd_from, to: X.sum.dd_to } : null,
      series: (refVals ? [{ vals: refVals, color: 'var(--series-ref)', dash: '4 3', w: 1.4, label: refName }] : [])
        .concat([{ vals: X.equity, color: 'var(--series-1)', w: 2.0, area: true, label: '策略净值' }]),
      yfmt: wan,
      ariaLabel: '策略净值与基准对比曲线',
    });
    S._navGeo = navChart;

    const ddChart = buildDrawdownSvg('dd-svg', 880, 86, 58, 66, D, X.equity);
    S._ddGeo = ddChart;

    const tradedCodes = Object.keys(X.names || {});
    const fmtCodeName = (c) => (X.names && X.names[c] && X.names[c] !== c ? (c + ' · ' + X.names[c]) : (X.rule.name && X.rule.template !== 'python' && X.rule.name !== c ? (c + ' · ' + X.rule.name) : c));
    const codeSelectHtml = tradedCodes.length > 1
      ? '<select id="res-code-sel" aria-label="切换 K 线标的">' +
          tradedCodes.map((c) => '<option value="' + esc(c) + '"' + (c === ser.code ? ' selected' : '') + '>' + esc(fmtCodeName(c)) + '</option>').join('') +
        '</select>'
      : '<span class="tag mono blue">' + esc(fmtCodeName(ser.code || X.rule.code)) + '</span>';

    const years = [...new Set(D.map((d) => d.slice(0, 4)))];
    const curYear = D[Math.floor((a + b) / 2)].slice(0, 4);

    return '<section class="chart-terminal" aria-label="K线买卖点与净值回撤联动终端">' +
      '<div class="chart-stack">' +
        '<div class="chart-toolbar">' +
          codeSelectHtml +
          '<span class="tag ok">' + (adjMode === 'raw' ? '原始价 K 线 (RAW)' : '后复权 K 线 (HFQ)') + '</span>' +
          '<div class="seg" role="group" aria-label="K线缩放窗口">' +
            [[60, '60B'], [120, '120B'], [250, '250B'], [D.length, 'ALL']].map((sp) =>
              '<button type="button" data-span="' + sp[0] + '" aria-pressed="' + (span === sp[0]) + '">' + sp[1] + '</button>'
            ).join('') +
          '</div>' +
          '<div class="seg" role="group" aria-label="年份跳转">' +
            years.map((y) => '<button type="button" data-year="' + y + '" aria-pressed="' + (y === curYear) + '">' + y + '</button>').join('') +
          '</div>' +
          '<button class="btn sm" type="button" data-pan="-1"' + (a <= 0 ? ' disabled' : '') + ' aria-label="左移视窗">' + ic('back') + '</button>' +
          '<span class="mono xs muted num">' + esc(D[a] + ' ~ ' + D[b]) + '</span>' +
          '<button class="btn sm" type="button" data-pan="1"' + (b >= D.length - 1 ? ' disabled' : '') + ' aria-label="右移视窗">' + ic('arrow') + '</button>' +
        '</div>' +

        '<div class="chart-subcap">' +
          '<span>主图：' + (adjMode === 'raw' ? '原始价蜡烛图' : '后复权 (HFQ) 蜡烛图') + ' · 实盘成交锚点 <b class="pos">B 买入</b> / <b class="neg">S 卖出</b></span>' +
          '<span class="legend">' +
            activeLines.slice(0, 3).map((ln, idx) => '<span><i class="sw" style="border-color:' + lineColors[idx % lineColors.length] + '"></i>' + esc(ln.label) + '</span>').join('') +
          '</span>' +
        '</div>' +
        '<div class="plot-box" id="kline-box">' + kChart.svg + pinsHtml + '</div>' +

        '<div class="sub-chart-wrap">' +
          '<div class="chart-subcap">' +
            '<span>组合资金净值 vs 对比基准 (¥)</span>' +
            '<span class="legend">' +
              '<span><i class="sw" style="border-color:var(--series-1)"></i>策略净值 (' + pct(X.sum.ret, true, 1) + ')</span>' +
              (refVals ? '<span><i class="sw dash" style="border-color:var(--series-ref)"></i>' + esc(refName) + ' (' + pct(X.bench ? X.bench.ret : X.hold.ret, true, 1) + ')</span>' : '') +
            '</span>' +
          '</div>' +
          '<div style="position:relative">' + navChart.svg + '</div>' +
        '</div>' +

        '<div class="sub-chart-wrap">' +
          '<div class="chart-subcap"><span>动态水下回撤曲线 (Underwater Drawdown)</span><span class="mono xs neg">MaxDD ' + pct(-X.sum.dd, false, 2) + '</span></div>' +
          '<div style="position:relative">' + ddChart.svg + '</div>' +
        '</div>' +
      '</div>' +

      '<aside class="trade-hud" id="trade-hud" aria-live="polite">' + renderTradeHudHtml(X, M) + '</aside>' +
    '</section>';
  }

  function renderTradeHudHtml(X, M) {
    const m = M.find((x) => x.mid === S.selMarkerId) || M[0];
    if (!m) {
      return '<div class="hud-head"><b>成交信号检视器</b></div><p class="xs muted" style="margin-top:12px">当前回测区间无委托成交记录。</p>';
    }
    const D = X.dates;
    const idxInM = M.findIndex((x) => x.mid === m.mid);
    const isBuy = m.side === 'buy';
    const filled = m.status === 'filled';
    const badge = !filled
      ? '<span class="tag warn">' + esc(m.status === 'delisted' ? '退市折现' : '未成交拒单') + '</span>'
      : isBuy
        ? '<span class="tag buy-tag">B · 买入成交</span>'
        : '<span class="tag sell-tag">S · 卖出成交</span>';

    // 查找关联回合交割记录，以补充持仓周期与配对信息
    const matchedTrip = (X.round_trips || []).find((rt) =>
      rt.code === (m.code || X.rule.code) && (isBuy ? rt.entry_idx === m.i : rt.exit_idx === m.i)
    );

    return '<div class="hud-head"><span class="mono" style="font-weight:700">' + esc(D[m.i]) + '</span>' + badge + '</div>' +
      '<div class="hud-reason-box">' +
        '<div style="display:flex;align-items:center;justify-content:space-between;gap:6px">' +
          '<span class="xs faint">' + (isBuy ? '买入触发标签 (Entry Tag)' : '卖出触发标签 (Exit Tag)') + '</span>' +
          '<span class="tag ' + (isBuy ? 'buy-tag' : 'sell-tag') + '">' + esc(m.tag || '信号触发') + '</span>' +
        '</div>' +
        '<div class="r-txt">' + esc(m.reason || m.note || '—') + '</div>' +
        (!filled && m.note ? '<div class="xs pos">拒单原因：' + esc(m.note) + '</div>' : '') +
      '</div>' +
      '<dl class="hud-dl">' +
        '<dt>标的代码</dt><dd>' + esc(m.code || X.rule.code) + '</dd>' +
        '<dt>后复权成交价 (HFQ)</dt><dd>' + (filled ? nf3.format(m.hfq_price || m.price) : '—') + '</dd>' +
        '<dt>原始成交价 (Raw)</dt><dd>' + (filled ? nf3.format(m.price) : '—') + '</dd>' +
        '<dt>基准开盘价</dt><dd>' + (m.open != null ? nf3.format(m.open) : '—') + '</dd>' +
        '<dt>成交数量</dt><dd>' + (filled ? nf0.format(m.qty) : '—') + '</dd>' +
        '<dt>成交金额 (¥)</dt><dd>' + (filled ? nf0.format(m.amount) : '—') + '</dd>' +
        '<dt>佣金 + 印花税</dt><dd>' + (filled ? '¥' + nf2.format(m.fee || 0) : '—') + '</dd>' +
        '<dt>单笔滑点损耗</dt><dd>' + (filled ? '¥' + nf2.format(m.slip_cost || 0) : '—') + '</dd>' +
        (matchedTrip ? '<dt>回合持仓周期</dt><dd>' + matchedTrip.holding_bars + ' Bars</dd>' : '') +
        (matchedTrip ? '<dt>回合净盈亏</dt><dd class="' + signCls(matchedTrip.net_pnl) + '">¥' + money(matchedTrip.net_pnl, true) + ' (' + pct(matchedTrip.return_pct, true, 2) + ')</dd>' : '') +
      '</dl>' +
      '<div class="hud-nav">' +
        '<button class="btn sm" type="button" data-mk-step="-1"' + (idxInM <= 0 ? ' disabled' : '') + '>' + ic('back') + '上一笔 (' + (idxInM + 1) + '/' + M.length + ')</button>' +
        '<button class="btn sm" type="button" data-mk-step="1"' + (idxInM >= M.length - 1 ? ' disabled' : '') + '>下一笔 ' + ic('arrow') + '</button>' +
      '</div>';
  }

  function renderAttributionPanel(X) {
    const attr = X.attribution || { buy: [], sell: [] };
    const trips = X.round_trips || [];
    const totalPnl = trips.reduce((acc, r) => acc + (r.net_pnl || 0), 0);

    const buildSideTable = (rows, isBuy) => {
      if (!rows.length) {
        return '<div class="panel-b"><p class="xs muted">无已配对回合记录</p></div>';
      }
      const maxAbs = Math.max(1, ...rows.map((r) => Math.abs(r.net_pnl)));
      return '<table class="grid">' +
        '<thead><tr>' +
          '<th>' + (isBuy ? '买入信号原因 (Entry Tag)' : '卖出触发原因 (Exit Tag)') + '</th>' +
          '<th class="n">笔数</th>' +
          '<th class="n">胜率</th>' +
          '<th class="n">平均盈亏比</th>' +
          '<th class="n">单笔均益</th>' +
          '<th class="n">均持仓</th>' +
          '<th class="n">净收益贡献 (¥ / %)</th>' +
        '</tr></thead><tbody>' +
        rows.map((r) => {
          const wPct = Math.min(100, Math.max(6, (Math.abs(r.net_pnl) / maxAbs) * 100));
          const active = S.ledgerTag === r.tag;
          return '<tr class="clickable' + (active ? ' active-row' : '') + '" data-filter-tag="' + esc(r.tag) + '" title="点击筛选该归因标签对应的交割单">' +
            '<td><span class="tag ' + (isBuy ? 'buy-tag' : 'sell-tag') + '">' + esc(r.tag) + '</span></td>' +
            '<td class="n num">' + r.count + '</td>' +
            '<td class="n num">' + pct(r.win_rate, false, 1) + '</td>' +
            '<td class="n num">' + (r.payoff_ratio != null ? nf2.format(r.payoff_ratio) : '—') + '</td>' +
            '<td class="n num ' + signCls(r.avg_return_pct) + '">' + pct(r.avg_return_pct, true, 2) + '</td>' +
            '<td class="n num muted">' + nf1.format(r.avg_holding_bars) + 'B</td>' +
            '<td class="n num pnl-bar-cell">' +
              '<div class="pnl-bar-wrap">' +
                '<span class="' + signCls(r.net_pnl) + '" style="font-weight:600">' + money(r.net_pnl, true) + ' <span class="xs">(' + pct(r.pnl_pct, true, 2) + ')</span></span>' +
                '<span class="pnl-track"><span class="pnl-fill ' + (r.net_pnl >= 0 ? 'pos' : 'neg') + '" style="width:' + wPct.toFixed(0) + '%"></span></span>' +
              '</div>' +
            '</td>' +
          '</tr>';
        }).join('') +
        '</tbody></table>';
    };

    const topBuy = attr.buy.slice().sort((a, b) => b.net_pnl - a.net_pnl)[0];
    const topSell = attr.sell[0];

    return '<section aria-label="买卖原因归因分析">' +
      '<div class="attr-grid">' +
        '<div class="panel">' +
          '<div class="panel-h"><h2 class="grow">买入信号归因 (为什么买 · Entry Signal Attribution)</h2><span class="hint">按开仓触发标签聚合</span></div>' +
          buildSideTable(attr.buy, true) +
        '</div>' +
        '<div class="panel">' +
          '<div class="panel-h"><h2 class="grow">卖出原因归因 (为什么卖 · Exit Reason Attribution)</h2><span class="hint">按平仓/止盈/止损标签聚合</span></div>' +
          buildSideTable(attr.sell, false) +
        '</div>' +
      '</div>' +
      '<div class="attr-summary-bar" style="margin-top:8px">' +
        '<span><b>FIFO 回合核对：</b>共 <span class="num">' + trips.length + '</span> 笔完整/期末盯市回合 · 归因净盈亏合计 <b class="num ' + signCls(totalPnl) + '">¥' + money(totalPnl, true) + '</b>（与账户总净值变动 100% 勾稽闭环）</span>' +
        '<span>' +
          (topBuy ? ('核心正贡献入场：<span class="tag buy-tag">' + esc(topBuy.tag) + '</span> ') : '') +
          (topSell ? ('主要出场机制：<span class="tag sell-tag">' + esc(topSell.tag) + '</span> (' + topSell.count + '笔)') : '') +
        '</span>' +
      '</div>' +
    '</section>';
  }

  function renderLedgerAndHealthPanel(X) {
    const trips = X.round_trips || [];
    const allTags = [...new Set(trips.flatMap((r) => [r.entry_tag, r.exit_tag]).filter(Boolean))];

    const tabsHtml =
      '<div class="seg" role="tablist" aria-label="交割单与审计切换">' +
        '<button type="button" data-ltab="trips" aria-selected="' + (S.ledgerTab === 'trips') + '">逐笔回合交割单 (' + trips.length + ')</button>' +
        '<button type="button" data-ltab="orders" aria-selected="' + (S.ledgerTab === 'orders') + '">原始委托流水 (' + X.trades.length + ')</button>' +
        '<button type="button" data-ltab="health" aria-selected="' + (S.ledgerTab === 'health') + '">稳健性压力审计' + (X.health ? ' (' + X.health.passed + '/' + X.health.n + ')' : '') + '</button>' +
      '</div>';

    let bodyHtml = '';
    if (S.ledgerTab === 'trips') {
      const filtered = trips.filter((rt) => {
        if (S.ledgerTag && rt.entry_tag !== S.ledgerTag && rt.exit_tag !== S.ledgerTag) return false;
        if (S.ledgerFilter === 'win' && rt.net_pnl <= 0) return false;
        if (S.ledgerFilter === 'loss' && rt.net_pnl > 0) return false;
        if (S.ledgerFilter === 'open' && rt.status !== 'OPEN') return false;
        return true;
      });

      const filterControls =
        '<select id="ledger-tag-sel" aria-label="按买卖原因标签过滤">' +
          '<option value="">全部买卖原因标签</option>' +
          allTags.map((tg) => '<option value="' + esc(tg) + '"' + (S.ledgerTag === tg ? ' selected' : '') + '>' + esc(tg) + '</option>').join('') +
        '</select>' +
        '<div class="seg" role="group" aria-label="盈亏筛选">' +
          [['all', '全部'], ['win', '盈利'], ['loss', '亏损'], ['open', '持仓中']].map((f) =>
            '<button type="button" data-lflt="' + f[0] + '" aria-pressed="' + (S.ledgerFilter === f[0]) + '">' + f[1] + '</button>'
          ).join('') +
        '</div>';

      bodyHtml =
        '<div class="panel-h"><h2 class="grow">完整交易记录与交割单 (Trade Log & Round-Trip Ledger)</h2>' + filterControls + tabsHtml + '</div>' +
        '<div class="ledger-scroll">' +
          '<table class="grid">' +
            '<thead><tr>' +
              '<th>#</th>' +
              '<th>标的</th>' +
              '<th>方向</th>' +
              '<th>开仓日期 → 平仓日期</th>' +
              '<th class="n">周期</th>' +
              '<th class="n">股数</th>' +
              '<th class="n">原始开/平价</th>' +
              '<th class="n">后复权开/平价</th>' +
              '<th class="n">佣金+印花税</th>' +
              '<th class="n">滑点损耗</th>' +
              '<th class="n">单笔净盈亏 (¥ / %)</th>' +
              '<th>买入触发原因 (Entry Reason)</th>' +
              '<th>卖出触发原因 (Exit Reason)</th>' +
              '<th class="n">K线联动</th>' +
            '</tr></thead><tbody>' +
            (filtered.length
              ? filtered.map((rt) =>
                  '<tr class="clickable' + (S.selTripId === rt.id ? ' active-row' : '') + '" data-locate-trip="' + rt.id + '">' +
                    '<td class="mono faint">' + rt.id + '</td>' +
                    '<td class="mono nw"><b>' + esc(rt.code) + '</b></td>' +
                    '<td><span class="tag ' + (rt.direction === 'LONG' ? 'buy-tag' : 'sell-tag') + '">' + esc(rt.direction) + (rt.status === 'OPEN' ? '·OPEN' : '') + '</span></td>' +
                    '<td class="mono nw">' + esc(rt.entry_time.slice(2, 10) + ' → ' + rt.exit_time.slice(2, 10)) + '</td>' +
                    '<td class="n num">' + rt.holding_bars + 'B</td>' +
                    '<td class="n num">' + nf0.format(rt.qty) + '</td>' +
                    '<td class="n mono num nw">' + nf2.format(rt.entry_raw_price) + '→' + nf2.format(rt.exit_raw_price) + '</td>' +
                    '<td class="n mono num nw">' + nf2.format(rt.entry_hfq_price) + '→' + nf2.format(rt.exit_hfq_price) + '</td>' +
                    '<td class="n num">¥' + nf2.format(rt.fee_total) + '</td>' +
                    '<td class="n num">¥' + nf2.format(rt.slip_cost) + '</td>' +
                    '<td class="n num nw ' + signCls(rt.net_pnl) + '" style="font-weight:650">' + money2(rt.net_pnl, true) + ' (' + pct(rt.return_pct, true, 1) + ')</td>' +
                    '<td class="reason-cell" title="' + esc(rt.entry_reason) + '"><span class="tag buy-tag">' + esc(rt.entry_tag) + '</span> <span class="muted">' + esc(rt.entry_reason) + '</span></td>' +
                    '<td class="reason-cell" title="' + esc(rt.exit_reason) + '"><span class="tag sell-tag">' + esc(rt.exit_tag) + '</span> <span class="muted">' + esc(rt.exit_reason) + '</span></td>' +
                    '<td class="n nw"><button class="btn sm" type="button" data-locate-trip="' + rt.id + '">' + ic('target') + '定位</button></td>' +
                  '</tr>'
                ).join('')
              : '<tr><td colspan="14" class="muted" style="text-align:center;padding:20px">当前筛选条件下无匹配回合记录</td></tr>') +
            '</tbody></table>' +
        '</div>';
    } else if (S.ledgerTab === 'orders') {
      const D = X.dates;
      bodyHtml =
        '<div class="panel-h"><h2 class="grow">原始委托与拒单流水 (Order Execution & Rejection Log)</h2>' + tabsHtml + '</div>' +
        '<div class="ledger-scroll"><table class="grid">' +
          '<thead><tr><th>时间</th><th>标的</th><th>方向</th><th>状态</th><th class="n">原始成交价</th><th class="n">HFQ成交价</th><th class="n">数量</th><th class="n">成交额</th><th class="n">税费</th><th>归因标签</th><th>触发原因 / 拒单诊断</th></tr></thead>' +
          '<tbody>' +
          X.trades.map((t) => {
            const stBadge = t.status === 'filled'
              ? '<span class="tag ok">FILLED</span>'
              : t.status === 'rejected'
                ? '<span class="tag fail">REJECTED</span>'
                : '<span class="tag">' + esc(t.status.toUpperCase()) + '</span>';
            return '<tr>' +
              '<td class="mono nw">' + esc(D[t.i] || '') + '</td>' +
              '<td class="mono">' + esc(t.code || X.rule.code) + '</td>' +
              '<td><span class="tag ' + (t.side === 'buy' ? 'buy-tag' : 'sell-tag') + '">' + esc(t.side.toUpperCase()) + '</span></td>' +
              '<td>' + stBadge + '</td>' +
              '<td class="n num">' + (t.price ? nf3.format(t.price) : '—') + '</td>' +
              '<td class="n num">' + (t.hfq_price ? nf3.format(t.hfq_price) : '—') + '</td>' +
              '<td class="n num">' + (t.qty ? nf0.format(t.qty) : '—') + '</td>' +
              '<td class="n num">' + (t.amount ? nf0.format(t.amount) : '—') + '</td>' +
              '<td class="n num">' + (t.fee ? '¥' + nf2.format(t.fee) : '—') + '</td>' +
              '<td><span class="tag">' + esc(t.tag || '—') + '</span></td>' +
              '<td class="muted">' + esc(t.reason + (t.note ? ' · ' + t.note : '')) + '</td>' +
            '</tr>';
          }).join('') +
          '</tbody></table></div>';
    } else {
      const H = X.health;
      const stMap = { pass: ['PASS', 'pass'], fail: ['FAIL', 'fail'], na: ['N/A', 'na'], few: ['LOW-N', 'few'] };
      bodyHtml =
        '<div class="panel-h"><h2 class="grow">策略稳健性与过拟合压力审计</h2>' + tabsHtml + '</div>' +
        (!H
          ? '<div class="panel-b"><p class="xs muted">' + (X._hcRunning ? '后台子进程正在执行多组参数扰动与双倍摩擦压力重跑…' : '未生成稳健性审计记录') + '</p></div>'
          : '<table class="grid"><thead><tr><th>压力审计维度</th><th>判定</th><th>实测定量核验摘要</th></tr></thead><tbody>' +
              H.items.map((it) => {
                const st = stMap[it.status] || ['—', 'na'];
                const detail = it.key === 'hold' && it.numbers
                  ? ('策略净收益 ' + pct(it.numbers.rule, true) + ' (MaxDD ' + pct(it.numbers.rule_dd) + ') vs 基准持有 ' + pct(it.numbers.hold, true) + ' (MaxDD ' + pct(it.numbers.hold_dd) + ')')
                  : it.text;
                return '<tr><td style="font-weight:600">' + esc(it.title) + '</td><td><span class="state ' + st[1] + '">' + st[0] + '</span></td><td class="muted">' + esc(detail) + '</td></tr>';
              }).join('') +
            '</tbody></table>');
    }

    return '<section class="panel ledger-panel" id="ledger-sec">' + bodyHtml + '</section>';
  }

  function renderResults() {
    const X = S.result;
    if (!X) {
      setHead('回测绩效与归因终端', '尚未运行回测任务', '<a class="btn primary" href="#/rules">' + ic('code') + '前往策略工作台</a>');
      $('#content').innerHTML =
        '<div class="panel cmp-empty">' +
          '<p style="font-size:15px;font-weight:600;color:var(--text)">当前会话暂无回测结果</p>' +
          '<p class="xs muted" style="margin:8px 0 16px">可在策略工作台直接运行内置示范 Python 策略，或从回测归档加载历史报告。</p>' +
          '<button class="btn primary" type="button" id="quick-run-preset">' + ic('play') + '立即运行「趋势突破 + ATR 止损」示范回测</button>' +
        '</div>';
      $('#quick-run-preset').onclick = async (e) => {
        const btn = e.currentTarget;
        btn.disabled = true; btn.textContent = '启动引擎中…';
        try {
          await ensureStrategyWorkspace();
          await executePythonBacktest(btn);
        } catch (err) { oops(err); }
      };
      return;
    }

    const r = X.rule;
    const viewSeg =
      '<div class="seg" role="tablist" aria-label="终端视图切换">' +
        [['all', '全景工作台'], ['kline', 'K线与净值'], ['attr', '买卖归因'], ['ledger', '逐笔交割单']].map((v) =>
          '<button type="button" role="tab" data-rtab="' + v[0] + '" aria-selected="' + (S.resTab === v[0]) + '">' + v[1] + '</button>'
        ).join('') +
      '</div>';

    const titleName = r.template === 'python' ? r.name : (TPL[r.template] + ' · ' + r.code);
    const metaLine = (r.period || '1d').toUpperCase() + ' · ' + ((r.adj_mode || 'hfq') === 'raw' ? 'RAW' : 'HFQ 后复权') +
      ' · ' + r.start + ' ~ ' + r.end + ' · 本金 ¥' + nf0.format(r.cash);

    setHead(
      titleName,
      metaLine,
      viewSeg +
      '<button class="btn" type="button" id="res-back-edit">' + ic('code') + '编辑策略</button>' +
      '<button class="btn" type="button" id="share-btn">' + ic('share') + '绩效报告卡</button>' +
      (X.saved_at
        ? '<a class="btn" href="#/records">' + ic('check') + '已归档</a>'
        : '<button class="btn primary" type="button" id="save-rec" title="' + MOD + '+S">' + ic('save') + '归档结果</button>'),
      '<span class="tag ' + ((r.adj_mode || 'hfq') === 'raw' ? 'outline' : 'ok') + '">' + ((r.adj_mode || 'hfq') === 'raw' ? 'RAW' : 'HFQ') + '</span>'
    );

    const pipeBanner = (S.pipe && S.pipe.validation && S.pipe.validation.passed)
      ? '<div class="panel" style="margin-bottom:10px;padding:8px 14px;display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap">' +
          '<div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;font-size:12px">' +
            '<span class="tag ok">' + ic('check') + 'ODS → HFQ 管道 6/6 校验全绿</span>' +
            '<span class="mono muted">ods_stock_daily.parquet + adj_factor.parquet</span>' +
            '<span class="muted">· 有效 ' + nf0.format(S.pipe.validation.rows_total) + ' 行 · 复权覆盖 ' + (S.pipe.validation.adj_factor_coverage * 100).toFixed(2) + '% (' + S.pipe.validation.ex_rights_events + ' 次除权)</span>' +
          '</div>' +
          '<a class="btn sm" href="#/data">' + ic('data') + '查看 6 项管道校验详情</a>' +
        '</div>'
      : '';

    const parts = [pipeBanner, renderQuantMetricsMatrix(X)];
    if (S.resTab === 'all' || S.resTab === 'kline') parts.push(renderChartTerminal(X));
    if (S.resTab === 'all' || S.resTab === 'attr') parts.push(renderAttributionPanel(X));
    if (S.resTab === 'all' || S.resTab === 'ledger') parts.push(renderLedgerAndHealthPanel(X));

    $('#content').innerHTML = parts.join('');
    bindResultCharts(X);
    bindResultsEvents(X);
  }

  function bindResultCharts(X) {
    const ser = getActiveSeries(X);
    const D = X.dates;
    if (S._kGeo && $('#kline-svg') && S.win) {
      const a = S.win.a;
      const M = buildMarkers(X);
      const byBar = new Map();
      M.forEach((m) => { if (!byBar.has(m.i) || m.status === 'filled') byBar.set(m.i, m); });
      attachChartCrosshair('kline-svg', S._kGeo, (k) => {
        const gi = a + k;
        const b = ser.bars[gi], rb = (ser.raw_bars || [])[gi];
        if (!b) return '<b>' + esc(D[gi]) + '</b><br>无行情';
        const mk = byBar.get(gi);
        let txt = '<b>' + esc(D[gi]) + ' · ' + esc(ser.code) + '</b><br>' +
          (b[4] ? '停牌' : ('HFQ O:' + nf2.format(b[0]) + ' H:' + nf2.format(b[1]) + ' L:' + nf2.format(b[2]) + ' C:' + nf2.format(b[3]))) +
          (rb && !b[4] && (X.rule.adj_mode || 'hfq') === 'hfq' ? ('<br><span style="color:#94a3b8">Raw Close: ' + nf2.format(rb[3]) + '</span>') : '');
        if (mk) {
          txt += '<br><span style="color:' + (mk.side === 'buy' ? '#fb7185' : '#34d399') + ';font-weight:700">' +
            (mk.side === 'buy' ? '▲ BUY ' : '▼ SELL ') + '[' + esc(mk.tag || '信号') + ']</span> ' + esc(mk.reason);
        }
        return txt;
      });
    }
    if (S._navGeo && $('#nav-svg')) {
      const refVals = X.bench ? X.bench.vals : (X.hold ? X.hold.equity : null);
      const refName = X.bench ? X.bench.name : '基准持有';
      attachChartCrosshair('nav-svg', S._navGeo, (i) =>
        '<b>' + esc(D[i]) + '</b><br>策略净值：¥' + nf0.format(Math.round(X.equity[i])) +
        (refVals && refVals[i] != null ? ('<br>' + esc(refName) + '：¥' + nf0.format(Math.round(refVals[i]))) : '')
      );
    }
    if (S._ddGeo && $('#dd-svg')) {
      attachChartCrosshair('dd-svg', S._ddGeo, (i) =>
        '<b>' + esc(D[i]) + '</b><br>水下回撤：' + pct(S._ddGeo.dd[i], false, 2)
      );
    }
  }

  function bindResultsEvents(X) {
    $('#page-head').onclick = async (e) => {
      const rt = e.target.closest('[data-rtab]');
      if (rt) {
        S.resTab = rt.dataset.rtab;
        renderResults();
        return;
      }
      if (e.target.closest('#res-back-edit')) {
        if (X.rule.template === 'python' && X.src) {
          S.mode = 'py';
          S.py = { id: 'from_res', name: (X.rule.name || 'strategy').replace(/\s+/g, '_') + '.py', title: X.rule.name, src: X.src, base: X.src, isCustom: false, logs: [] };
          S.contract = await call('/api/py/contract', { src: X.src });
        } else {
          S.mode = 'fill';
          S.tpl = X.rule.template;
        }
        location.hash = '#/rules';
        return;
      }
      if (e.target.closest('#share-btn')) {
        openTearSheetModal(X);
        return;
      }
      const sv = e.target.closest('#save-rec');
      if (sv) {
        sv.disabled = true;
        try {
          const rec = await call('/api/records/save', { id: X.id });
          X.saved_at = rec.saved_at;
          S.records = null;
          S.app.records++;
          S.full[X.id] = X;
          renderResults();
          toast('回测报告已归档', { label: '查看归档', run: () => { location.hash = '#/records'; } });
        } catch (err) { sv.disabled = false; oops(err); }
      }
    };

    const c = $('#content');
    c.onchange = async (e) => {
      if (e.target.id === 'res-code-sel') {
        const nextCode = e.target.value;
        S.activeCode = nextCode;
        if (!S.codeBarsCache[nextCode]) {
          try {
            const d = await call('/api/py/bars?id=' + X.id + '&code=' + encodeURIComponent(nextCode));
            S.codeBarsCache[nextCode] = { bars: d.hfq_bars || d.bars, raw_bars: d.raw_bars || d.bars, factors: d.factors || [] };
          } catch (err) { oops(err); }
        }
        S.win = null; S.selMarkerId = null;
        renderResults();
        return;
      }
      if (e.target.id === 'ledger-tag-sel') {
        S.ledgerTag = e.target.value;
        renderResults();
      }
    };

    c.onclick = async (e) => {
      const tagRow = e.target.closest('[data-filter-tag]');
      if (tagRow) {
        const tg = tagRow.dataset.filterTag;
        S.ledgerTag = S.ledgerTag === tg ? '' : tg;
        S.ledgerTab = 'trips';
        if (S.resTab === 'attr') S.resTab = 'ledger';
        renderResults();
        return;
      }

      const tripRow = e.target.closest('[data-locate-trip]');
      if (tripRow) {
        const tid = +tripRow.dataset.locateTrip;
        const rt = (X.round_trips || []).find((x) => x.id === tid);
        if (!rt) return;
        S.selTripId = tid;
        if (rt.code && rt.code !== S.activeCode && X.rule.template === 'python') {
          S.activeCode = rt.code;
          if (!S.codeBarsCache[rt.code]) {
            try {
              const d = await call('/api/py/bars?id=' + X.id + '&code=' + encodeURIComponent(rt.code));
              S.codeBarsCache[rt.code] = { bars: d.hfq_bars || d.bars, raw_bars: d.raw_bars || d.bars, factors: d.factors || [] };
            } catch (err) {}
          }
        }
        const total = X.dates.length;
        const span = Math.min(total, Math.max(60, (rt.exit_idx - rt.entry_idx) + 28));
        const a = Math.max(0, Math.min(rt.entry_idx - 12, total - span));
        S.win = { span, a, b: Math.min(total - 1, a + span - 1) };
        const M = buildMarkers(X);
        const hitM = M.find((m) => m.i === rt.entry_idx && m.side === 'buy') || M.find((m) => m.i === rt.exit_idx);
        if (hitM) S.selMarkerId = hitM.mid;
        if (S.resTab === 'ledger') S.resTab = 'all';
        renderResults();
        const kb = $('.chart-terminal');
        if (kb) kb.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
        return;
      }

      const b = e.target.closest('button');
      if (!b) return;
      const d = b.dataset;
      const total = X.dates.length;

      if (d.mk) {
        S.selMarkerId = d.mk;
        $$('.bs-pin').forEach((p) => p.setAttribute('aria-pressed', p.dataset.mk === d.mk));
        const hud = $('#trade-hud');
        if (hud) hud.innerHTML = renderTradeHudHtml(X, buildMarkers(X));
        return;
      }
      if (d.mkStep) {
        const M = buildMarkers(X);
        const idx = M.findIndex((m) => m.mid === S.selMarkerId);
        const next = M[idx + (+d.mkStep)];
        if (!next) return;
        S.selMarkerId = next.mid;
        if (next.i < S.win.a || next.i > S.win.b) {
          const sp = S.win.span;
          const na = Math.max(0, Math.min(next.i - Math.floor(sp / 2), total - sp));
          S.win = { span: sp, a: na, b: Math.min(total - 1, na + sp - 1) };
        }
        renderResults();
        return;
      }
      if (d.span) {
        const sp = +d.span;
        const M = buildMarkers(X);
        const cur = M.find((m) => m.mid === S.selMarkerId);
        const center = cur ? cur.i : Math.floor((S.win.a + S.win.b) / 2);
        const na = Math.max(0, Math.min(center - Math.floor(sp / 2), total - sp));
        S.win = { span: sp, a: na, b: Math.min(total - 1, na + sp - 1) };
        renderResults();
        return;
      }
      if (d.year) {
        const yi = X.dates.findIndex((dt) => dt.startsWith(d.year));
        if (yi >= 0) {
          const sp = S.win.span;
          const na = Math.max(0, Math.min(yi, total - sp));
          S.win = { span: sp, a: na, b: Math.min(total - 1, na + sp - 1) };
          renderResults();
        }
        return;
      }
      if (d.pan) {
        const sp = S.win.span;
        const shift = (+d.pan) * Math.max(10, Math.floor(sp / 2));
        const na = Math.max(0, Math.min(S.win.a + shift, total - sp));
        S.win = { span: sp, a: na, b: Math.min(total - 1, na + sp - 1) };
        renderResults();
        return;
      }
      if (d.ltab) { S.ledgerTab = d.ltab; renderResults(); return; }
      if (d.lflt) { S.ledgerFilter = d.lflt; renderResults(); }
    };
  }

  // ---------- SVG 图表引擎（零外部依赖，离线安全门禁兼容） ----------
  function niceScale(lo, hi, ticksCount) {
    const raw = (hi - lo || 1) / (ticksCount || 4);
    const mag = Math.pow(10, Math.floor(Math.log10(Math.max(1e-9, raw))));
    const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((x) => x >= raw) || mag * 10;
    const a = Math.floor(lo / step) * step;
    const b = Math.ceil(hi / step) * step;
    const ticks = [];
    for (let v = a; v <= b + step * 0.5; v += step) ticks.push(+v.toFixed(6));
    return { a, b: b === a ? a + 1 : b, ticks };
  }

  function buildSvgChart(o) {
    const W = o.w, H = o.h, L = o.L || 58, Rt = o.Rt || 66, T = 10, B = 22;
    const n = o.dates.length || 1;
    let lo = Infinity, hi = -Infinity;
    const see = (v) => { if (v != null && Number.isFinite(v)) { lo = Math.min(lo, v); hi = Math.max(hi, v); } };
    if (o.bars) {
      o.bars.forEach((b) => { if (b) { see(b[1]); see(b[2]); } });
    }
    (o.series || []).forEach((s) => s.vals.forEach(see));
    (o.extra || []).forEach(see);
    if (!Number.isFinite(lo) || !Number.isFinite(hi)) { lo = 0; hi = 1; }
    if (lo === hi) { const d = Math.abs(lo) * 0.08 || 1; lo -= d; hi += d; }

    const sc = niceScale(lo, hi, o.ticks || 4);
    const x = (i) => L + (n <= 1 ? 0 : (i / (n - 1)) * (W - L - Rt));
    const y = (v) => T + ((sc.b - v) / (sc.b - sc.a)) * (H - T - B);

    let g = '';
    sc.ticks.forEach((tk) => {
      const yy = y(tk).toFixed(1);
      g += '<line class="grid-l" x1="' + L + '" x2="' + (W - Rt) + '" y1="' + yy + '" y2="' + yy + '"/>' +
           '<text x="' + (L - 6) + '" y="' + (+yy + 3.5).toFixed(1) + '" text-anchor="end">' + esc(o.yfmt(tk)) + '</text>';
    });

    // X 轴时间刻度
    const xLabel = (d, prev) => {
      if (!d) return '';
      if (n <= 90) return !prev || prev.slice(0, 7) !== d.slice(0, 7) ? d.slice(2, 10) : '';
      if (n <= 320) return !prev || prev.slice(0, 7) !== d.slice(0, 7) ? d.slice(0, 7) : '';
      return !prev || prev.slice(0, 4) !== d.slice(0, 4) ? d.slice(0, 4) : '';
    };
    const ticksX = [];
    o.dates.forEach((d, idx) => {
      const lbl = xLabel(d, o.dates[idx - 1]);
      if (lbl && (!ticksX.length || x(idx) - ticksX[ticksX.length - 1].px > 62)) {
        ticksX.push({ px: x(idx), lbl });
      }
    });
    ticksX.forEach((tk) => {
      g += '<line class="grid-l" x1="' + tk.px.toFixed(1) + '" x2="' + tk.px.toFixed(1) + '" y1="' + (H - B) + '" y2="' + (H - B + 4) + '"/>' +
           '<text x="' + (tk.px + 2).toFixed(1) + '" y="' + (H - 6) + '">' + esc(tk.lbl) + '</text>';
    });
    g += '<line class="axis-l" x1="' + L + '" x2="' + (W - Rt) + '" y1="' + (H - B) + '" y2="' + (H - B) + '"/>';

    if (o.band) {
      const x0 = x(o.band.from), x1 = x(o.band.to);
      g += '<rect x="' + x0.toFixed(1) + '" y="' + T + '" width="' + Math.max(2, x1 - x0).toFixed(1) + '" height="' + (H - T - B) + '" fill="var(--band)"/>';
    }
    if (o.winBand) {
      const x0 = x(o.winBand.from), x1 = x(o.winBand.to);
      g += '<rect x="' + x0.toFixed(1) + '" y="' + T + '" width="' + Math.max(2, x1 - x0).toFixed(1) + '" height="' + (H - T - B) + '" fill="var(--win-band)" stroke="var(--primary)" stroke-opacity="0.35" stroke-width="1"/>';
    }
    if (o.base != null) {
      const yb = y(o.base).toFixed(1);
      g += '<line x1="' + L + '" x2="' + (W - Rt) + '" y1="' + yb + '" y2="' + yb + '" stroke="var(--border-strong)" stroke-dasharray="2 3"/>';
    }

    // 蜡烛图绘制
    if (o.bars) {
      const bw = Math.max(1.5, Math.min(9.5, ((W - L - Rt) / n) * 0.68));
      o.bars.forEach((c, idx) => {
        if (!c) return;
        const cx = x(idx), left = cx - bw / 2;
        if (c[4]) {
          g += '<line x1="' + left.toFixed(1) + '" x2="' + (cx + bw / 2).toFixed(1) + '" y1="' + y(c[3]).toFixed(1) + '" y2="' + y(c[3]).toFixed(1) + '" stroke="var(--text-3)"/>';
          return;
        }
        const up = c[3] >= c[0];
        const col = up ? 'var(--up)' : 'var(--down)';
        const top = y(Math.max(c[0], c[3]));
        const bot = y(Math.min(c[0], c[3]));
        const bh = Math.max(1.2, bot - top);
        g += '<line x1="' + cx.toFixed(1) + '" x2="' + cx.toFixed(1) + '" y1="' + y(c[1]).toFixed(1) + '" y2="' + y(c[2]).toFixed(1) + '" stroke="' + col + '" stroke-width="1.1"/>' +
             '<rect x="' + left.toFixed(1) + '" y="' + top.toFixed(1) + '" width="' + bw.toFixed(1) + '" height="' + bh.toFixed(1) + '" fill="' + (up ? 'var(--surface)' : col) + '" stroke="' + col + '" stroke-width="1.1"/>';
      });
    }

    // 叠加指标线 / 净值曲线（右侧末端标签自动防碰撞排布）
    const endLabels = [];
    (o.series || []).forEach((s) => {
      let path = '', pen = false, firstI = -1, lastI = -1, lastV = null;
      s.vals.forEach((v, idx) => {
        if (v == null || !Number.isFinite(v)) { pen = false; return; }
        if (firstI < 0) firstI = idx;
        lastI = idx; lastV = v;
        path += (pen ? 'L' : 'M') + x(idx).toFixed(1) + ' ' + y(v).toFixed(1);
        pen = true;
      });
      if (!path) return;
      if (s.area && firstI >= 0 && lastI > firstI) {
        const areaPath = path + 'L' + x(lastI).toFixed(1) + ' ' + (H - B) + 'L' + x(firstI).toFixed(1) + ' ' + (H - B) + 'Z';
        g += '<path class="area-eq" d="' + areaPath + '"/>';
      }
      g += '<path d="' + path + '" fill="none" stroke="' + s.color + '" stroke-width="' + (s.w || 1.6) + '" stroke-linejoin="round"' + (s.dash ? ' stroke-dasharray="' + s.dash + '"' : '') + '/>';
      if (lastV != null && s.label) {
        endLabels.push({ y: y(lastV), color: s.color, text: s.label.slice(0, 9) });
      }
    });
    endLabels.sort((a, b) => a.y - b.y);
    for (let i = 1; i < endLabels.length; i++) {
      endLabels[i].y = Math.max(endLabels[i].y, endLabels[i - 1].y + 13);
    }
    for (let i = endLabels.length - 1, lim = H - B - 4; i >= 0; i--, lim -= 13) {
      endLabels[i].y = Math.min(endLabels[i].y, lim);
    }
    endLabels.forEach((el) => {
      g += '<text x="' + (W - Rt + 5) + '" y="' + (el.y + 3.5).toFixed(1) + '" fill="' + el.color + '" style="font-size:10px;font-weight:600">' + esc(el.text) + '</text>';
    });

    g += '<line class="hair" id="' + o.id + '-hair" x1="0" x2="0" y1="' + T + '" y2="' + (H - B) + '" visibility="hidden"/>';
    return {
      svg: '<svg class="chart" id="' + o.id + '" viewBox="0 0 ' + W + ' ' + H + '" width="100%" role="img" aria-label="' + esc(o.ariaLabel || '量化图表') + '" tabindex="0">' + g + '</svg>',
      x, y, W, H, L, Rt, n,
    };
  }

  function buildDrawdownSvg(id, W, H, L, Rt, dates, equity) {
    let peak = equity[0] || 1;
    const dd = equity.map((v) => { if (v > peak) peak = v; return peak > 0 ? v / peak - 1 : 0; });
    const T = 6, B = 18, n = dates.length || 1;
    const minDD = Math.min(-0.02, ...dd);
    const sc = niceScale(minDD, 0, 2);
    const x = (i) => L + (n <= 1 ? 0 : (i / (n - 1)) * (W - L - Rt));
    const y = (v) => T + ((0 - v) / (0 - sc.a || 1)) * (H - T - B);
    let g = '';
    sc.ticks.filter((t) => t <= 0).forEach((tk) => {
      const yy = y(tk).toFixed(1);
      g += '<line class="grid-l" x1="' + L + '" x2="' + (W - Rt) + '" y1="' + yy + '" y2="' + yy + '"/>' +
           '<text x="' + (L - 6) + '" y="' + (+yy + 3.5).toFixed(1) + '" text-anchor="end">' + Math.round(tk * 100) + '%</text>';
    });
    const dLine = dd.map((v, i) => (i ? 'L' : 'M') + x(i).toFixed(1) + ' ' + y(v).toFixed(1)).join('');
    const dArea = dLine + 'L' + x(n - 1).toFixed(1) + ' ' + y(0).toFixed(1) + 'L' + x(0).toFixed(1) + ' ' + y(0).toFixed(1) + 'Z';
    g += '<path class="area-dd" d="' + dArea + '"/><path class="line-dd" d="' + dLine + '"/>';
    g += '<line class="hair" id="' + id + '-hair" x1="0" x2="0" y1="' + T + '" y2="' + (H - B) + '" visibility="hidden"/>';
    return {
      svg: '<svg class="chart" id="' + id + '" viewBox="0 0 ' + W + ' ' + H + '" width="100%" role="img" aria-label="动态水下回撤曲线" tabindex="0">' + g + '</svg>',
      x, y, W, H, L, Rt, n, dd,
    };
  }

  function attachChartCrosshair(id, geo, renderHtml) {
    const svg = document.getElementById(id);
    const hair = document.getElementById(id + '-hair');
    if (!svg || !hair) return;
    const tip = document.createElement('div');
    tip.className = 'chart-tip';
    svg.parentElement.appendChild(tip);
    let cur = geo.n - 1;
    const show = (idx) => {
      cur = Math.max(0, Math.min(geo.n - 1, idx));
      const at = geo.x(cur);
      const pctLeft = (at / geo.W) * 100;
      hair.setAttribute('x1', at);
      hair.setAttribute('x2', at);
      hair.setAttribute('visibility', 'visible');
      tip.innerHTML = renderHtml(cur);
      tip.style.left = pctLeft > 62 ? 'auto' : 'calc(' + pctLeft.toFixed(1) + '% + 12px)';
      tip.style.right = pctLeft > 62 ? 'calc(' + (100 - pctLeft).toFixed(1) + '% + 12px)' : 'auto';
      tip.style.opacity = '1';
      tip.style.visibility = 'visible';
    };
    const hide = () => {
      hair.setAttribute('visibility', 'hidden');
      tip.style.opacity = '0';
      tip.style.visibility = 'hidden';
    };
    svg.addEventListener('mousemove', (e) => {
      const r = svg.getBoundingClientRect();
      const relX = ((e.clientX - r.left) / r.width) * geo.W;
      const idx = Math.round(((relX - geo.L) / (geo.W - geo.L - geo.Rt)) * (geo.n - 1));
      show(idx);
    });
    svg.addEventListener('mouseleave', hide);
    svg.addEventListener('blur', hide);
    svg.addEventListener('keydown', (e) => {
      const d = { ArrowLeft: -1, ArrowRight: 1, PageUp: -20, PageDown: 20 }[e.key];
      if (d) { e.preventDefault(); show(cur + d); }
      else if (e.key === 'Escape') hide();
    });
  }

  function openTearSheetModal(X) {
    const r = X.rule, s = X.sum, q = X.quant_metrics || {}, D = X.dates;
    let peak = X.equity[0] || 1;
    const dd = X.equity.map((v) => { if (v > peak) peak = v; return peak > 0 ? v / peak - 1 : 0; });
    const W = 1200, H = 780, dpr = 2;
    const cv = document.createElement('canvas');
    cv.width = W * dpr; cv.height = H * dpr;
    const ctx = cv.getContext('2d');
    ctx.scale(dpr, dpr);
    const font = '"Inter", -apple-system, BlinkMacSystemFont, "PingFang SC", sans-serif';
    const rrect = (x, y, w, h, rad) => {
      ctx.beginPath(); ctx.moveTo(x + rad, y); ctx.arcTo(x + w, y, x + w, y + h, rad);
      ctx.arcTo(x + w, y + h, x, y + h, rad); ctx.arcTo(x, y + h, x, y, rad); ctx.arcTo(x, y, x + w, y, rad); ctx.closePath();
    };
    ctx.fillStyle = '#090D14'; ctx.fillRect(0, 0, W, H);
    rrect(24, 24, W - 48, H - 48, 14); ctx.fillStyle = '#0E141E'; ctx.fill();
    ctx.strokeStyle = '#222E42'; ctx.lineWidth = 1.5; ctx.stroke();

    ctx.fillStyle = '#F1F5F9'; ctx.font = '700 22px ' + font;
    ctx.fillText('AziQuant Pro · ' + (r.template === 'python' ? r.name : (TPL[r.template] + ' · ' + r.code)), 56, 72);
    ctx.fillStyle = '#7B8EA8'; ctx.font = '500 13px ' + font;
    ctx.fillText(r.start + ' ~ ' + r.end + '  |  Capital ¥' + nf0.format(r.cash) + '  |  Mode: ' + (r.adj_mode || 'HFQ').toUpperCase(), 56, 98);

    const kpis = [
      ['NET RETURN', pct(s.ret, true), s.ret >= 0 ? '#F43F5E' : '#10B981'],
      ['CAGR', pct(s.annual, true), s.annual >= 0 ? '#F43F5E' : '#10B981'],
      ['SHARPE / CALMAR', nf2.format(q.sharpe || 0) + ' / ' + nf2.format(q.calmar || 0), '#F1F5F9'],
      ['MAX DRAWDOWN', pct(-s.dd, false), '#10B981'],
      ['WIN RATE / PAYOFF', pct(q.win_rate || 0, false, 1) + ' / ' + (q.payoff_ratio ? nf2.format(q.payoff_ratio) : '—'), '#F1F5F9'],
      ['FRICTION DRAG', '¥' + nf0.format(s.fees + s.slip) + ' (' + pct(q.friction_drag || 0, false, 2) + ')', '#94A3B8'],
    ];
    const gx = 56, gy = 122, gap = 12, cw = (W - 112 - gap * 2) / 3, ch = 74;
    kpis.forEach((k, idx) => {
      const col = idx % 3, row = Math.floor(idx / 3), x0 = gx + col * (cw + gap), y0 = gy + row * (ch + gap);
      rrect(x0, y0, cw, ch, 8); ctx.fillStyle = '#141C29'; ctx.fill();
      ctx.strokeStyle = '#222E42'; ctx.lineWidth = 1; ctx.stroke();
      ctx.fillStyle = '#7B8EA8'; ctx.font = '600 11px ' + font; ctx.fillText(k[0], x0 + 14, y0 + 24);
      ctx.fillStyle = k[2]; ctx.font = '700 22px ' + font; ctx.fillText(k[1], x0 + 14, y0 + 54);
    });

    const bx = 56, by = 296, bw = W - 112, bh = 390, n = D.length || 1;
    rrect(bx, by, bw, bh, 10); ctx.fillStyle = '#111824'; ctx.fill();
    ctx.strokeStyle = '#222E42'; ctx.stroke();
    const px0 = bx + 54, pw = bw - 80, py0 = by + 26, ph = 220;
    const refVals = X.bench ? X.bench.vals : (X.hold && X.hold.equity);
    const allV = X.equity.concat(refVals || []).filter((v) => v != null);
    let lo = Math.min(...allV), hi = Math.max(...allV);
    if (lo === hi) { lo *= 0.9; hi *= 1.1; }
    const ex = (i) => px0 + (n <= 1 ? 0 : (i / (n - 1)) * pw);
    const ey = (v) => py0 + ((hi - v) / (hi - lo)) * ph;

    if (refVals) {
      ctx.strokeStyle = '#64748B'; ctx.lineWidth = 1.5; ctx.setLineDash([5, 4]);
      ctx.beginPath();
      refVals.forEach((v, i) => { if (v != null) { if (i === 0) ctx.moveTo(ex(i), ey(v)); else ctx.lineTo(ex(i), ey(v)); } });
      ctx.stroke(); ctx.setLineDash([]);
    }
    ctx.beginPath();
    X.equity.forEach((v, i) => { if (i === 0) ctx.moveTo(ex(i), ey(v)); else ctx.lineTo(ex(i), ey(v)); });
    ctx.strokeStyle = '#3B82F6'; ctx.lineWidth = 2.4; ctx.stroke();

    const dy0 = by + 272, dh = 86, minDD = Math.min(-0.02, ...dd);
    const dy = (v) => dy0 + ((0 - v) / (0 - minDD)) * dh;
    ctx.beginPath();
    dd.forEach((v, i) => { if (i === 0) ctx.moveTo(ex(i), dy(v)); else ctx.lineTo(ex(i), dy(v)); });
    ctx.strokeStyle = '#10B981'; ctx.lineWidth = 1.6; ctx.stroke();

    ctx.fillStyle = '#7B8EA8'; ctx.font = '500 12px ' + font;
    ctx.fillText('AziQuant Pro · Local DuckDB Quantitative Backtest Engine (Apache-2.0)', 56, H - 46);

    const url = cv.toDataURL('image/png');
    $('#share-img').src = url;
    $('#share-dl').onclick = () => {
      const a = document.createElement('a');
      a.href = url; a.download = 'AziQuant_Report.png'; a.click();
    };
    $('#dlg-share').showModal();
  }

  // =========================================================================
  // 4. 回测归档与对比 (Archive & Side-by-Side Comparison)
  // =========================================================================
  async function renderRecords() {
    setHead(
      '回测报告归档与多策略对比',
      '本地持久化回测快照 · 勾选任意两份报告执行净值与指标并排核对',
      '<a class="btn primary" href="#/rules">' + ic('code') + '新建回测</a>'
    );
    if (!S.records) {
      $('#content').innerHTML = '<div class="panel cmp-empty"><p class="xs muted">正在读取归档目录…</p></div>';
      try {
        const d = await call('/api/records');
        S.records = d.records; S.bad = d.bad; S.app.records = d.records.length;
      } catch (e) {
        $('#content').innerHTML = '<div class="panel cmp-empty"><div class="err">' + ic('alert') + '<span>' + esc(e.message) + '</span></div></div>';
        return;
      }
      if (route() !== 'records') return;
    }

    const R = S.records;
    S.picked = S.picked.filter((id) => R.some((x) => x.id === id));
    const listHtml = R.length
      ? '<ul class="recs">' + R.map((x) => {
          const k = S.picked.indexOf(x.id), off = S.picked.length >= 2 && k < 0;
          const title = x.rule.template === 'python' ? x.rule.name : (TPL[x.rule.template] + ' · ' + x.rule.code);
          return '<li class="rec' + (k >= 0 ? ' picked' : '') + '">' +
            '<input type="checkbox" id="cb-' + x.id + '" data-pick="' + x.id + '"' + (k >= 0 ? ' checked' : '') + (off ? ' disabled' : '') + '>' +
            '<label class="r-name" for="cb-' + x.id + '">' + esc(title) + '</label>' +
            '<span class="r-meta">Net ' + pct(x.sum.ret, true, 1) + ' · CAGR ' + pct(x.sum.annual, true, 1) + ' · MaxDD ' + pct(-x.sum.dd, false, 1) + '</span>' +
            '<span class="r-meta">' + esc(x.rule.start + ' ~ ' + x.rule.end) + ' · ¥' + nf0.format(x.rule.cash) + '</span>' +
            '<span class="r-acts"><button class="btn sm" type="button" data-open="' + x.id + '">打开报告</button></span>' +
            '<button class="btn sm ghost r-del" type="button" data-del-rec="' + x.id + '" aria-label="删除归档">' + ic('trash') + '</button>' +
          '</li>';
        }).join('') + '</ul>'
      : '<div class="panel-b"><p class="xs muted">暂无已归档报告。在「回测终端」点击右上角「归档结果」即可持久化保存。</p></div>';

    const two = S.picked.map((id) => S.full[id]);
    const cmpHtml = S.picked.length < 2
      ? '<div class="panel cmp-empty"><p class="small">在左侧勾选 2 份归档报告，执行净值曲线与绩效指标并排对比。</p></div>'
      : two.every(Boolean)
        ? renderCompareMatrix(two)
        : '<div class="panel cmp-empty"><p class="xs muted">正在加载对比快照…</p></div>';

    $('#content').innerHTML =
      '<div class="rec-grid">' +
        '<section class="panel"><div class="panel-h"><h2 class="grow">本地归档列表 (' + R.length + ')</h2><span class="hint">已选 ' + S.picked.length + '/2</span></div>' + listHtml + '</section>' +
        '<div>' + cmpHtml + '</div>' +
      '</div>';

    const c = $('#content');
    c.onchange = async (e) => {
      const id = e.target.dataset.pick;
      if (!id) return;
      S.picked = e.target.checked ? S.picked.concat(id).slice(0, 2) : S.picked.filter((x) => x !== id);
      if (!S.full[id]) {
        try { S.full[id] = await call('/api/record?id=' + id); } catch (err) { oops(err); }
      }
      renderRecords();
    };
    c.onclick = async (e) => {
      const op = e.target.closest('[data-open]');
      if (op) {
        const id = op.dataset.open;
        const full = S.full[id] || (S.full[id] = await call('/api/record?id=' + id));
        openBacktestResult(full);
        return;
      }
      const dl = e.target.closest('[data-del-rec]');
      if (dl) {
        const id = dl.dataset.delRec;
        await call('/api/records/delete', { id });
        S.records = S.records.filter((x) => x.id !== id);
        S.app.records = S.records.length;
        delete S.full[id];
        renderRecords();
        toast('已移除归档', {
          label: '撤销',
          run: async () => {
            await call('/api/records/restore', { id });
            S.records = null;
            renderRecords();
          },
        });
      }
    };
  }

  function renderCompareMatrix(two) {
    const dates = [...new Set(two[0].dates.concat(two[1].dates))].sort();
    const vals = two.map((X) => {
      const mp = new Map(X.dates.map((d, i) => [d, X.equity[i]]));
      return dates.map((d) => (mp.has(d) ? mp.get(d) : null));
    });
    const ch = buildSvgChart({
      id: 'cmp-svg', w: 800, h: 210, L: 58, Rt: 66, dates, ticks: 4,
      series: [
        { vals: vals[0], color: 'var(--series-1)', w: 2, label: 'A' },
        { vals: vals[1], color: 'var(--series-2)', dash: '5 3', w: 2, label: 'B' },
      ],
      yfmt: wan,
      ariaLabel: '双策略净值对比曲线',
    });
    const row = (lbl, fn) => '<tr><td>' + esc(lbl) + '</td><td class="n num">' + fn(two[0]) + '</td><td class="n num">' + fn(two[1]) + '</td></tr>';
    return '<div style="display:flex;flex-direction:column;gap:12px">' +
      '<section class="panel"><div class="panel-h"><h2>并排绩效矩阵</h2></div>' +
        '<table class="grid"><thead><tr><th>指标</th><th class="n">A · ' + esc(two[0].rule.name) + '</th><th class="n">B · ' + esc(two[1].rule.name) + '</th></tr></thead><tbody>' +
          row('净收益率 (Net Return)', (X) => pct(X.sum.ret, true)) +
          row('年化收益率 (CAGR)', (X) => pct(X.sum.annual, true)) +
          row('最大回撤 (MaxDD)', (X) => pct(-X.sum.dd, false)) +
          row('成交委托笔数', (X) => nf0.format(X.sum.trades)) +
          row('双边摩擦总损耗', (X) => '¥' + nf0.format(X.sum.fees + X.sum.slip)) +
        '</tbody></table></section>' +
      '<section class="panel"><div class="panel-h"><h2>资金净值叠加轨迹</h2></div><div class="plot-box">' + ch.svg + '</div></section>' +
    '</div>';
  }

  // ---------- 全局快捷键 ----------
  document.addEventListener('keydown', (e) => {
    if (!(e.metaKey || e.ctrlKey) || e.altKey || $('dialog[open]')) return;
    if (/^[1-4]$/.test(e.key)) {
      e.preventDefault();
      location.hash = '#/' + ROUTES[+e.key - 1];
      return;
    }
    if (e.key === 'Enter' && route() === 'rules' && !e.isComposing) {
      e.preventDefault();
      const go = $('#go');
      if (go && !go.disabled) go.click();
      return;
    }
    if (e.key.toLowerCase() === 's') {
      if (route() === 'rules' && S.mode === 'py' && $('#py-save-ws')) {
        e.preventDefault();
        $('#py-save-ws').click();
      } else if (route() === 'results' && $('#save-rec')) {
        e.preventDefault();
        $('#save-rec').click();
      }
    }
  });

  // ---------- 启动引导 ----------
  async function boot() {
    const initialHash = location.hash;
    try {
      S.app = await call('/api/state');
      S.error = null;
      $('#version').textContent = 'v' + S.app.version;
      if (!S.app.tables.length) {
        // 全新空工作区首次打开：30 秒开箱即跑，自动完成内置 <2MB ODS Parquet 6 项绿灯校验、HFQ 落盘与示范回测预热
        try {
          const demo = await call('/api/demo/bootstrap', {});
          S.pipe.path = demo.inspected.path;
          S.pipe.inspected = demo.inspected;
          S.pipe.mapping = Object.assign({}, demo.inspected.mapping);
          S.pipe.validation = demo.validation;
          S.pipe.materialized = demo.materialized;
          S.app = await call('/api/state');
          S.cfg.sample = false;
          S.cfg.code = '300750.SZ';
          S.cfg.benchmark = '000300.SH';
          if (demo.validation.min_date && demo.validation.max_date) {
            S.cfg.start = demo.validation.min_date;
            S.cfg.end = demo.validation.max_date;
          }
          if (demo.result) {
            S.result = demo.result;
            S.activeCode = demo.result.primary_code || demo.result.rule.code || '300750.SZ';
            S.codeBarsCache = {};
            if (S.activeCode && demo.result.bars && demo.result.bars.length) {
              S.codeBarsCache[S.activeCode] = {
                bars: demo.result.bars,
                raw_bars: demo.result.raw_bars || demo.result.bars,
                factors: demo.result.factors || [],
              };
            }
            if (!initialHash) {
              history.replaceState(null, '', location.pathname + '#/results');
            }
          }
        } catch (demoErr) {
          // 降级为普通空载页，不阻塞主界面
        }
      }
      if (hasOwnDaily()) S.cfg.sample = false;
      if (S.app.pipeline_sources && S.app.pipeline_sources.length && !S.pipe.path) {
        S.pipe.path = S.app.pipeline_sources[0].path;
      }
    } catch (e) {
      S.error = e.message;
    }
    if (!location.hash) history.replaceState(null, '', location.pathname + '#/data');
    render();
    if (S.app && S.app.job) {
      const job = await followJob(S.app.job);
      if (job.kind === 'import') S.report = job.status === 'done' ? job.result : { error: job.error };
      render();
    }
  }

  applyThemeBtn();
  boot();
})();
