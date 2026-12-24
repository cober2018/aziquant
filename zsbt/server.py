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
import subprocess
import sys
import tempfile
import threading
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

from . import api, health, importer, market, notes, rules, sample, secret, strategies
from .engine import Context, Engine, day_of
from .metrics import round_trips, summarize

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
}
DEMO_NAMES = {"DEMOA": "示例股票 A", "DEMOB": "示例股票 B", "DEMOETF": "示例 ETF", "DEMOCB": "示例可转债",
              "DEMOF": "示例股指期货", "DEMOIDX": "示例指数"}
NAME_COLS = (("stock_basic", "name"), ("fund_basic", "name"), ("cb_daily", "bond_short_name"), ("index_basic", "name"))

PARAM_RANGE = {"short": (1, 250), "long": (2, 250), "max_days": (0, 999), "step": (1, 50), "units": (2, 50)}
SPEC_KEYS = {"template", "params", "code", "sample", "cash", "start", "end", "lots", "costs"}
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
    start, end = _day(spec.get("start"), "开始日期"), _day(spec.get("end"), "结束日期")
    if start and end and start >= end:
        raise Fail(400, "开始日期要早于结束日期")
    costs = spec.get("costs") or {}
    if not isinstance(costs, dict) or set(costs) - {"commission_rate", "min_commission", "slippage"}:
        raise Fail(400, "交易成本只能改佣金率、最低佣金和滑点")
    cash = spec.get("cash")
    return {"template": template, "params": {**params, "code": code}, "code": code, "sample": bool(spec.get("sample")),
            "cash": None if cash is None else _num(cash, "本金", 1, 1e12), "start": start, "end": end,
            "lots": _num(spec.get("lots", rules.DEFAULT_LOTS), "手数", 1, 1000, whole=True), "costs": costs}


def code_name(con, code: str) -> str:
    if code in DEMO_NAMES:
        return DEMO_NAMES[code]
    for table, col in NAME_COLS:
        if importer._exists(con, table) and {"ts_code", col} <= {c for c, _ in importer._columns(con, table)}:
            r = con.execute(f"SELECT max({col}) FROM {table} WHERE ts_code = ?", [code]).fetchone()
            if r[0]:
                return r[0]
    return code


