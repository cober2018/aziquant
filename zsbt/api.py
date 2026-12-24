"""数据 API：用买家自己的 Key 补上每天的新数据。

约定：
- Key 只放在系统钥匙串里（见 zsbt/secret.py），不写进数据库、日志、导出文件，也不出现在报错里。
- 先用 /open/me 查买了哪几项；没开通、已到期、暂未开放的不请求。
- 数据 API 条款必须由买家自己点同意（accept_terms 只在界面上点了同意时才调用），sync 不会代为同意。
- 每分钟最多 60 次，两次请求之间至少隔 interval 秒；遇到 429 按 Retry-After 等。
- 每补完一天就写进数据库，断了下次接着补。接口只能取最近 31 天。
- 接口的列名和单位换算成数据包的样子再入库，和数据包合在同一张表里。
"""
from __future__ import annotations

import json
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import duckdb

from . import importer

LOOKBACK_DAYS = 31
PRODUCTS = ("IF", "IH", "IC", "IM")
CST = timezone(timedelta(hours=8))


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


class NeedTerms(Exception):
    """还没同意数据 API 条款。界面应当显示条款，由买家自己点同意。"""

    def __init__(self, version: str):
        super().__init__(f"使用数据接口前，需要先阅读并同意数据 API 条款（版本 {version}）")
        self.version = version


def redact(text: str, key: str | None) -> str:
    if key and text:
        text = text.replace(key, "（Key 已隐去）")
    return text


class Client:
    def __init__(self, base_url: str, key: str, interval: float = 1.05, timeout: float = 30.0,
                 sleep=time.sleep, max_retries: int = 5):
        self._base = base_url.rstrip("/")
        self._key = key
        self.interval = interval
        self.timeout = timeout
        self._sleep = sleep
        self._last = 0.0
        self.max_retries = max_retries
        self.quota: dict = {}

    def __repr__(self) -> str:  # 不让 Key 出现在调试输出里
        return f"Client({self._base!r}, key=***)"

    def _request(self, method: str, path: str, params: dict | None = None, body: dict | None = None) -> dict:
        url = self._base + path + ("?" + urllib.parse.urlencode(params) if params else "")
        data = json.dumps(body).encode() if body is not None else None
        for attempt in range(self.max_retries + 1):
            wait = self._last + self.interval - time.monotonic()
            if wait > 0:
                self._sleep(wait)
            req = urllib.request.Request(url, data=data, method=method)
            req.add_header("Authorization", f"Bearer {self._key}")
            if data is not None:
                req.add_header("Content-Type", "application/json")
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as r:
                    self._last = time.monotonic()
                    for h in ("X-Quota-Calls-Remaining", "X-Quota-Rows-Remaining", "X-Api-Expires-At"):
                        if r.headers.get(h) is not None:
                            self.quota[h] = r.headers.get(h)
                    return json.loads(r.read().decode("utf-8"))
            except urllib.error.HTTPError as e:
                self._last = time.monotonic()
                raw = e.read().decode("utf-8", "replace")
                try:
                    detail = json.loads(raw)
                    msg = detail.get("detail") or detail.get("message") or raw
                    if isinstance(msg, dict):
                        msg = msg.get("message") or json.dumps(msg, ensure_ascii=False)
                except ValueError:
                    msg = raw
                if e.code in (429, 502, 503) and attempt < self.max_retries:
                    self._sleep(float(e.headers.get("Retry-After") or 5))
                    continue
                raise ApiError(e.code, redact(str(msg), self._key)) from None
            except urllib.error.URLError as e:
                if attempt < self.max_retries:
                    self._sleep(5)
                    continue
                raise ApiError(0, "连不上数据服务，请检查网络后再点「更新」") from None
        raise ApiError(0, "数据服务一直忙，稍后再点「更新」")

    def me(self) -> dict:
        return self._request("GET", "/api/v1/open/me")

    def accept_terms(self, version: str) -> dict:
        """只在买家自己点了「同意」之后调用。"""
        return self._request("POST", "/api/v1/open/terms/accept", body={"version": version})

    def get(self, path: str, params: dict) -> dict:
        return self._request("GET", path, params)


