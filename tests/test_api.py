"""数据 API：用本机假服务测试，不连真服务，不用真 Key。"""
import json
import threading
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import pytest

from zsbt import api, importer, sample

KEY = "zsdk_" + "T" * 43  # 测试用的假 Key
TODAY = date(2026, 1, 20)


class Fake:
    def __init__(self, grants, accepted=True, busy_once=False):
        self.grants = grants
        self.accepted = accepted
        self.busy_once = busy_once
        self.requests = []
        self.accept_calls = 0


def make_handler(fake: Fake):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body, headers=None):
            data = json.dumps(body, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def _auth(self):
            if self.headers.get("Authorization") != f"Bearer {KEY}":
                self._send(401, {"detail": "Key 无效"})
                return False
            return True

        def do_POST(self):
            if not self._auth():
                return
            fake.accept_calls += 1
            fake.accepted = True
            self._send(200, {"accepted": True})

        def do_GET(self):
            u = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            fake.requests.append((u.path, q))
            if not self._auth():
                return
            if u.path == "/api/v1/open/me":
                return self._send(200, {"terms": {"version": "2026-12-22", "accepted": fake.accepted},
                                        "grants": fake.grants})
            if fake.busy_once:
                fake.busy_once = False
                return self._send(429, {"detail": "太快了"}, {"Retry-After": "0"})
            scope = {"/api/v1/open/stock/daily": "stock_daily", "/api/v1/open/index/daily": "index_daily"}.get(u.path)
            if u.path == "/api/v1/open/futures/main":
                scope = "futures_daily" if q.get("freq") == "1d" else "futures_minute"
            g = next((g for g in fake.grants if g["scope"] == scope), None)
            if g is None or g["status"] != "active":
                return self._send(403, {"detail": "没有开通这项数据"})
            d = date.fromisoformat(q["trade_date"])
            if d > TODAY - timedelta(days=2):
                return self._send(200, {"status": "empty", "latest_available_date": str(TODAY - timedelta(days=2)),
                                        "rows": []})
            if d.weekday() >= 5:
                return self._send(200, {"status": "empty", "latest_available_date": None, "rows": []})
            if scope == "stock_daily":
                rows = [{"stock_code": c, "trade_date": str(d), "open": 10.0, "high": 10.5, "low": 9.8, "close": 10.2,
                         "pre_close": 10.0, "change": 0.2, "change_pct": 2.0, "volume": 123400, "amount": 1258680.0,
                         "adj_factor": 1.0} for c in ("DEMOA", "DEMOB")]
            elif scope == "futures_daily":
                rows = [{"product": q["product"], "trade_date": str(d), "contract_code": q["product"] + "2603",
                         "open": 4000, "high": 4010, "low": 3990, "close": 4005, "pre_close": 4000, "settle": 4004,
                         "pre_settle": 4001, "volume": 100, "amount": 120000000.0, "open_interest": 5000}]
            else:
                rows = []
            return self._send(200, {"status": "ok", "rows": rows}, {"X-Quota-Calls-Remaining": "7999"})

    return H


@pytest.fixture()
def server():
    servers = []

    def start(fake):
        s = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(fake))
        threading.Thread(target=s.serve_forever, daemon=True).start()
        servers.append(s)
        return f"http://127.0.0.1:{s.server_port}"

    yield start
    for s in servers:
        s.shutdown()


GRANTS = [
    {"scope": "stock_daily", "name": "A 股日线", "status": "active", "expires_at": "2026-03-01 16:00", "open": True},
    {"scope": "futures_daily", "name": "股指期货主力连续日线", "status": "none", "expires_at": None, "open": True},
    {"scope": "futures_minute", "name": "股指期货主力连续 1 分钟", "status": "expired", "expires_at": "2026-01-01 16:00", "open": True},
    {"scope": "stock_minute", "name": "A 股 1 分钟", "status": "active", "expires_at": "2026-03-01 16:00", "open": False},
]


def db_with_history(tmp_path, last: date):
    con = importer.connect(tmp_path / "db.duckdb")
    days = [d for d in sample.calendar(date(2025, 11, 3), TODAY + timedelta(days=30)) if d <= last]
    importer.import_zip(con, sample.stock_pack(tmp_path / "p", days=days))
    return con


