/* 知数回测 设计稿：示例数据生成 + 规则回测 + 体检。所有数字都是编出来的示例。 */
(function (g) {
  'use strict';

  // ---------- 示例数据 ----------
  function rng(seed) {
    let a = seed >>> 0;
    return function () {
      a = (a + 0x6d2b79f5) >>> 0;
      let t = a;
      t = Math.imul(t ^ (t >>> 15), t | 1);
      t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }
  function pad(n) { return n < 10 ? '0' + n : '' + n; }
  function tradingDays(from, to) {
    const out = [];
    const d = new Date(Date.UTC(from[0], from[1] - 1, from[2]));
    const end = Date.UTC(to[0], to[1] - 1, to[2]);
    while (d.getTime() <= end) {
      const wd = d.getUTCDay(), m = d.getUTCMonth() + 1, day = d.getUTCDate();
      const holiday = (m === 10 && day <= 7) || (m === 2 && day >= 10 && day <= 16) || (m === 1 && day === 1) || (m === 5 && day <= 3);
      if (wd !== 0 && wd !== 6 && !holiday) out.push(d.getUTCFullYear() + '-' + pad(m) + '-' + pad(day));
      d.setUTCDate(day + 1);
    }
    return out;
  }
  const roundTo = (x, step) => Math.round(x / step) * step;

  function makeSeries(o) {
    const rand = rng(o.seed);
    const dates = tradingDays([2021, 1, 4], [2025, 12, 31]);
    const n = dates.length;
    const S = { name: o.name, kind: o.kind, limit: o.limit, tick: o.tick, lot: o.lot, mult: o.mult || 1,
      dates, open: [], high: [], low: [], close: [], vol: [], susp: [] };
    let p = o.start;
    const R = (x) => +roundTo(x, o.tick).toFixed(4);
    for (let i = 0; i < n; i++) {
      const z = (rand() + rand() + rand() - 1.5) * 1.2;
      let ret = o.drift(i / n) / 252 + z * o.vol / Math.sqrt(252);
      if (o.limit) ret = Math.max(-o.limit * 0.95, Math.min(o.limit * 0.95, ret));
      const op = R(p * (1 + (rand() - 0.5) * o.vol * 0.25));
      const c = R(p * (1 + ret));
      S.open.push(op); S.close.push(c);
      S.high.push(R(Math.max(op, c) * (1 + rand() * o.vol * 0.2)));
      S.low.push(R(Math.min(op, c) * (1 - rand() * o.vol * 0.2)));
      S.vol.push(Math.round((800 + rand() * 900 + (Math.abs(ret) > 0.03 ? 1800 : 0)) * 1000));
      S.susp.push(false);
      p = c;
    }
    return S;
  }
  // 1 分钟示例：5 个交易日，每天 240 根
  function makeMinute(o) {
    const rand = rng(o.seed), R = (x) => +roundTo(x, o.tick).toFixed(4);
    const S = { name: o.name, kind: o.kind, limit: o.limit, tick: o.tick, lot: 1, mult: o.mult, minute: true,
      dates: [], open: [], high: [], low: [], close: [], vol: [], susp: [] };
    let p = o.start, drift = 0;
    o.days.forEach((d) => {
      for (let k = 0; k < 240; k++) {
        const t = k < 120 ? 571 + k : 661 + k; // 09:31 到 11:30，13:01 到 15:00
        drift = drift * 0.97 + (rand() - 0.5) * 0.00016;
        const op = R(p * (1 + (rand() - 0.5) * 0.0002)), c = R(p * (1 + drift + (rand() + rand() - 1) * 0.0005));
        S.dates.push(d + ' ' + pad(Math.floor(t / 60)) + ':' + pad(t % 60));
        S.open.push(op); S.close.push(c);
        S.high.push(R(Math.max(op, c) * (1 + rand() * 0.0003))); S.low.push(R(Math.min(op, c) * (1 - rand() * 0.0003)));
        S.vol.push(Math.round(100 + rand() * 400)); S.susp.push(false);
        p = c;
      }
    });
    return S;
  }
  function setLimitUp(s, i) {
    const lim = +roundTo(s.close[i - 1] * (1 + s.limit), s.tick).toFixed(4);
    s.open[i] = s.high[i] = s.low[i] = s.close[i] = lim;
  }
  function setSuspend(s, i, days) {
    for (let k = 0; k < days; k++) {
      const j = i + k, prev = s.close[j - 1];
      s.open[j] = s.high[j] = s.low[j] = s.close[j] = prev; s.vol[j] = 0; s.susp[j] = true;
    }
  }

  // 每类标的默认的费用。滑点：股票/ETF/可转债按成交价的 0.1%，期货按 1 跳。
  const FEES = {
    '股票': { rate: 0.00025, min: 5, stamp: 0.0005, slip: 0.001, slipTicks: 0 },
    'ETF': { rate: 0.00025, min: 5, stamp: 0, slip: 0.001, slipTicks: 0 },
    '可转债': { rate: 0.0001, min: 1, stamp: 0, slip: 0.001, slipTicks: 0 },
    '股指期货': { rate: 0.000023, min: 0, stamp: 0, slip: 0, slipTicks: 1 },
  };

  function buildData() {
    const A = makeSeries({ name: '示例股票 A', kind: '股票', seed: 132, start: 3.42, vol: 0.26, limit: 0.1, tick: 0.001, lot: 100,
      drift: (x) => (x < 0.18 ? 0.55 : x < 0.38 ? -0.45 : x < 0.6 ? 0.25 : x < 0.78 ? -0.1 : 0.4) });
    const B = makeSeries({ name: '示例股票 B', kind: '股票', seed: 21, start: 18.6, vol: 0.34, limit: 0.1, tick: 0.01, lot: 100,
      drift: (x) => (x < 0.3 ? -0.2 : x < 0.7 ? 0.3 : -0.05) });
    const C = makeSeries({ name: '示例股票 C', kind: '股票', seed: 33, start: 7.9, vol: 0.26, limit: 0.1, tick: 0.01, lot: 100,
      drift: (x) => 0.06 + Math.sin(x * 9) * 0.3 });
    const E = makeSeries({ name: '示例 ETF', kind: 'ETF', seed: 44, start: 1.236, vol: 0.2, limit: 0.1, tick: 0.001, lot: 100,
      drift: (x) => (x < 0.4 ? -0.15 : 0.18) });
    const CB = makeSeries({ name: '示例可转债', kind: '可转债', seed: 66, start: 118.2, vol: 0.18, limit: 0.2, tick: 0.001, lot: 10,
      drift: (x) => (x < 0.5 ? 0.05 : 0.12) });
    const F = makeSeries({ name: '示例股指期货（主力连续）', kind: '股指期货', seed: 55, start: 3820, vol: 0.2, limit: 0.1, tick: 0.2, lot: 1, mult: 300,
      drift: (x) => (x < 0.35 ? -0.22 : x < 0.6 ? 0.05 : 0.15) });
    const I = makeSeries({ name: '示例指数', kind: '指数', seed: 77, start: 3520, vol: 0.18, limit: 0, tick: 0.01, lot: 1,
      drift: (x) => (x < 0.35 ? -0.12 : x < 0.6 ? 0.05 : 0.15) });
    // 在示例股票 A 上放一次「开盘涨停买不进」和一段「停牌」，让结果页能看到这两种标记
    const base = run({ series: A, template: 'maCross', params: TEMPLATES.maCross.defaults, capital: 10000 });
    const buys = base.trades.filter((t) => t.side === 'buy');
    const sells = base.trades.filter((t) => t.side === 'sell');
    if (buys[3]) setLimitUp(A, buys[3].i);
    if (sells[6]) setSuspend(A, sells[6].i, 3);
    // 用户自己导入的表格：只有 2023-01-03 到 2025-06-30 这一段
    const D0 = makeSeries({ name: '示例股票 D', kind: '股票', seed: 88, start: 9.6, vol: 0.28, limit: 0.1, tick: 0.01, lot: 100,
      drift: (x) => 0.1 - Math.cos(x * 7) * 0.2 });
    const a = D0.dates.indexOf('2023-01-03'), b = D0.dates.indexOf('2025-06-30') + 1;
    const D = Object.assign({}, D0);
    ['dates', 'open', 'high', 'low', 'close', 'vol', 'susp'].forEach((k) => (D[k] = D0[k].slice(a, b)));
    const FM = makeMinute({ name: '示例股指期货（1 分钟）', kind: '股指期货', seed: 91, start: F.close[F.close.length - 6], limit: 0.1, tick: 0.2, mult: 300, days: F.dates.slice(-5) });
    const all = [A, B, C, D, E, CB, F, FM, I];
    const byName = {}; all.forEach((s) => (byName[s.name] = s));
    return { all, byName };
  }

  // ---------- 规则模板 ----------
  function sma(arr, w, i) {
    if (i < w - 1) return null;
    let s = 0; for (let k = i - w + 1; k <= i; k++) s += arr[k]; return s / w;
  }
  function maxOf(arr, w, i) { if (i < w) return null; let m = -Infinity; for (let k = i - w; k < i; k++) m = Math.max(m, arr[k]); return m; }
  function minOf(arr, w, i) { if (i < w) return null; let m = Infinity; for (let k = i - w; k < i; k++) m = Math.min(m, arr[k]); return m; }
  function cross(s, a, b, i, dir) {
    const a0 = sma(s.close, a, i - 1), b0 = sma(s.close, b, i - 1), a1 = sma(s.close, a, i), b1 = sma(s.close, b, i);
    if (a0 == null || b0 == null) return false;
    return dir === 'up' ? a0 <= b0 && a1 > b1 : a0 >= b0 && a1 < b1;
  }
  const DIR = { up: '向上穿过', down: '向下穿过' };

  // num：数字参数，会参与「参数改一点点」那一项体检
  const TEMPLATES = {
    maCross: {
      name: '均线交叉', blurb: '短的平均价穿过长的平均价时买卖',
      defaults: { fast: 5, buyDir: 'up', slow: 20, sellDir: 'down', hold: 30 }, num: ['fast', 'slow', 'hold'],
      validate: (p) => (p.fast >= p.slow ? { field: 'fast', msg: '短均线的天数要比长均线小。现在是 ' + p.fast + ' 天和 ' + p.slow + ' 天。' } : null),
      decide(s, i, st, p) {
        if (!st.holding) return cross(s, p.fast, p.slow, i, p.buyDir) ? { side: 'buy', why: p.fast + ' 日线' + DIR[p.buyDir] + ' ' + p.slow + ' 日线' } : null;
        if (cross(s, p.fast, p.slow, i, p.sellDir)) return { side: 'sell', why: p.fast + ' 日线' + DIR[p.sellDir] + ' ' + p.slow + ' 日线' };
        if (st.held >= p.hold) return { side: 'sell', why: '已经拿满 ' + p.hold + ' 天' };
        return null;
      },
      lines: (p) => [{ w: p.fast, label: p.fast + ' 日均线' }, { w: p.slow, label: p.slow + ' 日均线' }],
    },
    grid: {
      name: '网格', blurb: '跌一截买一份，涨一截卖一份',
      defaults: { down: 3, up: 3, max: 10 }, num: ['down', 'up', 'max'], longOnly: true,
      validate: (p) => (p.max < 2 ? { field: 'max', msg: '最多份数至少是 2。' } : null),
      decide(s, i, st, p, cap) {
        if (st.ref == null) { st.ref = s.close[i]; return null; }
        const c = s.close[i];
        if (st.units < p.max && c <= st.ref * (1 - p.down / 100)) return { side: 'buy', money: cap / p.max, why: '收盘价比上一次成交价跌了 ' + p.down + '% 以上' };
        if (st.units > 0 && c >= st.ref * (1 + p.up / 100)) return { side: 'sell', one: true, why: '收盘价比上一次成交价涨了 ' + p.up + '% 以上' };
        return null;
      },
      lines: () => [],
    },
    dca: {
      name: '定期定额', blurb: '隔一段时间买一点，一直不卖',
      defaults: { every: 20, money: 1000 }, num: ['every', 'money'], longOnly: true,
      validate: (p) => (p.money < 100 ? { field: 'money', msg: '每次至少买 100 元。' } : null),
      decide(s, i, st, p) {
        st.k = (st.k || 0) + 1;
        return (st.k - 1) % p.every === 0 ? { side: 'buy', money: p.money, why: '又到了每 ' + p.every + ' 个交易日买一次的日子' } : null;
      },
      lines: () => [],
    },
    breakout: {
      name: '突破新高', blurb: '创新高时买，跌破近期低点时卖',
      defaults: { high: 20, low: 10 }, num: ['high', 'low'], validate: () => null,
      decide(s, i, st, p) {
        if (!st.holding) { const m = maxOf(s.close, p.high, i); return m != null && s.close[i] > m ? { side: 'buy', why: '收盘价比前 ' + p.high + ' 天都高' } : null; }
        const m = minOf(s.close, p.low, i); return m != null && s.close[i] < m ? { side: 'sell', why: '收盘价比前 ' + p.low + ' 天都低' } : null;
      },
      lines: () => [],
    },
    aboveMa: {
      name: '站上均线', blurb: '在均线上方拿着，下方空着',
      defaults: { w: 60 }, num: ['w'], validate: () => null,
      decide(s, i, st, p) {
        const m = sma(s.close, p.w, i); if (m == null) return null;
        if (!st.holding && s.close[i] > m) return { side: 'buy', why: '收盘价在 ' + p.w + ' 日均线上方' };
        if (st.holding && s.close[i] < m) return { side: 'sell', why: '收盘价跌到 ' + p.w + ' 日均线下方' };
        return null;
      },
      lines: (p) => [{ w: p.w, label: p.w + ' 日均线' }],
    },
    meanRevert: {
      name: '跌离均线', blurb: '比均线低很多时买，回到均线时卖',
      defaults: { w: 20, pct: 5 }, num: ['w', 'pct'], validate: () => null,
      decide(s, i, st, p) {
        const m = sma(s.close, p.w, i); if (m == null) return null;
        if (!st.holding && s.close[i] < m * (1 - p.pct / 100)) return { side: 'buy', why: '收盘价比 ' + p.w + ' 日均线低 ' + p.pct + '% 以上' };
        if (st.holding && s.close[i] >= m) return { side: 'sell', why: '收盘价回到 ' + p.w + ' 日均线' };
        return null;
      },
      lines: (p) => [{ w: p.w, label: p.w + ' 日均线' }],
    },
    dip: {
      name: '连跌几天', blurb: '连着跌几天后买，拿几天就卖',
      defaults: { n: 3, hold: 5 }, num: ['n', 'hold'], validate: () => null,
      decide(s, i, st, p) {
        if (!st.holding) { if (i < p.n) return null; for (let k = i - p.n + 1; k <= i; k++) if (!(s.close[k] < s.close[k - 1])) return null; return { side: 'buy', why: '已经连着跌了 ' + p.n + ' 天' }; }
        return st.held >= p.hold ? { side: 'sell', why: '已经拿满 ' + p.hold + ' 天' } : null;
      },
      lines: () => [],
    },
    volume: {
      name: '放量上涨', blurb: '成交量突然变大又上涨时买',
      defaults: { w: 20, x: 2, hold: 10 }, num: ['w', 'x', 'hold'], validate: () => null,
      decide(s, i, st, p) {
        if (!st.holding) { const m = sma(s.vol, p.w, i - 1); return m && s.vol[i] >= m * p.x && s.close[i] > s.close[i - 1] ? { side: 'buy', why: '成交量是前 ' + p.w + ' 天平均的 ' + p.x + ' 倍以上，而且收盘上涨' } : null; }
        return st.held >= p.hold ? { side: 'sell', why: '已经拿满 ' + p.hold + ' 天' } : null;
      },
      lines: () => [],
    },
    stopTp: {
      name: '止盈止损', blurb: '涨够了或跌多了就卖',
      defaults: { tp: 10, sl: 5, wait: 5 }, num: ['tp', 'sl', 'wait'], validate: () => null,
      decide(s, i, st, p) {
        if (!st.holding) return st.idle == null || st.idle >= p.wait ? { side: 'buy', why: st.idle == null ? '开始的第一天' : '卖出后已经等了 ' + p.wait + ' 天' } : null;
        const r = (s.close[i] / st.cost - 1) * st.dir;
        if (r >= p.tp / 100) return { side: 'sell', why: '比成交价多赚了 ' + p.tp + '% 以上' };
        if (r <= -p.sl / 100) return { side: 'sell', why: '比成交价多亏了 ' + p.sl + '% 以上' };
        return null;
      },
      lines: () => [],
    },
    buyHold: {
      name: '一直拿着', blurb: '第一天买入，之后什么都不做',
      defaults: {}, num: [], validate: () => null,
      decide(s, i, st) { if (st.holding || st.done) return null; st.done = true; return { side: 'buy', why: '开始的第一天' }; },
      lines: () => [],
    },
  };

  // ---------- 回测 ----------
  // side: 'long' 做多（默认），'short' 做空，只对股指期货开放
  function feeOf(amount, isClose, fee) {
    const c = Math.max(fee.min, amount * fee.rate);
    const t = isClose ? amount * fee.stamp : 0;
    return Math.round((c + t) * 100) / 100;
  }
  function slipPx(s, px, worse, fee) {
    const d = fee.slipTicks ? fee.slipTicks * s.tick : px * fee.slip;
    return +roundTo(px + (worse ? d : -d), s.tick).toFixed(4);
  }

  function run(cfg) {
    const s = cfg.series, tpl = TEMPLATES[cfg.template], p = cfg.params;
    const fee = cfg.fee || FEES[s.kind] || FEES['股票'];
    const dir = cfg.side === 'short' && s.kind === '股指期货' && !tpl.longOnly ? -1 : 1;
    const unit = s.lot * s.mult; // 一手是多少份
    const s0 = cfg.from == null ? 0 : cfg.from, s1 = cfg.to == null ? s.dates.length - 1 : cfg.to;
    let cash = cfg.capital, pos = 0; // pos：带正负号的份数
    const lots = [];
    const st = { holding: false, held: 0, units: 0, ref: null, idle: null, cost: 0, dir };
    const trades = [], events = [], pairs = [], equity = [];
    let pending = null, feesPaid = 0;
    for (let i = s0; i <= s1; i++) {
      if (pending) {
        const raw = s.open[i];
        const openSide = pending.side === 'buy';
        const actBuy = openSide ? dir > 0 : dir < 0; // 实际是买进还是卖出
        if (s.susp[i]) {
          if (!pending.flagged) events.push({ type: 'suspend', i, side: pending.side, sig: pending.i, why: pending.why });
          pending.flagged = true;
        } else if (actBuy && s.limit && s.kind !== 'ETF' && i > 0 && raw >= +roundTo(s.close[i - 1] * (1 + s.limit), s.tick).toFixed(4) - s.tick / 2) {
          events.push({ type: 'limitup', i, side: pending.side, sig: pending.i, why: pending.why, px: raw });
          pending = null;
        } else if (openSide) {
          const px = slipPx(s, raw, actBuy, fee);
          const budget = pending.money ? Math.min(pending.money, cash) : cash;
          let n = Math.floor(budget / (px * unit));
          while (n > 0 && n * px * unit + feeOf(n * px * unit, false, fee) > budget + 1e-9) n -= 1;
          if (n > 0) {
            const q = n * unit, amt = q * px, f = feeOf(amt, false, fee);
            cash -= amt * dir + f; pos += q * dir; feesPaid += f;
            lots.push({ q, px, fpu: f / q, i });
            trades.push({ side: 'buy', i, sig: pending.i, px, raw, q, n, fee: f, why: pending.why, dir });
            st.holding = true; st.held = 0; st.units += 1; st.ref = px; st.cost = px;
          } else events.push({ type: 'nocash', i, side: 'buy', sig: pending.i, why: pending.why, px });
          pending = null;
        } else {
          const q = pending.one && lots.length ? lots[0].q : Math.abs(pos);
          if (q > 0) {
            const px = slipPx(s, raw, actBuy, fee);
            const amt = q * px, f = feeOf(amt, true, fee);
            cash += amt * dir - f; pos -= q * dir; feesPaid += f;
            let left = q; const fpu = f / q;
            while (left > 0 && lots.length) {
              const L = lots[0], m = Math.min(left, L.q);
              pairs.push({ buy: L.i, sell: i, q: m, pnl: (px - L.px) * m * dir - (L.fpu + fpu) * m });
              L.q -= m; left -= m; if (L.q === 0) lots.shift();
            }
            trades.push({ side: 'sell', i, sig: pending.i, px, raw, q, n: q / unit, fee: f, why: pending.why, dir });
            st.units = pending.one ? Math.max(0, st.units - 1) : 0;
            st.ref = px;
            if (pos === 0) { st.holding = false; st.idle = 0; }
          }
          pending = null;
        }
      }
      if (st.holding) st.held += 1; else if (st.idle != null) st.idle += 1;
      if (!pending && i < s1) {
        const d = tpl.decide(s, i, st, p, cfg.capital);
        if (d) pending = Object.assign({ i }, d);
      }
      equity.push(cash + pos * s.close[i]);
    }
    const final = equity[equity.length - 1];
    let peak = equity[0], pk = 0, best = 0, bp = 0, bt = 0;
    for (let k = 0; k < equity.length; k++) {
      if (equity[k] > peak) { peak = equity[k]; pk = k; }
      const dd = (peak - equity[k]) / peak;
      if (dd > best) { best = dd; bp = pk; bt = k; }
    }
    const n = s1 - s0 + 1;
    return {
      from: s0, to: s1, capital: cfg.capital, final, ret: final / cfg.capital - 1,
      annual: Math.pow(Math.max(final, 1) / cfg.capital, 252 / n) - 1, days: n,
      dd: best, ddFrom: s0 + bp, ddTo: s0 + bt, dir, unit,
      trades, events, pairs, equity, fees: feesPaid, holdingAtEnd: pos !== 0,
      completed: new Set(pairs.map((x) => x.buy)).size,
    };
  }

  // 对照：同一标的第一天开盘买入一直拿着。期货按做多主力连续、1 倍合约价值算。
  function buyHoldRun(cfg) {
    return run(Object.assign({}, cfg, { template: 'buyHold', params: {}, side: 'long' }));
  }

  // 一手按全额算要多少钱
  function lotCost(s, i) { return s.open[i] * s.lot * s.mult; }

  // ---------- 体检 ----------
  function nudge(v) { const d = Math.max(1, Math.round(v * 0.2)); return [v - d, v + d].filter((x) => x >= 1); }

  function health(cfg, res) {
    const tpl = TEMPLATES[cfg.template];
    const fut = cfg.series.kind === '股指期货';
    const made = res.ret > 0;
    const out = [];
    // 1
    const bh = buyHoldRun(cfg);
    const self = cfg.template === 'buyHold';
    out.push({
      key: 'bh', title: '跑赢一直拿着不动了吗',
      state: self ? 'na' : res.ret >= bh.ret ? 'pass' : 'fail',
      text: self ? '这条规则本身就是一直拿着不动，没有可比的。' : '总收益：这条规则 ' + pct(res.ret, true) + '，一直拿着 ' + pct(bh.ret, true) + '。' + (fut ? '两边都是 1 手。' : ''),
      rows: self ? null : [['总收益', pct(res.ret, true), pct(bh.ret, true)], ['最多从高点回落', pct(res.dd), pct(bh.dd)]],
      how: (fut ? '股指期货的对照是：第一天开盘同样做多 1 手主力连续合约，合约价值不超过本金，一直拿到最后。' : '同一标的、同一段时间、同样的本金和费用，第一天开盘买入，一直拿到最后。') +
        '比总收益：规则的总收益不低于它，算通过。最多回落一起列出来，方便对比，不参与判断。',
      bh,
    });
    // 2
    const nP = res.completed;
    const pr = res.pairs.slice().sort((a, b) => b.pnl - a.pnl);
    const rest = pr.slice(3).reduce((a, b) => a + b.pnl, 0);
    out.push({
      key: 'top3', title: '去掉赚得最多的三笔，还剩多少',
      state: !made ? 'na' : nP < 10 ? 'few' : rest > 0 ? 'pass' : 'fail',
      text: !made ? '原来的结果没有赚钱，这一项没法算。' : nP < 10 ? '完整的买卖只有 ' + nP + ' 笔，不到 10 笔，算不出可靠的结论。' :
        '一共 ' + nP + ' 笔完整买卖。去掉赚得最多的 3 笔，剩下的合计 ' + money(rest, true) + ' 元。',
      how: '把买和卖配成一笔笔完整交易（先买的先卖）。去掉盈利最多的 3 笔，剩下的合计盈亏大于 0，算通过。完整交易少于 10 笔，算样本不足。原结果没赚钱，算不适用。',
    });
    // 3
    const variants = [];
    tpl.num.forEach((k) => nudge(cfg.params[k]).forEach((v) => {
      const p2 = Object.assign({}, cfg.params, { [k]: v });
      if (tpl.validate(p2)) return;
      variants.push({ k, v, ret: run(Object.assign({}, cfg, { params: p2 })).ret });
    }));
    const lost = variants.filter((v) => v.ret <= 0);
    let st3, t3;
    if (!tpl.num.length) { st3 = 'na'; t3 = '这条规则没有可以改的数字。'; }
    else if (!made) { st3 = 'na'; t3 = '原来的结果没有赚钱，这一项没法算。'; }
    else if (!lost.length) { st3 = 'pass'; t3 = '改了 ' + variants.length + ' 次，每次都赚钱，总收益在 ' + pct(Math.min(...variants.map((v) => v.ret)), true) + ' 到 ' + pct(Math.max(...variants.map((v) => v.ret)), true) + ' 之间。'; }
    else { st3 = 'fail'; t3 = '改了 ' + variants.length + ' 次，有 ' + lost.length + ' 次没赚钱。'; }
    out.push({ key: 'param', title: '参数改一点点，结果还在吗', state: st3, text: t3, variants,
      how: '每个数字分别加减 20%（取整，至少变 1），一次只改一个，全部重跑。原结果赚钱、改动后的结果也都赚钱，算通过。原结果没赚钱，算不适用。' });
    // 4
    const n = res.days, mid = res.from + Math.floor(n / 2);
    let st4, t4, halves = null;
    if (n < 2 * 244) { st4 = 'few'; t4 = '整段只有大约 ' + (n / 244).toFixed(1) + ' 年，不到 2 年，算不出可靠的结论。'; }
    else {
      const a = run(Object.assign({}, cfg, { from: res.from, to: mid - 1 }));
      const b = run(Object.assign({}, cfg, { from: mid, to: res.to }));
      halves = [a, b];
      if (a.completed < 3 || b.completed < 3) { st4 = 'few'; t4 = '前一半有 ' + a.completed + ' 笔完整买卖，后一半有 ' + b.completed + ' 笔。有一半不到 3 笔，算不出可靠的结论。'; }
      else { st4 = a.ret > 0 && b.ret > 0 ? 'pass' : 'fail'; t4 = '前一半 ' + pct(a.ret, true) + '，后一半 ' + pct(b.ret, true) + '。'; }
    }
    out.push({ key: 'half', title: '换一段时间，还行吗', state: st4, text: t4, halves, mid,
      how: '把时间段按交易日分成前后两半，各自从本金重新跑。两半都赚钱，算通过。整段不足 2 年，或者有一半的完整交易少于 3 笔，算样本不足。' });
    // 5
    const f0 = cfg.fee || FEES[cfg.series.kind];
    const f2 = { rate: f0.rate * 2, min: f0.min * 2, stamp: f0.stamp * 2, slip: f0.slip * 2, slipTicks: f0.slipTicks * 2 };
    const r5 = run(Object.assign({}, cfg, { fee: f2 }));
    out.push({ key: 'fee', title: '交易成本翻倍，还剩多少',
      state: !made ? 'na' : r5.ret > 0 ? 'pass' : 'fail',
      text: !made ? '原来的结果没有赚钱，这一项没法算。' : '成本翻倍后总收益 ' + pct(r5.ret, true) + '（原来 ' + pct(res.ret, true) + '）。',
      how: (f0.stamp ? '佣金比例、最低佣金、印花税和滑点' : '佣金比例、最低佣金和滑点') + '全部翻倍，重跑。仍然赚钱，算通过。原结果没赚钱，算不适用。' });
    const checkable = out.filter((c) => c.state === 'pass' || c.state === 'fail');
    return { items: out, made, n: checkable.length, passed: checkable.filter((c) => c.state === 'pass').length };
  }

  // ---------- 格式 ----------
  const nf0 = new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 0 });
  function pct(x, signed) { const v = Math.abs(x * 100).toFixed(1); return (x < 0 && v !== '0.0' ? '−' : signed && x > 0 && v !== '0.0' ? '+' : '') + v + '%'; }
  function money(x, signed) { const v = Math.round(x); return (v < 0 ? '−' : signed && v > 0 ? '+' : '') + nf0.format(Math.abs(v)); }

  g.ZS = { buildData, run, buyHoldRun, health, TEMPLATES, FEES, sma, pct, money, nf0, lotCost };
})(typeof window !== 'undefined' ? window : globalThis);