# ---- 接口字段换成数据包的样子 ----
def _bar_time(s: str) -> datetime:
    t = datetime.fromisoformat(s)
    return t.astimezone(CST).replace(tzinfo=None) if t.tzinfo else t


def _stock(r: dict) -> dict:
    return {"ts_code": r["stock_code"], "trade_date": r["trade_date"], "open": r.get("open"), "high": r.get("high"),
            "low": r.get("low"), "close": r.get("close"), "pre_close": r.get("pre_close"), "change": r.get("change"),
            "pct_chg": r.get("change_pct"), "vol": None if r.get("volume") is None else r["volume"] / 100,
            "amount": None if r.get("amount") is None else r["amount"] / 1000, "adj_factor": r.get("adj_factor")}


def _index(r: dict) -> dict:
    return {"ts_code": r["index_code"], "trade_date": r["trade_date"], "open": r.get("open"), "high": r.get("high"),
            "low": r.get("low"), "close": r.get("close"), "pre_close": r.get("pre_close"), "change": r.get("change"),
            "pct_chg": r.get("change_pct"), "vol": None if r.get("volume") is None else r["volume"] / 100,
            "amount": None if r.get("amount") is None else r["amount"] / 1000}


def _fut_daily(r: dict) -> dict:
    return {"ts_code": r["product"], "trade_date": r["trade_date"], "open": r.get("open"), "high": r.get("high"),
            "low": r.get("low"), "close": r.get("close"), "pre_close": r.get("pre_close"), "pre_settle": r.get("pre_settle"),
            "settle": r.get("settle"), "volume": r.get("volume"),
            "turnover": None if r.get("amount") is None else r["amount"] / 10000,
            "open_interest": r.get("open_interest"), "fut_code": r["product"], "series_type": "main",
            "mapped_symbol": r.get("contract_code")}


def _fut_minute(r: dict) -> dict:
    return {"ts_code": r["product"], "bar_time": _bar_time(r["bar_time"]), "trade_date": r["trade_date"],
            "open": r.get("open"), "high": r.get("high"), "low": r.get("low"), "close": r.get("close"),
            "vol": r.get("volume"), "amount": r.get("amount"), "fut_code": r["product"]}


@dataclass(frozen=True)
class Feed:
    scope: str
    path: str
    table: str
    convert: object
    params: dict = field(default_factory=dict)
    code: str | None = None  # 这一路只补哪个代码（期货按品种分开补）


FEEDS: dict[str, list[Feed]] = {
    "stock_daily": [Feed("stock_daily", "/api/v1/open/stock/daily", "daily", _stock)],
    "index_daily": [Feed("index_daily", "/api/v1/open/index/daily", "index_daily", _index)],
    "futures_daily": [Feed("futures_daily", "/api/v1/open/futures/main", "main_continuous_daily", _fut_daily,
                           {"product": p, "freq": "1d"}, p) for p in PRODUCTS],
    "futures_minute": [Feed("futures_minute", "/api/v1/open/futures/main", "main_continuous_1m", _fut_minute,
                            {"product": p, "freq": "1min"}, p) for p in PRODUCTS],
}


@dataclass
class ScopeReport:
    scope: str
    name: str
    state: str  # 已更新 / 已是最新 / 没有开通 / 已到期 / 暂未开放 / 还不支持 / 出错
    days_added: list[str] = field(default_factory=list)
    rows_added: int = 0
    latest: str | None = None
    expires_at: str | None = None
    message: str = ""


def _trading_days(con, after: date, until: date) -> list[date]:
    if after >= until:
        return []
    has_cal = con.execute("SELECT count(*) FROM information_schema.tables WHERE table_name = 'trade_calendar'").fetchone()[0]
    if has_cal:
        rows = con.execute("SELECT trade_date FROM trade_calendar WHERE trade_date > ? AND trade_date <= ? ORDER BY 1",
                           [after, until]).fetchall()
        known_until = con.execute("SELECT max(trade_date) FROM trade_calendar").fetchone()[0]
        days = [r[0] for r in rows]
        if known_until is not None and known_until >= until:
            return days
        after = max(after, known_until or after)
    else:
        days = []
    d = after + timedelta(days=1)
    while d <= until:  # 日历没覆盖到的日子，按工作日试，非交易日接口会回 empty
        if d.weekday() < 5:
            days.append(d)
        d += timedelta(days=1)
    return days