def run_spec(m: market.Market, s: dict) -> dict:
    """跑一次回测和体检，整理成页面要的样子。数字都来自 engine、metrics、health。"""
    code, params = s["code"], s["params"]
    spec = m.specs[code]
    if params.get("direction") == "short" and not spec.short:
        raise Fail(400, "只有股指期货能做空")
    top = {"commission_rate": 0.003, "min_commission": 50, "slippage": 10 if spec.kind == "future" else 0.05}
    costs = replace(rules.DEFAULT_COSTS[spec.kind],
                    **{k: _num(v, "交易成本", 0, top[k]) for k, v in s["costs"].items()})
    kw = dict(cash=s["cash"] or rules.default_cash(spec), costs=costs, start=s["start"], end=s["end"], lots=s["lots"])
    try:
        eng = Engine(m, strategies.make(s["template"])(params), **kw)
    except ValueError as e:
        raise Fail(400, str(e)) from None
    res = eng.run()
    hold = Engine(m, strategies.make("buy_hold")({"code": code}), **kw).run()
    hc = health.check(m, s["template"], params, **kw)
    sm, trips = summarize(res, m), round_trips(res, m)

    times = [t for t, _ in res.equity]
    at = {t: i for i, t in enumerate(times)}
    bars = []
    for t in times:
        b = m.tradable(code, t)
        last = b or m.last_bar(code, t)
        bars.append([b.open, b.high, b.low, b.close, 0] if b else [last.close] * 4 + [1])
    lines = []
    if s["template"] == "ma_cross":  # 均线按复权价算，再换回当天的价格，才能和 K 线画在一起
        for n in (params["short"], params["long"]):
            vals = []
            for t in times:
                px, b = Context(eng, t).closes(code, n), m.last_bar(code, t)
                vals.append((sum(px) / n - b.offset) / b.factor if len(px) == n else None)
            lines.append({"label": f"{n} 日均线", "vals": vals})

    trades, slip = [], 0.0
    for t in res.trades:
        b = m.tradable(code, t.t)
        row = {"i": at[t.t], "sig": at.get(t.signal_t), "side": t.side, "status": t.status, "action": t.action,
               "reason": t.reason, "note": t.note, "price": t.price, "open": b.open if b else None, "qty": t.qty,
               "amount": t.amount, "fee": t.commission + t.stamp, "why_not": why_not(t.note), "pnl": None}
        if t.status == "filled":
            slip += abs(t.price - b.open) * t.qty * spec.multiplier
            done = [r for r in trips if r.closed == t.t]
            if len(done) == 1 and abs(done[0].qty - t.qty) < 1e-6:  # 分批卖出的不拆，免得和实际对不上
                row["pnl"] = done[0].pnl
        trades.append(row)

    return {
        "rule": {"template": s["template"], "params": {k: v for k, v in params.items() if k != "code"}, "code": code,
                 "name": m.names.get(code, code), "kind": spec.kind, "sample": s["sample"], "cash": res.cash0,
                 "start": str(day_of(res.start)), "end": str(day_of(res.end)), "lots": s["lots"],
                 "costs": {k: getattr(costs, k) for k in top}},
        "sum": {"ret": sm.total_return, "annual": sm.annual_return, "dd": sm.max_drawdown,
                "dd_from": at.get(sm.dd_peak), "dd_to": at.get(sm.dd_trough), "trades": sm.trades,
                "trips": sm.round_trips, "open_trips": sum(r.closed is None for r in trips),
                "fees": sm.fees, "slip": slip, "final": sm.final},
        "hold": {"ret": hc.items[0].numbers["hold"], "dd": hc.items[0].numbers["hold_dd"], "equity": [v for _, v in hold.equity]},
        "health": {"n": hc.checked, "passed": hc.passed, "made": hc.profitable, "items": [asdict(i) for i in hc.items]},
        "notes": notes.notes(res, m), "stamp": spec.stamp,
        "dates": [str(t) for t in times], "bars": bars, "lines": lines, "equity": [v for _, v in res.equity], "trades": trades,
    }


def brief(rec: dict) -> dict:
    """记录列表里用到的那几项。"""
    h = rec["health"]
    return {"id": rec["id"], "saved_at": rec["saved_at"], "rule": rec["rule"], "sum": rec["sum"],
            "health": {k: h[k] for k in ("n", "passed", "made")}}


