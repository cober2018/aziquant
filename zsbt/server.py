"""本机界面的后端：python -m zsbt.server

- 只监听 127.0.0.1。每次启动生成一个随机令牌，写在打印出来的地址里；每个接口都要带，
  并检查 Host 和 Origin，别的网页没法偷偷调用。
- 数据库同一时间只有一个线程在用：每次用完就关，读和写都排队。
- 导入、补数、导出放在后台线程里做，一次只做一件；做的时候别的读写直接回「正在……」。
- Key 只经 secret.py 进系统钥匙串，接口只回最后 4 位；日志里不写请求地址和内容。
"""
from __future__ import annotations

import argparse
import hmac
import http.client
import json
import math
import os
import re
import secrets
import shutil
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import uuid
import zipfile
from collections import OrderedDict
from contextlib import contextmanager
from dataclasses import asdict, replace
from datetime import date, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import duckdb

from . import __version__, api, health, importer, lint, market, notes, pipeline, presets, rules, runner, sample, secret, strategies, tocode, win
from .engine import Context, Engine, _derive_tag, day_of
from .metrics import compute_quant_metrics, detailed_round_trips, round_trips, summarize, summarize_attribution

UI = Path(__file__).parent / "ui"
STATIC = {"/": ("index.html", "text/html"), "/theme.js": ("theme.js", "text/javascript"),
          "/app.js": ("app.js", "text/javascript"), "/app.css": ("app.css", "text/css")}