def test_only_bought_and_open_scopes_are_requested(tmp_path, server):
    fake = Fake(GRANTS)
    base = server(fake)
    con = db_with_history(tmp_path, date(2026, 1, 9))
    reps = {r.scope: r for r in api.sync(con, api.Client(base, KEY, interval=0), TODAY)}
    assert reps["futures_daily"].state == "没有开通"
    assert reps["futures_minute"].state == "已到期"
    assert reps["stock_minute"].state == "暂未开放"
    assert reps["stock_daily"].state == "已更新"
    paths = {p for p, _ in fake.requests}
    assert paths == {"/api/v1/open/me", "/api/v1/open/stock/daily"}  # 没买的、没开放的一次都没请求


def test_fills_missing_days_and_converts_units(tmp_path, server):
    fake = Fake(GRANTS)
    con = db_with_history(tmp_path, date(2026, 1, 9))
    rep = next(r for r in api.sync(con, api.Client(server(fake), KEY, interval=0), TODAY) if r.scope == "stock_daily")
    assert rep.days_added == ["2026-01-12", "2026-01-13", "2026-01-14", "2026-01-15", "2026-01-16"]
    vol, amt, tc = con.execute("SELECT vol, amount, trade_date FROM daily WHERE ts_code='DEMOA' AND trade_date = DATE '2026-01-12'").fetchone()
    assert (vol, amt) == (1234.0, 1258.68)  # 股 → 手，元 → 千元
    # 再点一次「更新」：已经补过的日子不再请求
    fake.requests.clear()
    rep2 = next(r for r in api.sync(con, api.Client(server(fake), KEY, interval=0), TODAY) if r.scope == "stock_daily")
    assert rep2.rows_added == 0
    asked = sorted(q["trade_date"] for p, q in fake.requests if p.endswith("stock/daily"))
    assert all(d > "2026-01-16" for d in asked)


def test_terms_never_accepted_automatically(tmp_path, server):
    fake = Fake(GRANTS, accepted=False)
    con = db_with_history(tmp_path, date(2026, 1, 9))
    with pytest.raises(api.NeedTerms):
        api.sync(con, api.Client(server(fake), KEY, interval=0), TODAY)
    assert fake.accept_calls == 0
    assert [p for p, _ in fake.requests] == ["/api/v1/open/me"]


def test_retry_after_on_429(tmp_path, server):
    fake = Fake(GRANTS, busy_once=True)
    con = db_with_history(tmp_path, date(2026, 1, 13))
    waits = []
    c = api.Client(server(fake), KEY, interval=0, sleep=waits.append)
    rep = next(r for r in api.sync(con, c, TODAY) if r.scope == "stock_daily")
    assert rep.state == "已更新" and 0.0 in waits


def test_old_gap_explained(tmp_path, server):
    fake = Fake(GRANTS)
    con = db_with_history(tmp_path, date(2025, 11, 28))
    rep = next(r for r in api.sync(con, api.Client(server(fake), KEY, interval=0), TODAY) if r.scope == "stock_daily")
    assert "请导入数据包" in rep.message


def test_key_never_stored_or_shown(tmp_path, server):
    fake = Fake(GRANTS)
    con = db_with_history(tmp_path, date(2026, 1, 9))
    c = api.Client(server(fake), KEY, interval=0)
    api.sync(con, c, TODAY)
    assert KEY not in repr(c)
    bad = api.Client(server(fake), KEY[:-1] + "X", interval=0)
    with pytest.raises(api.ApiError) as e:
        bad.me()
    assert KEY[:-1] not in str(e.value)
    con.close()
    raw = (tmp_path / "db.duckdb").read_bytes()
    assert KEY.encode() not in raw


def test_redact():
    assert api.redact(f"错误：{KEY} 无效", KEY) == "错误：（Key 已隐去） 无效"


def test_keychain_roundtrip(monkeypatch):
    import keyring
    from keyring.backend import KeyringBackend

    class Mem(KeyringBackend):
        priority = 1
        store = {}

        def set_password(self, s, u, p):
            self.store[(s, u)] = p

        def get_password(self, s, u):
            return self.store.get((s, u))

        def delete_password(self, s, u):
            self.store.pop((s, u), None)

    old = keyring.get_keyring()
    keyring.set_keyring(Mem())
    try:
        from zsbt import secret
        assert secret.looks_like_key(KEY) and not secret.looks_like_key("hello")
        secret.save_key(" " + KEY + "\n")
        assert secret.load_key() == KEY
        secret.forget_key()
        assert secret.load_key() is None
    finally:
        keyring.set_keyring(old)