class App:
    def __init__(self, data_dir: str | Path, api_base: str | None = None, downloads: str | Path | None = None,
                 interval: float = 1.05):
        self.dir = Path(data_dir)
        self.db_path = self.dir / "data.duckdb"
        self.sample_path = self.dir / "sample.duckdb"
        self.records_dir = self.dir / "records"
        self.tmp = self.dir / "tmp"
        self.downloads = Path(downloads) if downloads else Path.home() / "Downloads"
        self.api_base, self.interval = api_base, interval
        self.token = secrets.token_urlsafe(32)
        shutil.rmtree(self.tmp, ignore_errors=True)  # 上次没收拾完的临时文件
        for d in (self.records_dir, self.tmp):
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
        return {"tables": tables or [], "size": self.db_path.stat().st_size if self.db_path.exists() else 0, "job": busy,
                "records": len(list(self.records_dir.glob("*.json"))), "service": bool(self.api_base), "key_tail": self.key_tail()}

    def get_job(self, q) -> dict:
        if not self.job or self.job["id"] != q.get("id"):
            raise Fail(404, "没有这个任务")
        return self.job

    def check_upload(self, name: str, length: int) -> str:
        name = re.sub(r'[\x00-\x1f/\\:*?"<>|]', "_", name)[-120:]
        if not name.lower().endswith(".zip"):
            raise Fail(415, "现在只能导入我们的数据包（.zip）。CSV、Excel 表格还不支持")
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
        self.idle()
        with self.db() as con:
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
                con.execute(f"COPY (SELECT * EXCLUDE (_ver) FROM {importer._q(t['id'])}{by}) TO '{target}' (FORMAT csv, HEADER)")
            self.exported = out
            return {"file": out.name, "folder": self.downloads.name}

        return self.start_job("export", "正在导出", work)

    def reveal(self, body) -> dict:
        """只打开刚导出的那个文件所在的文件夹，不接受页面传来的路径。"""
        if not self.exported or not self.exported.exists():
            raise Fail(404, "刚导出的文件已经不在了")
        cmd = {"darwin": ["open", "-R", str(self.exported)], "win32": ["explorer", f"/select,{self.exported}"]}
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

    # ---- 接口：回测和记录 ----
    def _build_sample(self) -> None:
        with tempfile.TemporaryDirectory(dir=self.tmp) as d:
            for f in (self.sample_path, self.sample_path.with_name(self.sample_path.name + ".wal")):
                f.unlink(missing_ok=True)
            with self.db(self.sample_path) as con:
                for p in sample.all_packs(Path(d)):
                    importer.import_zip(con, p)

    def backtest(self, body) -> dict:
        s = parse_spec(body)
        if s["sample"]:  # 示例数据单独放一个库，不和用户自己的数据混在一起
            with self.guard:
                if not self._sample_ready:
                    self._build_sample()
                    self._sample_ready = True
        else:
            self.idle()
        with self.db(self.sample_path if s["sample"] else None) as con:
            try:
                m = market.load(con, s["code"])
            except KeyError as e:
                raise Fail(400, e.args[0]) from None
            m.names[s["code"]] = code_name(con, s["code"])
        out = {"id": uuid.uuid4().hex, **run_spec(m, s)}
        with self.guard:
            self.results[out["id"]] = out
            while len(self.results) > 20:
                self.results.popitem(last=False)
        return out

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


GET = {"/api/state": App.state, "/api/job": App.get_job, "/api/table": App.preview, "/api/grants": App.grants,
       "/api/records": App.list_records, "/api/record": App.get_record}
POST = {"/api/inspect": App.inspect, "/api/upload/cancel": App.cancel_upload, "/api/import": App.do_import,
        "/api/table/export": App.export, "/api/table/reveal": App.reveal, "/api/table/delete": App.drop_table,
        "/api/key": App.save_key, "/api/key/forget": App.forget_key, "/api/sync": App.sync, "/api/backtest": App.backtest,
        "/api/records/save": App.save_record, "/api/records/delete": App.delete_record,
        "/api/records/restore": App.restore_record}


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


def make_server(app: App, port: int = 0) -> ThreadingHTTPServer:
    srv = ThreadingHTTPServer(("127.0.0.1", port), type("BoundHandler", (Handler,), {"app": app}))
    srv.daemon_threads = True
    return srv


def url_of(app: App, srv: ThreadingHTTPServer) -> str:
    return f"http://127.0.0.1:{srv.server_port}/?token={app.token}"


def default_dir() -> Path:
    if sys.platform == "darwin":
        root = Path.home() / "Library/Application Support"
    elif sys.platform == "win32":
        root = Path(os.environ.get("APPDATA") or Path.home())
    else:
        root = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    return root / "zhishu-backtest"


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="python -m zsbt.server", description="启动本机界面")
    p.add_argument("--port", type=int, default=8765, help="端口，被占用时自动换一个")
    p.add_argument("--data-dir", default=str(default_dir()), help="数据库和记录放在哪个文件夹")
    p.add_argument("--api-base", default=os.environ.get("ZSBT_API_BASE"), help="数据服务的地址，不写就不联网")
    a = p.parse_args(argv)
    app = App(a.data_dir, a.api_base)
    try:
        srv = make_server(app, a.port)
    except OSError:
        srv = make_server(app)
    print(f"用浏览器打开：{url_of(app, srv)}\n按 Ctrl+C 退出", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


if __name__ == "__main__":
    main()