def _last_day(con, feed: Feed) -> date | None:
    if not con.execute("SELECT count(*) FROM information_schema.tables WHERE table_name = ?", [feed.table]).fetchone()[0]:
        return None
    where = " WHERE ts_code = ?" if feed.code else ""
    args = [feed.code] if feed.code else []
    return con.execute(f'SELECT max(trade_date) FROM "{feed.table}"{where}', args).fetchone()[0]


def _store(con, feed: Feed, rows: list[dict], ver: str) -> int:
    """把一天的行写成临时 parquet，再走和数据包一样的合并（去重、按版本处理冲突）。"""
    tmp = Path(tempfile.mkdtemp(prefix="zsbt_api_"))
    try:
        src = tmp / "rows.json"
        src.write_text("\n".join(json.dumps(r, default=str, ensure_ascii=False) for r in rows), encoding="utf-8")
        rel = f"read_json_auto('{src}', format='newline_delimited')"
        have = dict(importer._columns(con, importer._q(feed.table))) if importer._exists(con, feed.table) else {}
        want = {"trade_date": "DATE", "bar_time": "TIMESTAMP"}
        cols = []
        for c, _ in importer._columns(con, rel):
            typ = have.get(c) or want.get(c)
            cols.append(f'CAST("{c}" AS {typ}) AS "{c}"' if typ else f'"{c}"')
        out = tmp / "rows.parquet"
        con.execute(f"COPY (SELECT {', '.join(cols)} FROM {rel}) TO '{out}' (FORMAT parquet)")
        return importer._load_file(con, feed.table, out, ver)[1]
    finally:
        for f in tmp.glob("*"):
            f.unlink()
        tmp.rmdir()


def sync(con, client: Client, today: date, scopes: list[str] | None = None, progress=None) -> list[ScopeReport]:
    """补上缺的日子。today 是北京时间的今天。"""
    me = client.me()
    terms = me.get("terms") or {}
    if not terms.get("accepted"):
        raise NeedTerms(terms.get("version", ""))
    ver = importer.version_key(f"v{today:%Y%m%d}")
    earliest = today - timedelta(days=LOOKBACK_DAYS)
    out = []
    for g in me.get("grants", []):
        scope = g.get("scope")
        if scopes and scope not in scopes:
            continue
        rep = ScopeReport(scope, g.get("name", scope), "", expires_at=g.get("expires_at"))
        out.append(rep)
        if g.get("status") == "none":
            rep.state = "没有开通"
            continue
        if g.get("status") == "expired":
            rep.state = "已到期"
            continue
        if not g.get("open", True):
            rep.state = "暂未开放"
            continue
        if scope not in FEEDS:
            rep.state = "还不支持"
            continue
        try:
            for feed in FEEDS[scope]:
                last = _last_day(con, feed)
                floor = earliest - timedelta(days=1)
                if last is not None and last < floor:
                    rep.message = (f"数据库里最后一天是 {last}，接口只能补最近 {LOOKBACK_DAYS} 天，"
                                   f"{last} 到 {earliest} 之间缺的请导入数据包")
                start = max(last or floor, floor)
                for d in _trading_days(con, start, today):
                    try:
                        body = client.get(feed.path, {**feed.params, "trade_date": d.isoformat()})
                    except ApiError as e:
                        if e.status == 422:  # 当天的数据还没到时间
                            break
                        if e.status == 403 and d < earliest + timedelta(days=2):
                            continue  # 刚好落在 31 天边上
                        raise
                    if body.get("status") == "empty":
                        rep.latest = body.get("latest_available_date") or rep.latest
                        if body.get("latest_available_date") and body["latest_available_date"] < d.isoformat():
                            break  # 后面的日子还没更新
                        continue  # 非交易日
                    rows = [feed.convert(r) for r in body.get("rows", [])]
                    if rows:
                        rep.rows_added += _store(con, feed, rows, ver)
                        if d.isoformat() not in rep.days_added:
                            rep.days_added.append(d.isoformat())
                    if progress:
                        progress(scope, feed.code, d)
            rep.state = "已更新" if rep.rows_added else "已是最新"
        except ApiError as e:
            rep.state, rep.message = "出错", str(e)
    return out