CSP = ("default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; connect-src 'self'; "
       "img-src 'self' data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
MAX_JSON = 1 << 20

# 表名 → （叫什么，数的是什么）。能看 K 线的表
PRICE = {
    "daily": ("A股日线", "只股票"), "fund_daily": ("ETF 日线", "只 ETF"), "cb_daily": ("可转债日线", "只可转债"),
    "main_continuous_daily": ("股指期货日线", "个主力连续合约"), "index_daily": ("指数日线", "个指数"),
    "daily_hfq": ("A股后复权日线", "只股票"), "minute_1m": ("A股 1 分钟", "只股票"), "etf_minute_1m": ("ETF 1 分钟", "只 ETF"),
    "index_minute_1m": ("指数 1 分钟", "个指数"), "main_continuous_1m": ("股指期货 1 分钟", "个主力连续合约"),
}
RUNNABLE = {"daily", "fund_daily", "cb_daily", "main_continuous_daily", "index_daily"}
# 配套表：回测时自动用到，不单独列在前面
AUX = {
    "adj_factor": "复权因子", "suspend": "停牌记录", "trade_calendar": "交易日历", "stock_basic": "股票名单",
    "fund_basic": "ETF 名单", "cb_basic": "可转债名单", "index_basic": "指数名单", "fut_basic": "期货合约资料",
    "etf_share_size": "ETF 份额和规模",
}
DEMO_NAMES = {"DEMOA": "示例股票 A", "DEMOB": "示例股票 B", "DEMOETF": "示例 ETF", "DEMOCB": "示例可转债",
              "DEMOF": "示例股指期货", "DEMOIDX": "示例指数"}
NAME_COLS = (("stock_basic", "name"), ("fund_basic", "name"), ("cb_daily", "bond_short_name"), ("index_basic", "name"))

PARAM_RANGE = {
    "short": (1, 250), "long": (2, 250), "max_days": (0, 999), "step": (1, 50), "units": (2, 50),
    "buy_days": (2, 250), "sell_days": (2, 250), "days": (2, 250), "low": (5, 49), "high": (51, 95),
    "width": (1, 5), "up": (1, 100), "down": (1, 100), "down_days": (1, 20), "up_days": (1, 20),
    "every": (1, 250), "times": (2, 100),
}
SPEC_KEYS = {
    "template", "params", "code", "sample", "cash", "start", "end", "lots", "costs",
    "period", "adj_mode", "exec_mode", "slip_mode", "stamp_rate", "t_plus", "limit_check", "benchmark",
}
REJECTED = {"开盘在涨停价，买不进": "limitup", "开盘在跌停价，卖不出": "limitdown", "停牌，当天作废": "suspend"}


def why_not(note: str) -> str:
    return "poor" if note.startswith("钱不够") else REJECTED.get(note, "other")


class Fail(Exception):
    """给人看的错误。message 里不能有 Key。"""

    def __init__(self, status: int, message: str, **extra):
        super().__init__(message)
        self.status, self.extra = status, extra


def _num(v, name: str, lo: float, hi: float, whole: bool = False):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not lo <= v <= hi \
            or (whole and v != int(v)):
        raise Fail(400, f"{name}要填 {lo:g} 到 {hi:g} 之间的{'整数' if whole else '数'}")
    return int(v) if whole else float(v)


def _day(v, name: str) -> date | None:
    if v is None:
        return None
    try:
        return date.fromisoformat(v)
    except (TypeError, ValueError):
        raise Fail(400, f"{name}要写成 2024-01-02 这样") from None


def parse_spec(spec: dict) -> dict:
    """检查一条规则：{template, params, code, sample, cash, start, end, lots, costs}，除了前三项都可以不写。"""
    if set(spec) - SPEC_KEYS:
        raise Fail(400, f"不认识的设置：{'、'.join(sorted(set(spec) - SPEC_KEYS))}")
    template, code, given = spec.get("template"), spec.get("code"), spec.get("params") or {}
    if not isinstance(template, str) or template not in strategies.TEMPLATES:
        raise Fail(400, "没有这个模板")
    if not isinstance(code, str) or not code:
        raise Fail(400, "没有写买卖哪一只")
    defaults = getattr(strategies.TEMPLATES[template], "defaults", {})
    if not isinstance(given, dict) or set(given) - set(defaults):
        raise Fail(400, "规则里有这个模板用不到的数字")
    params = {**defaults, **given}
    for k, v in params.items():
        if k == "direction":
            if v not in ("long", "short"):
                raise Fail(400, "方向只能是做多或做空")
        else:
            params[k] = _num(v, "规则里的空格", *PARAM_RANGE[k], whole=True)
    if template == "ma_cross" and params["short"] >= params["long"]:
        raise Fail(400, "短均线的天数要比长均线小")
    if template == "rsi" and params["low"] >= params["high"]:
        raise Fail(400, "买入的强弱指标要比卖出的小")
    start, end = _day(spec.get("start"), "开始日期"), _day(spec.get("end"), "结束日期")
    if start and end and start >= end:
        raise Fail(400, "开始日期要早于结束日期")
    costs = spec.get("costs") or {}
    if not isinstance(costs, dict) or set(costs) - {"commission_rate", "min_commission", "slippage"}:
        raise Fail(400, "交易成本只能改佣金率、最低佣金和滑点")
    period = spec.get("period", "1d")
    if period not in ("1d", "1m", "5m", "15m", "30m"):
        raise Fail(400, "K线周期仅支持 1d / 1m / 5m / 15m / 30m")
    adj_mode = spec.get("adj_mode")
    if adj_mode is not None and adj_mode not in ("hfq", "raw"):
        raise Fail(400, "复权模式仅支持 hfq（后复权）或 raw（原始价）")
    exec_mode = spec.get("exec_mode", "next_open")
    if exec_mode not in ("next_open", "same_close"):
        raise Fail(400, "成交基准价仅支持 next_open 或 same_close")
    slip_mode = spec.get("slip_mode", "pct")
    if slip_mode not in ("pct", "bps", "ticks"):
        raise Fail(400, "滑点模式仅支持 pct / bps / ticks")
    stamp_raw = spec.get("stamp_rate")
    stamp_rate = None if stamp_raw is None else _num(stamp_raw, "印花税率", 0, 0.01)
    t_plus = spec.get("t_plus")
    if t_plus is not None and not isinstance(t_plus, bool):
        raise Fail(400, "T+1 开关必须是布尔值")
    limit_check = spec.get("limit_check", True)
    if not isinstance(limit_check, bool):
        raise Fail(400, "涨跌停限制开关必须是布尔值")
    benchmark = spec.get("benchmark")
    if benchmark is not None and not isinstance(benchmark, str):
        raise Fail(400, "对比基准代码格式不正确")
    cash = spec.get("cash")
    return {"template": template, "params": {**params, "code": code}, "code": code, "sample": bool(spec.get("sample")),
            "cash": None if cash is None else _num(cash, "本金", 1, 1e12), "start": start, "end": end,
            "lots": _num(spec.get("lots", rules.DEFAULT_LOTS), "手数", 1, 1000, whole=True), "costs": costs,
            "period": period, "adj_mode": adj_mode, "exec_mode": exec_mode, "slip_mode": slip_mode,
            "stamp_rate": stamp_rate, "t_plus": t_plus, "limit_check": limit_check, "benchmark": benchmark}


def code_name(con, code: str) -> str:
    if code in DEMO_NAMES:
        return DEMO_NAMES[code]
    for table, col in NAME_COLS:
        if importer._exists(con, table) and {"ts_code", col} <= {c for c, _ in importer._columns(con, table)}:
            r = con.execute(f"SELECT max({col}) FROM {table} WHERE ts_code = ?", [code]).fetchone()
            if r[0]:
                return r[0]
    return code


def run_spec(m: market.Market, s: dict, bench_series: dict | None = None) -> dict:
    """跑一次回测和体检，整理成页面要的样子。数字都来自 engine、metrics、health。"""
    code, params = s["code"], s["params"]
    spec = m.specs[code]
    if params.get("direction") == "short" and not spec.short:
        raise Fail(400, "只有股指期货能做空")
    slip_mode = s.get("slip_mode", "pct")
    slip_cap = 20 if (spec.kind == "future" or slip_mode == "ticks") else (500 if slip_mode == "bps" else 0.05)
    top = {"commission_rate": 0.003, "min_commission": 50, "slippage": slip_cap}
    parsed_costs = {k: _num(v, "交易成本", 0, top[k]) for k, v in s["costs"].items()}
    base_cost = rules.DEFAULT_COSTS[spec.kind]
    if "slippage" in parsed_costs and spec.kind != "future":
        if slip_mode == "bps":
            parsed_costs["slippage"] = parsed_costs["slippage"] / 10000.0
        elif slip_mode == "ticks":
            ticks_v = parsed_costs.pop("slippage")
            base_cost = replace(base_cost, slippage=0.0, slip_abs=ticks_v * spec.tick)
    if s.get("stamp_rate") is not None:
        base_cost = replace(base_cost, stamp=s["stamp_rate"])
    costs = replace(base_cost, **parsed_costs)

    base_kw = dict(cash=s["cash"] or rules.default_cash(spec), costs=costs, start=s["start"], end=s["end"], lots=s["lots"])
    eng_kw = dict(
        **base_kw,
        exec_mode=s.get("exec_mode", "next_open"),
        limit_check=s.get("limit_check", True),
        t_plus_override=s.get("t_plus"),
    )
    try:
        eng = Engine(m, strategies.make(s["template"])(params), **eng_kw)
    except ValueError as e:
        raise Fail(400, str(e)) from None
    res = eng.run()
    hold = Engine(m, strategies.make("buy_hold")({"code": code}), **base_kw).run()
    hc = health.check(m, s["template"], params, **base_kw)
    sm, trips = summarize(res, m), round_trips(res, m)
    detail_trips = detailed_round_trips(res, m)

    times = [t for t, _ in res.equity]
    at = {t: i for i, t in enumerate(times)}
    raw_bars, hfq_bars, factors = [], [], []
    for t in times:
        b = m.tradable(code, t)
        last = b or m.last_bar(code, t)
        fac = float(last.factor) if last and last.factor else 1.0
        factors.append(round(fac, 6))
        if b:
            raw_bars.append([b.open, b.high, b.low, b.close, 0])
            hfq_bars.append([round(b.open * fac, 6), round(b.high * fac, 6), round(b.low * fac, 6), round(b.close * fac, 6), 0])
        else:
            raw_bars.append([last.close] * 4 + [1])
            hfq_bars.append([round(last.close * fac, 6)] * 4 + [1])

    raw_lines, hfq_lines = [], []
    ma_ns = ((params["short"], params["long"]) if s["template"] == "ma_cross"
             else (params["days"],) if s["template"] in ("price_ma", "boll") else ())
    for n in ma_ns:  # 均线按复权价算；原始价视图换回当天价格，HFQ 视图直接用后复权均线
        r_vals, h_vals = [], []
        for t in times:
            px, b = Context(eng, t).closes(code, n), m.last_bar(code, t)
            if len(px) == n:
                avg_hfq = sum(px) / n
                h_vals.append(round(avg_hfq, 6))
                r_vals.append((avg_hfq - b.offset) / b.factor)
            else:
                h_vals.append(None)
                r_vals.append(None)
        lbl = f"MA{n}" if s.get("adj_mode") else f"{n} 日均线"
        raw_lines.append({"label": lbl, "vals": r_vals})
        hfq_lines.append({"label": f"MA{n}", "vals": h_vals})

    if s["template"] == "boll":
        n_b, w_b = int(params["days"]), float(params["width"])
        up_h, dn_h, up_r, dn_r = [], [], [], []
        for t in times:
            px, b = Context(eng, t).closes(code, n_b), m.last_bar(code, t)
            if len(px) == n_b:
                ma = sum(px) / n_b
                sd = math.sqrt(sum((x - ma) ** 2 for x in px) / n_b)
                uh, dh = ma + w_b * sd, ma - w_b * sd
                up_h.append(round(uh, 6))
                dn_h.append(round(dh, 6))
                up_r.append((uh - b.offset) / b.factor)
                dn_r.append((dh - b.offset) / b.factor)
            else:
                up_h.append(None); dn_h.append(None); up_r.append(None); dn_r.append(None)
        hfq_lines.extend([{"label": "BOLL_UP", "vals": up_h}, {"label": "BOLL_DN", "vals": dn_h}])
        raw_lines.extend([{"label": "BOLL_UP", "vals": up_r}, {"label": "BOLL_DN", "vals": dn_r}])
    elif s["template"] == "donchian":
        bd, sd_n = int(params["buy_days"]), int(params["sell_days"])
        hi_h, lo_h, hi_r, lo_r = [], [], [], []
        need = max(bd, sd_n) + 1
        for t in times:
            px, b = Context(eng, t).closes(code, need), m.last_bar(code, t)
            if len(px) >= need:
                hh, ll = max(px[-bd - 1:-1]), min(px[-sd_n - 1:-1])
                hi_h.append(round(hh, 6)); lo_h.append(round(ll, 6))
                hi_r.append((hh - b.offset) / b.factor); lo_r.append((ll - b.offset) / b.factor)
            else:
                hi_h.append(None); lo_h.append(None); hi_r.append(None); lo_r.append(None)
        hfq_lines.extend([{"label": f"HIGH_{bd}", "vals": hi_h}, {"label": f"LOW_{sd_n}", "vals": lo_h}])
        raw_lines.extend([{"label": f"HIGH_{bd}", "vals": hi_r}, {"label": f"LOW_{sd_n}", "vals": lo_r}])

    use_hfq_display = s.get("adj_mode") == "hfq"
    bars = hfq_bars if use_hfq_display else raw_bars
    lines = hfq_lines if use_hfq_display else raw_lines

    trades, slip = [], 0.0
    for t in res.trades:
        b = m.tradable(code, t.t)
        idx = at[t.t]
        fac = factors[idx]
        ref_px = t.ref_price if t.ref_price > 0 else (b.open if b else t.price)
        this_slip = 0.0
        row = {
            "i": idx, "sig": at.get(t.signal_t), "code": code,
            "side": t.side, "status": t.status, "action": t.action,
            "tag": t.tag or _derive_tag(t.reason),
            "reason": t.reason, "note": t.note,
            "price": t.price, "hfq_price": round(t.price * fac, 6),
            "open": b.open if b else None, "qty": t.qty,
            "amount": t.amount, "commission": t.commission, "stamp": t.stamp,
            "fee": t.commission + t.stamp, "why_not": why_not(t.note), "pnl": None, "slip_cost": 0.0,
        }
        if t.status == "filled":
            this_slip = abs(t.price - ref_px) * t.qty * spec.multiplier
            slip += this_slip
            row["slip_cost"] = round(this_slip, 2)
            done = [r for r in trips if r.closed == t.t]
            if len(done) == 1 and abs(done[0].qty - t.qty) < 1e-6:  # 分批卖出的不拆，免得和实际对不上
                row["pnl"] = done[0].pnl
        trades.append(row)

    hold_eq = [v for _, v in hold.equity]
    ref_eq = bench_series["vals"] if bench_series else hold_eq
    attribution = summarize_attribution(detail_trips, res.cash0)
    quant_metrics = compute_quant_metrics(res, sm, detail_trips, bench_equity=ref_eq, slip_total=slip, period=m.period)

    rule_out = {
        "template": s["template"], "params": {k: v for k, v in params.items() if k != "code"}, "code": code,
        "name": m.names.get(code, code), "kind": spec.kind, "sample": s["sample"], "cash": res.cash0,
        "start": str(day_of(res.start)), "end": str(day_of(res.end)), "lots": s["lots"],
        "costs": {k: getattr(costs, k) for k in ("commission_rate", "min_commission", "slippage")},
    }
    if s.get("adj_mode") is not None:
        rule_out.update({
            "period": m.period,
            "adj_mode": s["adj_mode"],
            "exec_mode": s.get("exec_mode", "next_open"),
            "slip_mode": slip_mode,
            "stamp_rate": costs.stamp,
            "t_plus": s.get("t_plus"),
            "limit_check": s.get("limit_check", True),
            "benchmark": s.get("benchmark") or "hold",
        })

    return {
        "rule": rule_out,
        "sum": {"ret": sm.total_return, "annual": sm.annual_return, "dd": sm.max_drawdown,
                "dd_from": at.get(sm.dd_peak), "dd_to": at.get(sm.dd_trough), "trades": sm.trades,
                "trips": sm.round_trips, "open_trips": sum(r.closed is None for r in trips),
                "fees": sm.fees, "slip": slip, "final": sm.final},
        "hold": {"ret": hc.items[0].numbers["hold"], "dd": hc.items[0].numbers["hold_dd"], "equity": hold_eq},
        "bench": bench_series,
        "health": {"n": hc.checked, "passed": hc.passed, "made": hc.profitable, "items": [asdict(i) for i in hc.items]},
        "notes": notes.notes(res, m), "stamp": spec.stamp,
        "dates": [str(t) for t in times],
        "bars": bars, "raw_bars": raw_bars, "hfq_bars": hfq_bars, "factors": factors,
        "lines": lines, "raw_lines": raw_lines, "hfq_lines": hfq_lines,
        "equity": [v for _, v in res.equity], "trades": trades,
        "round_trips": detail_trips, "attribution": attribution, "quant_metrics": quant_metrics,
    }


def brief(rec: dict) -> dict:
    """记录列表里用到的那几项。写 Python 的体检中途停了的话，health 是 None。"""
    h = rec["health"]
    return {"id": rec["id"], "saved_at": rec["saved_at"], "rule": rec["rule"], "sum": rec["sum"],
            "health": h and {k: h[k] for k in ("n", "passed", "made")}}


# 例子：（文件名, 本金, 用不用示例数据）
EXAMPLES = (("equal", 200_000, True), ("rise", 1_000_000, False), ("fall", 1_000_000, False))
FEW = 50  # 找代码时最多列几个


def examples() -> list[dict]:
    out = [{"id": "ma", "title": "单只均线", "note": "一只股票，看两条均线买卖", "cash": 100_000, "sample": True,
            "src": tocode.to_code("ma_cross", {"code": "DEMOA", "short": 5, "long": 20, "max_days": 30})}]
    for name, cash, demo in EXAMPLES:
        src = (Path(__file__).parent / "examples" / f"{name}.py").read_text(encoding="utf-8")
        title, _, note = src.split("\n", 1)[0].lstrip("# ").partition("：")
        out.append({"id": name, "title": title, "note": note, "cash": cash, "sample": demo, "src": src})
    return out


def python_result(run: dict, d: dict) -> dict:
    """把脚本进程送回来的东西整理成页面要的样子。"""
    dates = [str(t) for t, _ in d["equity"]]
    at = {str(t): i for i, (t, _) in enumerate(d["equity"])}
    names = {c: DEMO_NAMES.get(c, n) for c, n in d["names"].items()}
    s, b, trades = d["sum"], d["bench"], []
    slip = 0.0
    for t in d["trades"]:
        this_slip = 0.0
        if t["status"] == "filled" and t.get("open") is not None:
            this_slip = abs(t["price"] - t["open"]) * t["qty"]
            slip += this_slip
        line_m = re.search(r"第 (\d+) 行", t["reason"])
        line_no = int(t.get("line") or (int(line_m[1]) if line_m else 0))
        trades.append({
            "i": at[str(t["t"])],
            **{k: t[k] for k in ("code", "side", "status", "price", "open", "qty", "amount", "note", "pnl")},
            "hfq_price": t.get("hfq_price", t["price"]),
            "tag": t.get("tag") or _derive_tag(t["reason"]),
            "reason": t["reason"],
            "commission": t["commission"],
            "stamp": t["stamp"],
            "fee": t["commission"] + t["stamp"],
            "slip_cost": round(this_slip, 2),
            "line": line_no,
            "why_not": why_not(t["note"]) if t["status"] == "rejected" else None,
        })
    p_code = d.get("primary_code")
    trips = d.get("round_trips") or []
    for rt in trips:
        rt["name"] = DEMO_NAMES.get(rt["code"], rt.get("name", rt["code"]))
    return {
        "id": uuid.uuid4().hex, "src": run["src"],
        "rule": {
            "template": "python", "name": run["title"], "code": p_code or "",
            "primary_name": DEMO_NAMES.get(p_code, names.get(p_code, p_code or "")),
            "kind": "stock", "sample": run["sample"], "cash": d["cash"],
            "start": dates[0], "end": dates[-1],
            "adj_mode": d.get("adj_mode", "hfq"),
            "period": "1d",
        },
        "sum": {"ret": s["total_return"], "annual": s["annual_return"], "dd": s["max_drawdown"], "dd_from": at.get(str(s["dd_peak"])),
                "dd_to": at.get(str(s["dd_trough"])), "trades": s["trades"], "trips": s["round_trips"], "open_trips": s["open_trips"],
                "fees": s["fees"], "slip": slip, "final": s["final"], "zero": s["zero"],
                "missed": sum(t["status"] == "rejected" for t in trades)},
        "bench": b and {**b, "name": DEMO_NAMES.get(b["code"], b["name"])}, "health": None, "notes": d["notes"],
        "dates": dates, "equity": [v for _, v in d["equity"]],
        "primary_code": p_code,
        "bars": d.get("bars") or [], "raw_bars": d.get("raw_bars") or [], "factors": d.get("factors") or [],
        "lines": d.get("lines") or [],
        "round_trips": trips,
        "attribution": d.get("attribution") or {"buy": [], "sell": []},
        "quant_metrics": d.get("quant_metrics") or {},
        "names": names, "records": d["records"], "trades": trades,
        "pos": [[at[str(day)], [[c, q, a, at[str(o)], x] for c, q, a, o, x in held], cash] for day, held, cash in d["pos"]],
    }


class App:
    def __init__(self, data_dir: str | Path, api_base: str | None = None, downloads: str | Path | None = None,
                 interval: float = 1.05):
        self.dir = Path(data_dir)
        self.db_path = self.dir / "data.duckdb"
        self.sample_path = self.dir / "sample.duckdb"
        self.records_dir = self.dir / "records"
        self.scripts_dir = self.dir / "scripts"
        self.tmp = self.dir / "tmp"
        self.downloads = Path(downloads) if downloads else win.downloads() if sys.platform == "win32" else Path.home() / "Downloads"
        self.api_base, self.interval = api_base, interval
        self.token = secrets.token_urlsafe(32)
        shutil.rmtree(self.tmp, ignore_errors=True)  # 上次没收拾完的临时文件
        for d in (self.records_dir, self.scripts_dir, self.tmp):
            d.mkdir(parents=True, exist_ok=True)
        for f in self.records_dir.glob("*.trash"):
            f.unlink()
        self.lock = threading.Lock()  # 数据库
        self.guard = threading.Lock()  # 下面这几样内存里的东西
        self.job: dict | None = None
        self.results: OrderedDict[str, dict] = OrderedDict()
        self.uploads: dict[str, Path] = {}
        self._tables: list[dict] | None = None
        self._sample_ready = False
        self._tail: str | None = None
        self._tail_read = False
        self.exported: Path | None = None
        self.py: dict | None = None  # 正在跑或刚跑完的脚本
        self.timing: dict[tuple, float] = {}  # （示例数据, 全市场）→ 上次用了几秒

    # ---- 数据库 ----
    @contextmanager
    def db(self, path: Path | None = None):
        with self.lock:
            try:
                con = importer.connect(path or self.db_path)
            except duckdb.IOException:
                raise Fail(503, "数据库打不开。可能软件开了两个，关掉另一个再试") from None
            try:
                yield con
            finally:
                con.close()

    def idle(self) -> None:
        j = self.job
        if j and j["status"] == "running":
            raise Fail(409, f"{j['title']}，等它做完再试")
        if self.py and self.py["proc"].poll() is None and not self.py["sample"]:
            raise Fail(409, "脚本正在用这份数据，等它跑完，或者先点停止")

    def tables(self) -> list[dict]:
        if self._tables is None:
            self.idle()
            with self.db() as con:
                self._tables = self._read_tables(con)
        return self._tables

    def _read_tables(self, con) -> list[dict]:
        out = []
        names = [r[0] for r in con.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_type = 'BASE TABLE' ORDER BY 1").fetchall()]
        order = [*PRICE, *AUX]
        for t in sorted((n for n in names if not n.startswith("_")), key=lambda n: order.index(n) if n in order else 99):
            rep = importer.TableReport(t)
            importer._summary(con, t, rep)
            cols = {c for c, _ in importer._columns(con, importer._q(t))}
            code = next((c for c in ("ts_code", "index_code") if c in cols), None)
            n, lo, hi = con.execute(f"SELECT count(DISTINCT {code}), min({code}), max({code}) FROM {importer._q(t)}").fetchone() \
                if code else (None, None, None)
            blocks = con.execute("SELECT count(DISTINCT block_id) FROM pragma_storage_info(?) WHERE block_id >= 0", [t]).fetchone()[0]
            label, unit = PRICE.get(t) or (AUX.get(t, t), "个代码")
            out.append({"id": t, "label": label, "unit": unit, "codes": n, "rows": rep.rows_total,
                        "first": rep.first, "last": rep.last, "bytes": blocks * 262144, "aux": t in AUX,
                        "runnable": t in RUNNABLE, "sample": bool(lo and lo.startswith("DEMO") and hi.startswith("DEMO"))})
        return out

    def table(self, name) -> dict:
        t = next((t for t in self.tables() if t["id"] == name), None)
        if t is None:
            raise Fail(404, "没有这张表")
        return t

    # ---- 后台任务 ----
    def start_job(self, kind: str, title: str, fn) -> dict:
        with self.guard:
            self.idle()
            job = self.job = {"id": uuid.uuid4().hex, "kind": kind, "title": title, "status": "running",
                              "text": "", "result": None, "error": None}

        def work():
            try:
                job["result"] = fn(job)
                job["status"] = "done"
            except api.NeedTerms as e:
                job.update(error=str(e), need_terms=e.version, status="error")
            except Fail as e:
                job.update(error=str(e), status="error")
            except Exception as e:
                log_error(e)
                job.update(error="没有做完，出了意外的错误。已经写进去的不会重复，可以再试一次", status="error")

        threading.Thread(target=work, daemon=True).start()
        return job

    # ---- 接口：数据 ----
    def state(self, q) -> dict:
        busy = self.job if self.job and self.job["status"] == "running" else None
        tables = self._tables if self._tables is not None or busy else self.tables()
        sources = []
        if not busy and self.db_path.exists():
            try:
                with self.db() as con:
                    if importer._exists(con, "_pipeline_sources"):
                        rows = con.execute(
                            "SELECT source_path, rows_materialized, symbol_count, min_date, max_date, adj_coverage, updated_at "
                            "FROM _pipeline_sources ORDER BY updated_at DESC LIMIT 10"
                        ).fetchall()
                        sources = [
                            dict(zip(("path", "rows", "symbols", "min_date", "max_date", "adj_coverage", "updated_at"), r))
                            for r in rows
                        ]
            except Exception:
                sources = []
        return {"version": __version__, "tables": tables or [], "pipeline_sources": sources,
                "size": self.db_path.stat().st_size if self.db_path.exists() else 0, "job": busy,
                "records": len(list(self.records_dir.glob("*.json"))), "service": bool(self.api_base), "key_tail": self.key_tail()}

    # ---- 接口：本地 ODS -> HFQ 数据加工管道 ----
    def pipeline_inspect(self, body) -> dict:
        if body.get("demo"):
            demo_dir = pipeline.build_demo_ods_dir(self.dir)
            return pipeline.inspect_source(demo_dir)
        raw_path = body.get("path")
        if not isinstance(raw_path, str) or not raw_path.strip():
            raise Fail(400, "请输入本地 ODS Parquet 目录或文件路径")
        try:
            return pipeline.inspect_source(raw_path.strip())
        except (FileNotFoundError, ValueError, duckdb.Error) as e:
            raise Fail(400, str(e)) from None

    def pipeline_validate(self, body) -> dict:
        raw_path = body.get("path")
        if not isinstance(raw_path, str) or not raw_path.strip():
            raise Fail(400, "请输入本地 ODS Parquet 目录或文件路径")
        mapping = body.get("mapping") if isinstance(body.get("mapping"), dict) else None
        try:
            return pipeline.validate_source(raw_path.strip(), mapping)
        except (FileNotFoundError, ValueError, duckdb.Error) as e:
            raise Fail(400, str(e)) from None

    def pipeline_materialize(self, body) -> dict:
        raw_path = body.get("path")
        if not isinstance(raw_path, str) or not raw_path.strip():
            raise Fail(400, "请输入本地 ODS Parquet 目录或文件路径")
        mapping = body.get("mapping") if isinstance(body.get("mapping"), dict) else None
        self.idle()
        with self.db() as con:
            try:
                res = pipeline.materialize_source(con, raw_path.strip(), mapping)
            except (FileNotFoundError, ValueError, duckdb.Error) as e:
                raise Fail(400, str(e)) from None
            finally:
                self._tables = self._read_tables(con)
        return res

    def demo_bootstrap(self, body) -> dict:
        """30 秒开箱即跑：一键完成内置 <2MB ODS Parquet + adj_factor.parquet 的 6 项管道绿灯校验、HFQ 落库、
        2 个 Contract v2.0 示范策略播种及首屏 HFQ K 线 B/S + 归因 + 交易账本预计算。"""
        self.idle()
        demo_dir = pipeline.build_demo_ods_dir(self.dir)
        insp = pipeline.inspect_source(demo_dir)
        val = pipeline.validate_source(demo_dir, insp["mapping"])

        # 1. 播种内置 2 个 Contract v2.0 示范策略至本地工作区（不覆盖用户同名已编辑文件）
        demo_strat_dir = Path(__file__).resolve().parent / "demo" / "strategies"
        seeded_titles = {
            "01_donchian_atr_breakout.py": "趋势突破 + ATR 动态止损",
            "02_rsi_bollinger_reversion.py": "RSI + 布林带均值回归",
        }
        primary_src = ""
        primary_title = "趋势突破 + ATR 动态止损"
        if demo_strat_dir.is_dir():
            for pf in sorted(demo_strat_dir.glob("*.py")):
                src_txt = pf.read_text(encoding="utf-8")
                if pf.name.startswith("01_") or not primary_src:
                    primary_src = src_txt
                    primary_title = seeded_titles.get(pf.name, pf.stem)
                dst = self.scripts_dir / pf.name
                if not dst.exists():
                    dst.write_text(src_txt, encoding="utf-8")
                    dst.with_suffix(".meta.json").write_text(
                        json.dumps({"title": seeded_titles.get(pf.name, pf.stem)}, ensure_ascii=False),
                        encoding="utf-8",
                    )
        if not primary_src:
            primary_src = presets.PRESET_SCRIPTS[0]["src"]

        # 2. 若本地库尚未落盘 daily_hfq 或显式要求刷新，执行 DuckDB ODS -> HFQ 管道入库
        need_mat = bool(body.get("force")) or not any(t["id"] == "daily_hfq" for t in self.tables())
        if need_mat:
            with self.db() as con:
                mat = pipeline.materialize_source(con, demo_dir, insp["mapping"])
                self._tables = self._read_tables(con)
        else:
            mat = {
                "path": str(demo_dir),
                "rows_materialized": val["rows_total"],
                "symbol_count": val["symbol_count"],
                "symbols_preview": val["symbols_preview"],
                "min_date": val["min_date"],
                "max_date": val["max_date"],
                "adj_factor_coverage": val["adj_factor_coverage"],
                "ex_rights_events": val["ex_rights_events"],
                "tables": [t["id"] for t in self.tables()],
                "checks": val["checks"],
            }

        # 3. 同步预跑首套 Contract v2.0 示范策略，开箱即呈现 HFQ K 线 B/S 买卖点 + 归因表 + 完整交割单
        names_map = dict(DEMO_NAMES)
        with self.db() as con:
            for table, col in (("stock_basic", "name"), ("fund_basic", "name"), ("index_basic", "name")):
                if importer._exists(con, table) and {"ts_code", col} <= {c for c, _ in importer._columns(con, table)}:
                    names_map |= {
                        c: n for c, n in con.execute(f"SELECT ts_code, max({col}) FROM {table} GROUP BY 1").fetchall() if n
                    }

        done_box: dict = {}
        err_box: dict = {}

        def _capture(kind: str, payload: dict) -> None:
            if kind == "done":
                done_box.update(payload)
            elif kind == "error":
                err_box.update(payload)

        with self.lock:
            runner.work(
                {
                    "db": str(self.db_path),
                    "src": primary_src,
                    "start": val["min_date"] or "2021-01-04",
                    "end": val["max_date"] or "2025-12-31",
                    "cash": 500_000,
                    "health": False,
                    "names": names_map,
                    "adj_mode": "hfq",
                    "costs": {"commission_rate": 0.00025, "min_commission": 5.0, "slippage": 0.001},
                    "slip_mode": "pct",
                    "stamp_rate": 0.0005,
                    "t_plus": True,
                    "limit_check": True,
                    "benchmark": "000300.SH",
                },
                _capture,
            )
        if not done_box:
            raise Fail(500, f"内置示范回测预热异常：{err_box.get('text', '未知错误')}")

        out = python_result({"src": primary_src, "title": primary_title, "sample": False}, done_box)
        self._keep(out)
        return {
            "inspected": insp,
            "validation": val,
            "materialized": mat,
            "script_name": "01_donchian_atr_breakout.py",
            "result": out,
        }

    # ---- 接口：自定义策略脚本工作区 & API 规范 ----
    def py_spec(self, q) -> dict:
        return {"spec": presets.API_SPEC}

    def py_contract(self, body) -> dict:
        src = self._src(body)
        return {**lint.validate_contract(src), "whole_market": runner.whole_market(src)}

    def list_scripts(self, q) -> dict:
        custom = []
        for p in sorted(self.scripts_dir.glob("*.py"), key=lambda f: f.stat().st_mtime, reverse=True):
            try:
                src = p.read_text(encoding="utf-8")
            except OSError:
                continue
            first_line = src.splitlines()[0].strip().lstrip('#" ') if src.strip() else ""
            meta_file = p.with_suffix(".meta.json")
            title = p.stem
            if meta_file.exists():
                try:
                    title = json.loads(meta_file.read_text(encoding="utf-8")).get("title") or title
                except Exception:
                    pass
            elif first_line:
                title = first_line[:40]
            custom.append({
                "id": f"custom:{p.name}",
                "name": p.name,
                "title": title,
                "updated_at": datetime.fromtimestamp(p.stat().st_mtime).isoformat(timespec="seconds"),
                "src": src,
            })
        return {
            "presets": presets.PRESET_SCRIPTS,
            "custom": custom,
            "skeleton": presets.SCRIPT_SKELETON,
            "spec": presets.API_SPEC,
        }

    def save_script(self, body) -> dict:
        src = self._src(body)
        raw_name = body.get("name")
        if not isinstance(raw_name, str) or not raw_name.strip():
            raise Fail(400, "请输入脚本文件名（如 alpha_breakout.py）")
        clean = re.sub(r"[^A-Za-z0-9_\-\u4e00-\u9fff.]", "_", raw_name.strip())
        if not clean.endswith(".py"):
            clean += ".py"
        clean = clean.lstrip(".")[-80:]
        if not clean or clean == ".py":
            raise Fail(400, "脚本文件名无效")
        title = (body.get("title") or Path(clean).stem).strip()[:60]
        target = self.scripts_dir / clean
        target.write_text(src, encoding="utf-8")
        target.with_suffix(".meta.json").write_text(json.dumps({"title": title}, ensure_ascii=False), encoding="utf-8")
        return {
            "script": {
                "id": f"custom:{clean}",
                "name": clean,
                "title": title,
                "updated_at": datetime.fromtimestamp(target.stat().st_mtime).isoformat(timespec="seconds"),
                "src": src,
            },
            "contract": lint.validate_contract(src),
        }

    def delete_script(self, body) -> dict:
        raw_name = body.get("name")
        if not isinstance(raw_name, str) or "/" in raw_name or "\\" in raw_name or ".." in raw_name:
            raise Fail(400, "脚本文件名无效")
        target = self.scripts_dir / raw_name
        if not target.exists():
            raise Fail(404, "脚本不存在")
        target.unlink(missing_ok=True)
        target.with_suffix(".meta.json").unlink(missing_ok=True)
        return {}

    def get_job(self, q) -> dict:
        if not self.job or self.job["id"] != q.get("id"):
            raise Fail(404, "没有这个任务")
        return self.job

    def check_upload(self, name: str, length: int) -> str:
        name = re.sub(r'[\x00-\x1f/\\:*?"<>|]', "_", name)[-120:]
        if not name.lower().endswith((".zip", ".parquet", ".parq", ".csv")):
            raise Fail(415, "支持导入数据包（.zip）以及标准 Parquet / CSV 行情文件，其他格式还不支持")
        if length >= shutil.disk_usage(self.dir).free:
            raise Fail(507, "这台电脑的剩余空间不够放下这个文件")
        return name

    def upload(self, name: str, length: int, stream) -> dict:
        uid = uuid.uuid4().hex
        path = self.tmp / uid / name
        path.parent.mkdir()
        try:
            with open(path, "wb") as f:
                left = length
                while left:
                    chunk = stream.read(min(left, 1 << 20))
                    if not chunk:
                        raise Fail(400, "文件没有读完整，请再试一次")
                    f.write(chunk)
                    left -= len(chunk)
            info = self._inspect(path)
        except BaseException:
            shutil.rmtree(path.parent, ignore_errors=True)
            raise
        with self.guard:
            self.uploads[uid] = path
        return {"upload": uid, "name": name, "minute": info["rows"] > 0, **info}

    def _inspect(self, path: Path, years=None, codes=None) -> dict:
        if path.suffix.lower() in (".parquet", ".parq", ".csv"):
            try:
                info = importer.inspect_data_file(path)
            except importer.ImportError_ as e:
                raise Fail(400, str(e)) from None
            return {**asdict(info), "free": shutil.disk_usage(self.dir).free}
        try:
            info = importer.inspect_zip(path, years, codes)
        except zipfile.BadZipFile:
            raise Fail(400, "这个文件不是完整的 zip，可能没下载完") from None
        except StopIteration:
            raise Fail(400, "认不出这个包：里面没有数据包的说明文件（manifest.json）") from None
        except (ValueError, AttributeError, TypeError, KeyError, duckdb.Error):
            raise Fail(400, "认不出这个包：说明文件读不懂，可能损坏了") from None
        return {**asdict(info), "free": shutil.disk_usage(self.dir).free}

    def _picked(self, body) -> tuple[Path, set | None, set | None]:
        path = self.uploads.get(body.get("upload"))
        if path is None:
            raise Fail(404, "这个文件已经不在了，请重新选一次")
        years, codes = body.get("years"), body.get("codes")
        if years is not None and not (isinstance(years, list) and years and all(type(y) is int for y in years)):
            raise Fail(400, "至少选一年")
        if codes is not None and not (isinstance(codes, list) and codes and all(isinstance(c, str) for c in codes)):
            raise Fail(400, "至少选一个代码")
        return path, None if years is None else set(years), None if codes is None else set(codes)

    def inspect(self, body) -> dict:
        return self._inspect(*self._picked(body))

    def cancel_upload(self, body) -> dict:
        with self.guard:
            path = self.uploads.pop(body.get("upload"), None)
        if path:
            shutil.rmtree(path.parent, ignore_errors=True)
        return {}

    def do_import(self, body) -> dict:
        path, years, codes = self._picked(body)

        def work(job):
            try:
                with self.db() as con:
                    try:
                        if path.suffix.lower() in (".parquet", ".parq", ".csv"):
                            rep = importer.import_data_file(con, path)
                        else:
                            rep = importer.import_zip(con, path, years, codes)
                    finally:
                        con.execute("CHECKPOINT")
                        self._tables = self._read_tables(con)
            finally:
                self.cancel_upload(body)
            if rep.error:
                raise Fail(400, rep.error)
            return {"file": rep.file, "package": rep.package, "partial": rep.partial, "skipped": rep.skipped,
                    "tables": [{**asdict(t), "label": self.table_label(t.table)} for t in rep.tables.values()]}

        return self.start_job("import", "正在导入数据", work)

    @staticmethod
    def table_label(t: str) -> str:
        return PRICE[t][0] if t in PRICE else AUX.get(t, t)

    def preview(self, q) -> dict:
        t = self.table(q.get("table"))
        with self.look(False) as con:
            tbl = importer._q(t["id"])
            cols = [c for c, _ in importer._columns(con, tbl) if c != "_ver"]
            tc = importer._time_col(cols)
            by = f" ORDER BY {importer._q(tc)} DESC" if tc else ""
            if t["id"] not in PRICE:
                shown = cols[:6]
                rows = con.execute(f"SELECT {', '.join(map(importer._q, shown))} FROM {tbl}{by} LIMIT 6").fetchall()
                return {"columns": shown, "rows": [[None if v is None else str(v) for v in r] for r in rows[::-1]], "more": len(cols) - len(shown)}
            cc = "ts_code" if "ts_code" in cols else "index_code"
            code = con.execute(f"SELECT min({cc}) FROM {tbl}").fetchone()[0]
            vol = next((c for c in ("vol", "volume") if c in cols), "NULL")
            bars = con.execute(f"SELECT {tc}, open, high, low, close, {vol} FROM {tbl} WHERE {cc} = ?{by} LIMIT 40", [code]).fetchall()
            return {"code": code, "name": code_name(con, code), "minute": tc == "bar_time",
                    "bars": [[str(r[0]), *r[1:]] for r in bars[::-1]]}

    def export(self, body) -> dict:
        t = self.table(body.get("table"))

        def work(job):
            self.downloads.mkdir(parents=True, exist_ok=True)
            base = re.sub(r"[^\w-]+", "_", t["label"])
            out = next(p for p in (self.downloads / f"{base}{f'-{i}' if i else ''}.csv" for i in range(10_000)) if not p.exists())
            with self.db() as con:
                by = f" ORDER BY {importer._q(tc)}" if (tc := importer._time_col(
                    [c for c, _ in importer._columns(con, importer._q(t["id"]))])) and t["rows"] < 5_000_000 else ""
                target = str(out).replace("'", "''")
                first = importer._columns(con, importer._q(t["id"]))[0][0]  # 第一个列名前面加上编码标记，Excel 打开时中文才不乱
                cols = f'{importer._q(first)} AS {importer._q(chr(0xFEFF) + first)}, * EXCLUDE (_ver, {importer._q(first)})'
                con.execute(f"COPY (SELECT {cols} FROM {importer._q(t['id'])}{by}) TO '{target}' (FORMAT csv, HEADER)")
            self.exported = out
            return {"file": out.name, "folder": self.downloads.name}

        return self.start_job("export", "正在导出", work)

    def reveal(self, body) -> dict:
        """只打开刚导出的那个文件所在的文件夹，不接受页面传来的路径。"""
        if not self.exported or not self.exported.exists():
            raise Fail(404, "刚导出的文件已经不在了")
        cmd = {"darwin": ["open", "-R", str(self.exported)], "win32": win.show_in_folder(self.exported)}
        subprocess.Popen(cmd.get(sys.platform, ["xdg-open", str(self.exported.parent)]))
        return {}

    def drop_table(self, body) -> dict:
        t = self.table(body.get("table"))
        self.idle()
        with self.db() as con:
            con.execute("BEGIN")
            con.execute(f"DROP TABLE {importer._q(t['id'])}")
            con.execute("DELETE FROM _imports WHERE table_name = ?", [t["id"]])  # 不删的话，以后再导会被当成导过
            con.execute("DELETE FROM _conflicts WHERE table_name = ?", [t["id"]])
            con.execute("COMMIT")
            con.execute("CHECKPOINT")
            self._tables = self._read_tables(con)
        return {}

    # ---- 接口：Key 和补数 ----
    def key_tail(self) -> str | None:
        if self.api_base and not self._tail_read:
            try:
                k = secret.load_key()
            except Exception as e:
                log_error(e)
                k = None
            self._tail, self._tail_read = (k[-4:] if k else None), True
        return self._tail

    def _client(self, key: str | None, **kw) -> api.Client:
        if not self.api_base:
            raise Fail(400, "这个版本还没有接上数据服务")
        if not key:
            raise Fail(400, "还没有填 Key")
        return api.Client(self.api_base, key, interval=self.interval, **kw)

    @staticmethod
    def _ask(fn, *args, **kw):
        """问数据服务，出错时换成给人看的话。"""
        try:
            return fn(*args, **kw)
        except api.ApiError as e:
            raise Fail(400, "数据服务不认这把 Key，请检查有没有粘贴完整" if e.status == 401 else str(e)) from None
        except (OSError, http.client.HTTPException):
            raise Fail(502, "和数据服务的连接断了，请检查网络后再试") from None

    def save_key(self, body) -> dict:
        """key 不写就用已经存的那把；accept 是用户自己点了同意的条款版本。"""
        key = body.get("key")
        if key is not None:
            if not isinstance(key, str) or not secret.looks_like_key(key):
                raise Fail(400, "这不像一把完整的 Key。Key 以 zsdk_ 开头，请从头到尾完整复制")
            key = key.strip()
        client = self._client(key or secret.load_key(), max_retries=0)
        terms = self._ask(client.me).get("terms") or {}
        if not terms.get("accepted"):
            version = terms.get("version", "")
            if not version or body.get("accept") != version:
                return {"need_terms": version}
            self._ask(client.accept_terms, version)
        if key:
            try:
                secret.save_key(key)
            except Exception as e:
                log_error(e)
                raise Fail(500, "系统钥匙串没有存进去，Key 没有保存") from None
            self._tail, self._tail_read = key[-4:], True
        return {"key_tail": self._tail}

    def forget_key(self, body) -> dict:
        secret.forget_key()
        self._tail, self._tail_read = None, True
        return {}

    def grants(self, q) -> dict:
        me = self._ask(self._client(secret.load_key(), max_retries=0).me)
        terms = me.get("terms") or {}
        last = {t["id"]: t["last"] for t in self._tables or []}
        out = []
        for g in me.get("grants", []):
            scope = g.get("scope")
            state = {"none": "没有开通", "expired": "已到期"}.get(g.get("status")) or \
                ("暂未开放" if not g.get("open", True) else "还不支持" if scope not in api.FEEDS else "可以更新")
            to = last.get(api.FEEDS[scope][0].table) if scope in api.FEEDS else None
            out.append({"scope": scope, "name": g.get("name", scope), "state": state, "to": to and to[:10],
                        "expires_at": g.get("expires_at")})
        return {"grants": out, "need_terms": None if terms.get("accepted") else terms.get("version", "")}

    def sync(self, body) -> dict:
        scopes = body.get("scopes")
        client = self._client(secret.load_key())

        def work(job):
            with self.db() as con:
                try:
                    reps = self._ask(api.sync, con, client, datetime.now(api.CST).date(), scopes,
                                     progress=lambda scope, code, d: job.update(text=f"已补到 {d}"))
                finally:
                    self._tables = self._read_tables(con)
            return [asdict(r) for r in reps]

        return self.start_job("sync", "正在更新数据", work)

    # ---- 接口：写 Python ----
    @contextmanager
    def look(self, demo: bool):
        """只读地打开数据库：脚本在另一个进程里跑的时候也能看。"""
        if demo:
            self.ready_sample()
        path = self.sample_path if demo else self.db_path
        if self.job and self.job["status"] == "running" and not demo:
            raise Fail(409, f"{self.job['title']}，等它做完再试")
        if not path.exists():
            raise Fail(400, "还没有导入数据")
        with self.lock:
            con = duckdb.connect(str(path), read_only=True)
            try:
                yield con
            finally:
                con.close()

    def ready_sample(self) -> None:
        with self.guard:
            if not self._sample_ready:
                self._build_sample()
                self._sample_ready = True

    def codes(self, q) -> dict:
        word, found = (q.get("q") or "").strip().lower(), []
        kinds = {"daily": "stock", "fund_daily": "etf", "cb_daily": "cb", "main_continuous_daily": "future", "index_daily": "index"}
        with self.look(q.get("sample") == "1") as con:
            names: dict[str, str] = {}
            for table, col in NAME_COLS:
                if importer._exists(con, table) and {"ts_code", col} <= {c for c, _ in importer._columns(con, table)}:
                    names |= {c: n for c, n in con.execute(f"SELECT ts_code, max({col}) FROM {table} GROUP BY 1").fetchall() if n}
            names |= DEMO_NAMES
            for table, kind in kinds.items():
                if importer._exists(con, table):
                    rows = {c: (names.get(c, c), a, b) for c, a, b in con.execute(
                        f"SELECT ts_code, min(trade_date), max(trade_date) FROM {table} GROUP BY 1 ORDER BY 1").fetchall()}
                    for old, new in (market.renamed(con) if table == "daily" else {}).items():
                        rows[old] = (f"{names.get(new, new)}（已换成 {new}）", *rows[new][1:])
                    found += [(c, n, kind, table, str(a), str(b)) for c, (n, a, b) in rows.items()
                              if word in c.lower() or word in n.lower()]
        return {"codes": [dict(zip(("code", "name", "kind", "table", "first", "last"), f)) for f in found[:FEW]],
                "more": max(0, len(found) - FEW)}

    def list_examples(self, q) -> dict:
        return {"examples": examples()}

    def to_code(self, body) -> dict:
        s = parse_spec({k: body.get(k) for k in ("template", "params", "code")})
        try:
            return {"src": tocode.to_code(s["template"], s["params"])}
        except ValueError as e:
            raise Fail(400, str(e)) from None

    @staticmethod
    def _src(body) -> str:
        if not isinstance(body.get("src"), str):
            raise Fail(400, "没有收到代码")
        return body["src"]

    def py_check(self, body) -> dict:
        src = self._src(body)
        return {"issues": [asdict(x) for x in lint.check(src)], "whole_market": runner.whole_market(src)}

    def py_range(self, q) -> dict:
        demo, whole = q.get("sample") == "1", q.get("whole") == "1"
        with self.look(demo) as con:
            first, last = runner.data_range(con) if importer._exists(con, "daily") else (None, None)
        if first is None:
            raise Fail(400, "还没有 A股日线，先到「数据」页导入")
        begin, why = runner.suggest(first, last, whole, runner.free_memory())
        return {"first": first, "last": last, "start": begin, "why": why, "last_seconds": self.timing.get((demo, whole)),
                "last_health": self.timing.get((demo, whole, "health"))}

    def py_run(self, body) -> dict:
        src, demo = self._src(body), bool(body.get("sample"))
        issues = lint.check(src)
        if any(not x.warn for x in issues):
            raise Fail(400, "代码里有跑不了的地方，先改好再运行", issues=[asdict(x) for x in issues])
        begin, end = _day(body.get("start"), "开始日期"), _day(body.get("end"), "结束日期")
        if not begin or not end or begin >= end:
            raise Fail(400, "开始日期要早于结束日期")
        cash = _num(body.get("cash"), "本金", 1, 1e12)
        title = body.get("title") if isinstance(body.get("title"), str) else ""
        adj_mode = body.get("adj_mode", "hfq")
        if adj_mode not in ("hfq", "raw"):
            raise Fail(400, "复权模式仅支持 hfq 或 raw")
        slip_mode = body.get("slip_mode", "pct")
        if slip_mode not in ("pct", "bps", "ticks"):
            raise Fail(400, "滑点模式仅支持 pct / bps / ticks")
        costs_in = body.get("costs")
        parsed_costs = None
        if isinstance(costs_in, dict):
            if set(costs_in) - {"commission_rate", "min_commission", "slippage"}:
                raise Fail(400, "交易成本只能改佣金率、最低佣金和滑点")
            slip_max = 20 if slip_mode == "ticks" else (500 if slip_mode == "bps" else 0.05)
            parsed_costs = {
                "commission_rate": _num(costs_in.get("commission_rate", 0.00025), "佣金率", 0, 0.003),
                "min_commission": _num(costs_in.get("min_commission", 5.0), "最低佣金", 0, 50),
                "slippage": _num(costs_in.get("slippage", 0.001), "滑点", 0, slip_max),
            }
            if slip_mode == "bps":
                parsed_costs["slippage"] = parsed_costs["slippage"] / 10000.0
        stamp_raw = body.get("stamp_rate")
        stamp_rate = None if stamp_raw is None else _num(stamp_raw, "印花税率", 0, 0.01)
        t_plus = body.get("t_plus")
        if t_plus is not None and not isinstance(t_plus, bool):
            raise Fail(400, "T+1 开关必须是布尔值")
        limit_check = bool(body.get("limit_check", True))
        benchmark = body.get("benchmark") if isinstance(body.get("benchmark"), str) else None
        with self.look(demo) as con:
            if not importer._exists(con, "daily") or not con.execute(
                    "SELECT 1 FROM daily WHERE trade_date BETWEEN ? AND ? LIMIT 1", [begin, end]).fetchone():
                raise Fail(400, "这段时间没有 A股日线数据")
            names = dict(DEMO_NAMES)
            for table, col in (("fund_basic", "name"), ("index_basic", "name")):
                if importer._exists(con, table) and {"ts_code", col} <= {c for c, _ in importer._columns(con, table)}:
                    names |= {c: n for c, n in con.execute(f"SELECT ts_code, max({col}) FROM {table} GROUP BY 1").fetchall() if n}
        with self.guard:
            if self.py and self.py["status"] != "running" and self.py["health"] != "running":
                self.py["proc"].wait()  # 已经送完结果，正在退出
            if self.py and self.py["proc"].poll() is None:
                raise Fail(409, "上一个脚本还在跑，等它跑完，或者先点停止")
            if not demo:
                self.idle()
            run = {"id": uuid.uuid4().hex, "src": src, "title": title.strip()[:60] or "没起名的脚本", "sample": demo,
                   "whole": runner.whole_market(src), "status": "running", "done": 0, "total": 0, "day": None, "logs": [],
                   "error": None, "result": None, "health": None, "health_done": 0, "health_total": 0}
            with self.lock:  # 等那个进程打开了数据库再放手，免得别处正好用读写方式打开
                run["proc"] = runner.start({
                    "db": str(self.sample_path if demo else self.db_path), "src": src,
                    "start": str(begin), "end": str(end), "cash": cash, "health": True, "names": names,
                    "adj_mode": adj_mode, "costs": parsed_costs, "slip_mode": "ticks" if slip_mode == "ticks" else "pct",
                    "stamp_rate": stamp_rate, "t_plus": t_plus, "limit_check": limit_check, "benchmark": benchmark,
                })
                head = run["proc"].stdout.readline()
            self.py = run
        threading.Thread(target=self._follow, args=(run, head), daemon=True).start()
        return {"id": run["id"]}

    def _follow(self, run: dict, head: str) -> None:
        """一行一行读脚本进程送回来的东西，直到它结束。"""
        proc = run["proc"]
        try:
            for text in self._lines(head, proc):
                m = json.loads(text)
                kind = m.pop("type")
                if kind == "step":
                    run.update(m)
                elif kind == "log":
                    run["logs"].append(m)
                elif kind == "error":
                    run.update(error=m, status="error" if run["result"] is None else run["status"])
                elif kind == "done":
                    self.timing[run["sample"], run["whole"]] = round(m["seconds"], 1)
                    out = python_result(run, m)
                    self._keep(out)
                    run.update(result=out["id"], health="running", status="done")
                    began = time.monotonic()
                elif kind == "hstep":
                    run.update(health_done=m["done"], health_total=m["total"])
                elif kind == "health":
                    if run["result"] in self.results:
                        self.results[run["result"]]["health"] = m
                    run["health"] = "done"
                    self.timing[run["sample"], run["whole"], "health"] = round(time.monotonic() - began, 1)
        except Exception as e:
            log_error(e)
            proc.kill()
        proc.wait()
        if run["status"] == "running":
            print(f"脚本进程中途断了，退出码 {proc.returncode}", file=sys.stderr)
            run.update(status="error", error={"line": 0, "text": "脚本中途断了，可能是电脑内存不够。可以把时间缩短一些再试"})
        if run["health"] == "running":
            run["health"] = None

    @staticmethod
    def _lines(head, proc):
        if head:
            yield head
            yield from proc.stdout

    def _py(self, rid) -> dict:
        if not self.py or self.py["id"] != rid:
            raise Fail(404, "没有这次运行")
        return self.py

    def py_job(self, q) -> dict:
        run, after = self._py(q.get("id")), q.get("after", "0")
        return {**{k: run[k] for k in ("status", "done", "total", "day", "error", "result", "health", "health_done", "health_total")},
                "logs": run["logs"][int(after) if after.isdigit() else 0:]}

    def py_stop(self, body) -> dict:
        run = self._py(body.get("id"))
        if run["proc"].poll() is None:
            if run["status"] == "running":
                run["status"] = "stopped"
            run["proc"].kill()
            run["proc"].wait()
        return {}

    def _any_result(self, rid) -> dict:
        return self.results.get(rid) or self.get_record({"id": rid})

    def py_result(self, q) -> dict:
        r = self._any_result(q.get("id"))
        if r["rule"]["template"] != "python":
            raise Fail(404, "没有这次结果")
        return r

    def py_bars(self, q) -> dict:
        """一只股票在这次回测里每天的开高低收（同时返回 raw_bars 与后复权 hfq_bars）。"""
        r, code = self.py_result(q), q.get("code")
        if code not in r["names"]:
            raise Fail(404, "这次回测没有买卖过这一只")
        adj_mode = r["rule"].get("adj_mode", "hfq")
        with self.look(r["rule"]["sample"]) as con:
            hfq_bars, raw_bars, factors = runner._load_code_bars(con, code, r["dates"], adj_mode)
        if not any(raw_bars):
            raise Fail(404, "数据里已经没有这一只了，看不了 K 线")
        # NOTE: Keep `bars` as raw_bars for backward compatibility with legacy portfolio valuation check, and expose `hfq_bars` + `factors`!
        return {"bars": raw_bars, "hfq_bars": hfq_bars, "raw_bars": raw_bars, "factors": factors}

    # ---- 接口：回测和记录 ----
    def _build_sample(self) -> None:
        with tempfile.TemporaryDirectory(dir=self.tmp, ignore_cleanup_errors=True) as d:
            for f in (self.sample_path, self.sample_path.with_name(self.sample_path.name + ".wal")):
                f.unlink(missing_ok=True)
            with self.db(self.sample_path) as con:
                for p in sample.all_packs(Path(d)):
                    importer.import_zip(con, p)

    def backtest(self, body) -> dict:
        s = parse_spec(body)
        if s["sample"]:  # 示例数据单独放一个库，不和用户自己的数据混在一起
            self.ready_sample()
        bench_series = None
        with self.look(s["sample"]) as con:
            new = market.renamed(con, s["code"]).get(s["code"])
            if market.cut_off(con, {s["code"]: new} if new else {}):
                raise Fail(400, market.CUT_OFF.format(s["code"], new))
            if new:
                old, s["code"], s["params"]["code"] = s["code"], new, new
            try:
                m = market.load(con, s["code"], period=s["period"], start=s["start"], end=s["end"], adj_mode=s["adj_mode"] or "hfq")
            except KeyError as e:
                raise Fail(400, e.args[0]) from None
            m.names[s["code"]] = code_name(con, s["code"])
            b_code = s.get("benchmark")
            if b_code and b_code != "hold" and s["period"] == "1d":
                bench_series = _load_bench_series(con, b_code, m, s)
        out = {"id": uuid.uuid4().hex, **run_spec(m, s, bench_series=bench_series)}
        if new:
            out["notes"].insert(0, f"{old} 已换成 {new}：公司换过代码，新代码下面有从头到尾的行情")
        if s.get("adj_mode") is None:
            # Keep strict equality on legacy test assertions when adj_mode not specified
            for k in ("bench", "raw_bars", "hfq_bars", "factors", "raw_lines", "hfq_lines", "round_trips", "attribution", "quant_metrics"):
                out.pop(k, None)
            for tr in out["trades"]:
                for tk in ("code", "tag", "hfq_price", "commission", "stamp", "slip_cost"):
                    tr.pop(tk, None)
        self._keep(out)
        return out

    def _keep(self, out: dict) -> None:
        with self.guard:
            self.results[out["id"]] = out
            while len(self.results) > 20:
                self.results.popitem(last=False)

    def _record(self, rid, suffix: str = ".json") -> Path:
        path = self.records_dir / f"{rid}{suffix}"
        if not isinstance(rid, str) or not re.fullmatch(r"[0-9a-f]{32}", rid) or not path.exists():
            raise Fail(404, "没有这条记录")
        return path

    def list_records(self, q) -> dict:
        out, bad = [], 0
        for f in self.records_dir.glob("*.json"):
            try:
                out.append(brief(json.loads(f.read_text(encoding="utf-8"))))
            except (ValueError, KeyError, TypeError):
                bad += 1
        return {"records": sorted(out, key=lambda r: r["saved_at"], reverse=True), "bad": bad}

    def get_record(self, q) -> dict:
        return json.loads(self._record(q.get("id")).read_text(encoding="utf-8"))

    def save_record(self, body) -> dict:
        """只存这次启动后跑出来的结果，页面不能自己传数字进来。"""
        r = self.results.get(body.get("id"))
        if r is None:
            raise Fail(404, "这次结果已经不在了，请重新跑一次再存")
        if self.py and self.py["result"] == r["id"] and self.py["health"] == "running":
            raise Fail(409, "体检还没算完，算完再存")
        rec = {**r, "saved_at": datetime.now().isoformat(timespec="seconds")}
        path = self.records_dir / f"{r['id']}.json"
        if not path.exists():
            part = path.with_suffix(".part")
            part.write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
            part.replace(path)
        return brief(rec)

    def delete_record(self, body) -> dict:
        path = self._record(body.get("id"))
        path.replace(path.with_suffix(".trash"))  # 下次启动时才真正删掉，这之前可以撤销
        return {}

    def restore_record(self, body) -> dict:
        path = self._record(body.get("id"), ".trash")
        path.replace(path.with_suffix(".json"))
        return {}


def _load_bench_series(con, b_code: str, m: market.Market, s: dict) -> dict | None:
    try:
        bm = market.load(con, b_code, period="1d")
    except KeyError:
        return None
    cash0 = float(s["cash"] or rules.default_cash(m.specs[s["code"]]))
    times = [t for t in m.times if (s["start"] is None or day_of(t) >= day_of(s["start"])) and (s["end"] is None or day_of(t) <= day_of(s["end"]))]
    if not times:
        return None
    b0 = bm.last_bar(b_code, times[0])
    if b0 is None or b0.close <= 0:
        return None
    p0 = b0.close * b0.factor
    vals = []
    top, dd = 1.0, 0.0
    for t in times:
        bt = bm.last_bar(b_code, day_of(t))
        ratio = (bt.close * bt.factor) / p0 if bt else 1.0
        top = max(top, ratio)
        dd = max(dd, 1.0 - ratio / top)
        vals.append(round(ratio * cash0, 2))
    return {"code": b_code, "name": code_name(con, b_code), "ret": vals[-1] / cash0 - 1.0, "dd": dd, "vals": vals}


GET = {"/api/state": App.state, "/api/job": App.get_job, "/api/table": App.preview, "/api/grants": App.grants,
       "/api/records": App.list_records, "/api/record": App.get_record, "/api/codes": App.codes,
       "/api/examples": App.list_examples, "/api/scripts": App.list_scripts, "/api/py/spec": App.py_spec,
       "/api/py/range": App.py_range, "/api/py/job": App.py_job,
       "/api/py/result": App.py_result, "/api/py/bars": App.py_bars}
POST = {"/api/inspect": App.inspect, "/api/upload/cancel": App.cancel_upload, "/api/import": App.do_import,
        "/api/pipeline/inspect": App.pipeline_inspect, "/api/pipeline/validate": App.pipeline_validate,
        "/api/pipeline/materialize": App.pipeline_materialize, "/api/demo/bootstrap": App.demo_bootstrap,
        "/api/scripts/save": App.save_script, "/api/scripts/delete": App.delete_script,
        "/api/table/export": App.export, "/api/table/reveal": App.reveal, "/api/table/delete": App.drop_table,
        "/api/key": App.save_key, "/api/key/forget": App.forget_key, "/api/sync": App.sync, "/api/backtest": App.backtest,
        "/api/records/save": App.save_record, "/api/records/delete": App.delete_record,
        "/api/records/restore": App.restore_record, "/api/to-code": App.to_code, "/api/py/check": App.py_check,
        "/api/py/contract": App.py_contract,
        "/api/py/run": App.py_run, "/api/py/stop": App.py_stop}


def log_error(e: BaseException) -> None:
    """只写错误类型和出错的位置，不写错误内容：里面可能带着请求里的东西。"""
    print(f"出错 {type(e).__name__}\n{''.join(traceback.format_tb(e.__traceback__))}", file=sys.stderr)


class Handler(BaseHTTPRequestHandler):
    app: App
    server_version, sys_version = "zsbt", ""

    def log_message(self, *a) -> None:
        pass

    def _send(self, status: int, data: bytes, ctype: str) -> None:
        self.send_response(status)
        for k, v in {"Content-Type": f"{ctype}; charset=utf-8", "Content-Length": str(len(data)), "Cache-Control": "no-store",
                     "Content-Security-Policy": CSP, "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer"}.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _json(self, status: int, body) -> None:
        self._send(status, json.dumps(body, ensure_ascii=False, default=str).encode(), "application/json")

    def _guard(self, is_api: bool, write: bool) -> None:
        hosts = {f"{h}:{self.server.server_port}" for h in ("127.0.0.1", "localhost")}
        host, origin = self.headers.get("Host"), self.headers.get("Origin")
        if host not in hosts:
            raise Fail(403, "地址不对")
        if (origin is not None or write) and origin != f"http://{host}":
            raise Fail(403, "来源不对")
        if is_api and not hmac.compare_digest(self.headers.get("X-Zsbt-Token", "").encode(), self.app.token.encode()):
            raise Fail(401, "这个地址不对或已经过期，请用软件这次启动时给出的地址打开")

    def _handle(self, write: bool) -> None:
        u = urlsplit(self.path)
        length = int(self.headers.get("Content-Length") or 0) if (self.headers.get("Content-Length") or "0").isdigit() else 0
        unread = length
        try:
            try:
                self._guard(u.path.startswith("/api/"), write)
                query = {k: v[0] for k, v in parse_qs(u.query).items()}
                if not write and u.path in STATIC:
                    name, ctype = STATIC[u.path]
                    return self._send(200, (UI / name).read_bytes(), ctype)
                if write and u.path == "/api/upload":
                    name = self.app.check_upload(query.get("name", ""), length)
                    unread = 0
                    self.connection.settimeout(60)
                    return self._json(200, self.app.upload(name, length, self.rfile))
                fn = (POST if write else GET).get(u.path)
                if fn is None:
                    raise Fail(404, "没有这个地址")
                if not write:
                    return self._json(200, fn(self.app, query))
                if length > MAX_JSON:
                    raise Fail(413, "内容太长")
                unread = 0
                try:
                    body = json.loads(self.rfile.read(length) or b"{}")
                except ValueError:
                    body = None
                if not isinstance(body, dict):
                    raise Fail(400, "请求的内容读不懂")
                self._json(200, fn(self.app, body))
            except Fail as e:
                self.rfile.read(min(unread, MAX_JSON))  # 读掉再回，不然对方可能收不到回答
                self._json(e.status, {"error": str(e), **e.extra})
        except (ConnectionError, TimeoutError):
            pass
        except Exception as e:
            log_error(e)
            self._json(500, {"error": "软件出了意外的错误，请再试一次"})

    def do_GET(self) -> None:
        self._handle(False)

    def do_POST(self) -> None:
        self._handle(True)


class Server(ThreadingHTTPServer):
    allow_reuse_address = sys.platform != "win32"  # Windows 上开着它，两个程序能同时占住一个端口

    def server_bind(self):
        """原来的写法会去局域网里问这台电脑叫什么，Mac 会因此弹出「允许查找本地网络上的设备」。这里用不到名字。"""
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


def make_server(app: App, port: int = 0) -> ThreadingHTTPServer:
    srv = Server(("127.0.0.1", port), type("BoundHandler", (Handler,), {"app": app}))
    srv.daemon_threads = True
    return srv


def url_of(app: App, srv: ThreadingHTTPServer) -> str:
    return f"http://127.0.0.1:{srv.server_port}/?token={app.token}"


def default_dir() -> Path:
    if sys.platform == "darwin":
        root = Path.home() / "Library/Application Support"
    elif sys.platform == "win32":
        root = win.data_dir()
    else:
        root = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    return root / "zhishu-backtest"


def main(argv: list[str] | None = None, *, auto_open: bool = False) -> None:
    p = argparse.ArgumentParser(prog="aziquant" if auto_open else "python -m zsbt.server", description="启动知数回测 AziQuant Pro V2 本机工作台")
    p.add_argument("--port", type=int, default=8765, help="端口，被占用时自动换一个")
    p.add_argument("--data-dir", default=str(default_dir()), help="数据库和记录放在哪个文件夹")
    p.add_argument("--api-base", default=os.environ.get("ZSBT_API_BASE"), help="数据服务的地址，不写就不联网")
    p.add_argument("--open", dest="open_browser", action="store_true", default=auto_open, help="启动后自动用本机浏览器打开工作台")
    p.add_argument("--no-open", dest="open_browser", action="store_false", help="仅启动本机服务，不自动弹开浏览器")
    runner.utf8()
    a = p.parse_args(argv)
    app = App(a.data_dir, a.api_base)
    try:
        srv = make_server(app, a.port)
    except OSError:
        srv = make_server(app)
    url = url_of(app, srv)
    print(f"用浏览器打开：{url}\n按 Ctrl+C 退出", flush=True)
    if a.open_browser:
        import webbrowser
        threading.Timer(0.25, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if app.py:
            app.py["proc"].kill()
        srv.server_close()


def quickstart(argv: list[str] | None = None) -> None:
    """`aziquant` / `python -m zsbt` 一键启动入口：默认自动打开本机浏览器并呈现开箱全绿工作台。"""
    main(argv, auto_open=True)


if __name__ == "__main__":
    main()
