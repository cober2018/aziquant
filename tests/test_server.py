"""本机界面的后端：令牌和来源检查、Key 不外泄、导入、回测、记录存盘。真开一个端口来测。"""
import http.client
import json
import threading
import time
from dataclasses import asdict
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from urllib.parse import quote

import pytest

from zsbt import health, importer, market, notes, sample, secret, server, strategies
from zsbt.engine import Engine
from zsbt.metrics import round_trips, summarize

KEY = "zsdk_" + "T" * 39 + "9x7Q"  # 测试用的假 Key
RULE = {"template": "ma_cross", "code": "DEMOA", "params": {"short": 5, "long": 20, "max_days": 30}, "cash": 10_000}


class Client:
    """一次启动。raw 收着所有响应的原文，用来查有没有漏出 Key。"""

    def __init__(self, tmp, **kw):
        self.app = server.App(tmp / "home", downloads=tmp / "downloads", interval=0, **kw)
        self.srv = server.make_server(self.app)
        self.host = f"127.0.0.1:{self.srv.server_port}"
        self.raw = b""
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def send(self, method, path, body=None, headers=None, drop=()):
        h = {"X-Zsbt-Token": self.app.token, "Host": self.host}
        if method == "POST":
            h["Origin"] = f"http://{self.host}"
        h = {k: v for k, v in {**h, **(headers or {})}.items() if k not in drop}
        data = body if isinstance(body, bytes) else None if body is None else json.dumps(body).encode()
        c = http.client.HTTPConnection("127.0.0.1", self.srv.server_port, timeout=30)
        c.putrequest(method, path, skip_host=True)
        for k, v in h.items():
            c.putheader(k, v)
        if data is not None:
            c.putheader("Content-Length", str(len(data)))
        c.endheaders(data)
        r = c.getresponse()
        text = r.read()
        self.raw += text + str(r.headers).encode()
        c.close()
        return r.status, text

    def ok(self, method, path, body=None):
        status, text = self.send(method, path, body)
        assert status == 200, text.decode()
        return json.loads(text)

    def wait(self, job):
        end = time.time() + 30
        while job["status"] == "running" and time.time() < end:
            time.sleep(0.02)
            job = self.ok("GET", f"/api/job?id={job['id']}")
        return job

    def upload(self, path):
        return self.ok("POST", f"/api/upload?name={quote(path.name)}", path.read_bytes())

    def load(self, path, **pick):
        job = self.wait(self.ok("POST", "/api/import", {"upload": self.upload(path)["upload"], **pick}))
        assert job["status"] == "done", job["error"]
        return job["result"]


@pytest.fixture()
def start(tmp_path, monkeypatch):
    box = {}  # 假的钥匙串，不碰这台电脑上真的
    monkeypatch.setattr(secret, "_kr", lambda: SimpleNamespace(
        set_password=lambda s, a, k: box.__setitem__((s, a), k), get_password=lambda s, a: box.get((s, a)),
        delete_password=lambda s, a: box.pop((s, a))))
    running = []

    def go(**kw):
        running.append(Client(tmp_path, **kw))
        running[-1].keychain = box
        return running[-1]

    yield go
    for c in running:
        c.srv.shutdown()
        c.srv.server_close()


# ---- 安全 ----
def test_rejects_missing_token_and_wrong_source(start):
    c = start()
    assert c.srv.server_address[0] == "127.0.0.1"
    assert c.send("GET", "/api/state")[0] == 200
    routes = [("GET", p) for p in server.GET] + [("POST", p) for p in [*server.POST, "/api/upload?name=a.zip"]]
    for method, path in routes:
        body = {} if method == "POST" else None
        assert c.send(method, path, body, drop=("X-Zsbt-Token",))[0] == 401, path
        assert c.send(method, path, body, {"X-Zsbt-Token": "x"})[0] == 401, path
        assert c.send(method, path, body, {"Host": "evil.example"})[0] == 403, path
        assert c.send(method, path, body, {"Host": "evil.example", "Origin": "http://evil.example"})[0] == 403, path
        for origin in ("http://evil.example", "null", f"https://{c.host}", "http://127.0.0.1:1"):
            assert c.send(method, path, body, {"Origin": origin})[0] == 403, path
        if method == "POST":
            assert c.send(method, path, body, drop=("Origin",))[0] == 403, path
    assert c.app.token.encode() not in c.raw


def test_static_files_only_from_list(start):
    c = start()
    status, page = c.send("GET", "/", drop=("X-Zsbt-Token",))
    assert status == 200 and c.app.token.encode() not in page
    assert c.send("GET", "/", headers={"Host": "evil.example"})[0] == 403
    for path in ("/../server.py", "/%2e%2e/server.py", "/api/../app.py", "/data.duckdb"):
        assert c.send("GET", path)[0] in (401, 404)
    for name, _ in server.STATIC.values():  # 不用外网资源
        assert b"https://" not in (server.UI / name).read_bytes()


def fake_service(accepted):
    seen = {"accept": 0}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def reply(self, code, body):
            self.send_response(code)
            self.end_headers()
            self.wfile.write(json.dumps(body).encode())

        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            seen["accept"] += 1
            seen["ok"] = True
            self.reply(200, {})

        def do_GET(self):
            if self.headers["Authorization"] != f"Bearer {KEY}":
                return self.reply(401, {"detail": self.headers["Authorization"]})  # 故意把 Key 写回来
            if self.path.endswith("/me"):
                return self.reply(200, {"terms": {"version": "v9", "accepted": accepted or "ok" in seen}, "grants": [
                    {"scope": "stock_daily", "name": "A 股日线", "status": "active", "open": True},
                    {"scope": "futures_daily", "name": "期指日线", "status": "none", "open": True}]})
            self.reply(500, {"detail": f"坏了 {KEY}"})

    s = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s, seen


def test_key_goes_only_to_keychain(start, tmp_path, capfd):
    svc, seen = fake_service(accepted=False)
    c = start(api_base=f"http://127.0.0.1:{svc.server_port}")
    assert c.send("POST", "/api/key", {"key": "abc"})[0] == 400
    wrong = KEY[:-4] + "zzzz"
    assert c.send("POST", "/api/key", {"key": wrong})[0] == 400
    # 没有同意条款：不存 Key，也不替用户同意
    assert c.ok("POST", "/api/key", {"key": KEY}) == {"need_terms": "v9"}
    assert c.ok("POST", "/api/key", {"key": KEY, "accept": "v8"}) == {"need_terms": "v9"}
    assert not c.keychain and seen["accept"] == 0
    assert c.ok("POST", "/api/key", {"key": KEY, "accept": "v9"}) == {"key_tail": "9x7Q"}
    assert list(c.keychain.values()) == [KEY] and seen["accept"] == 1
    assert c.ok("GET", "/api/state")["key_tail"] == "9x7Q"
    assert [g["state"] for g in c.ok("GET", "/api/grants")["grants"]] == ["可以更新", "没有开通"]
    job = c.wait(c.ok("POST", "/api/sync", {}))
    assert [r["state"] for r in job["result"]] == ["出错", "没有开通"]
    c.ok("POST", "/api/key/forget", {})
    assert not c.keychain and c.ok("GET", "/api/state")["key_tail"] is None
    svc.shutdown()
    out = capfd.readouterr()
    for k in (KEY, wrong):
        assert k.encode() not in c.raw
        assert k not in out.out + out.err
        assert not [f for f in tmp_path.rglob("*") if f.is_file() and k.encode() in f.read_bytes()]


# ---- 数据 ----
def test_import_preview_export_delete(start, packs, tmp_path):
    c = start()
    assert c.ok("GET", "/api/state")["tables"] == []
    rep = c.load(packs[0])
    daily = next(t for t in rep["tables"] if t["table"] == "daily")
    assert daily["rows_added"] == daily["rows_total"] > 2000
    t = next(t for t in c.ok("GET", "/api/state")["tables"] if t["id"] == "daily")
    assert (t["rows"], t["codes"], t["sample"]) == (daily["rows_total"], 2, True)
    assert c.load(packs[0])["tables"] == []  # 再导一次，全都跳过
    assert len(c.ok("GET", "/api/table?table=daily")["bars"]) == 40
    assert c.ok("GET", "/api/table?table=trade_calendar")["rows"][-1] == ["2025-12-31"]
    for bad in ("_imports", 'daily"; DROP TABLE daily; --', ""):
        assert c.send("GET", f"/api/table?table={quote(bad)}")[0] == 404
        assert c.send("POST", "/api/table/delete", {"table": bad})[0] == 404
    for i in range(2):  # 不覆盖以前导出的
        job = c.wait(c.ok("POST", "/api/table/export", {"table": "daily"}))
        lines = (tmp_path / "downloads" / job["result"]["file"]).read_text(encoding="utf-8-sig").splitlines()
        assert len(lines) == t["rows"] + 1 and "_ver" not in lines[0]
    assert len(list((tmp_path / "downloads").iterdir())) == 2
    c.ok("POST", "/api/table/delete", {"table": "daily"})
    assert "daily" not in [t["id"] for t in c.ok("GET", "/api/state")["tables"]]
    assert c.load(packs[0])["tables"][0]["rows_added"] == t["rows"]  # 删了还能再导
    assert not list((tmp_path / "home" / "tmp").iterdir())  # 临时文件收拾干净


def test_minute_pack_asks_first(start, tmp_path):
    c = start()
    up = c.upload(sample.stock_minute_pack(tmp_path / "m"))
    assert up["minute"] and up["years"] == [2021, 2022] and up["codes"] == ["DEMOA", "DEMOB"]
    assert c.ok("GET", "/api/state")["tables"] == []  # 只是看了看，还没导
    pick = {"upload": up["upload"], "years": [2021], "codes": ["DEMOA"]}
    part = c.ok("POST", "/api/inspect", pick)
    assert 0 < part["bytes"] < up["bytes"] and part["free"] > 0
    assert c.send("POST", "/api/import", {**pick, "years": []})[0] == 400
    assert c.wait(c.ok("POST", "/api/import", pick))["result"]["partial"]
    t = next(t for t in c.ok("GET", "/api/state")["tables"] if t["id"] == "minute_1m")
    assert t["codes"] == 1 and t["last"].startswith("2021") and abs(t["rows"] / part["rows"] - 1) < 0.05
    up = c.upload(sample.stock_minute_pack(tmp_path / "m"))
    c.ok("POST", "/api/upload/cancel", {"upload": up["upload"]})
    assert c.send("POST", "/api/import", {"upload": up["upload"]})[0] == 404


def test_bad_files_get_plain_messages(start, tmp_path):
    import zipfile
    c = start()
    with zipfile.ZipFile(tmp_path / "x.zip", "w") as z:
        z.writestr("a.txt", "a")
    for name, body, word in (("a.csv", b"a,b", "还不支持"), ("a.zip", b"not zip", "没下载完"),
                             ("b.zip", (tmp_path / "x.zip").read_bytes(), "认不出这个包")):
        status, text = c.send("POST", f"/api/upload?name={name}", body)
        assert status in (400, 415) and word in json.loads(text)["error"]
    assert c.send("POST", "/api/import", {"upload": "../../x"})[0] == 404
    assert not list((tmp_path / "home" / "tmp").iterdir())


def test_busy_while_job_runs(start, packs):
    c = start()
    c.ok("GET", "/api/state")
    up = c.upload(packs[0])
    c.app.lock.acquire()  # 让导入停在等数据库这一步
    try:
        job = c.ok("POST", "/api/import", {"upload": up["upload"]})
        assert c.ok("GET", "/api/state")["job"]["id"] == job["id"]  # 状态随时能看
        for path, body in (("/api/backtest", RULE), ("/api/import", {"upload": up["upload"]})):
            status, text = c.send("POST", path, body)
            assert status == 409 and "正在导入" in json.loads(text)["error"]
    finally:
        c.app.lock.release()
    assert c.wait(job)["status"] == "done"


# ---- 回测 ----
@pytest.mark.parametrize("spec", [
    RULE,
    {"template": "grid", "code": "DEMOB", "params": {"step": 3, "units": 10}, "start": "2022-01-04", "end": "2024-12-31"},
    {"template": "ma_cross", "code": "DEMOF", "params": {"direction": "short", "max_days": 30}},
    {"template": "ma_cross", "code": "DEMOCB", "costs": {"commission_rate": 0.0002, "min_commission": 2, "slippage": 0.002}},
    {"template": "buy_hold", "code": "DEMOETF"}])
def test_numbers_match_engine_and_health(start, con, spec):
    c = start()
    out = c.ok("POST", "/api/backtest", {**spec, "sample": True})
    code = spec["code"]
    params = {**getattr(strategies.TEMPLATES[spec["template"]], "defaults", {}), **spec.get("params", {}), "code": code}
    m = market.load(con, code)
    m.names[code] = server.DEMO_NAMES[code]
    costs = spec.get("costs") and server.rules.Costs(**spec["costs"])
    kw = dict(cash=spec.get("cash"), costs=costs, start=spec.get("start") and date.fromisoformat(spec["start"]),
              end=spec.get("end") and date.fromisoformat(spec["end"]))
    res = Engine(m, strategies.make(spec["template"])(params), **kw).run()
    s, h = summarize(res, m), health.check(m, spec["template"], params, **kw)
    hold = Engine(m, strategies.make("buy_hold")({"code": code}), **kw).run()
    assert (out["dates"], out["equity"]) == ([str(t) for t, _ in res.equity], [v for _, v in res.equity])
    assert out["hold"]["equity"] == [v for _, v in hold.equity]
    assert out["hold"]["ret"] == summarize(hold, m).total_return
    got = out["sum"]
    assert (got["ret"], got["annual"], got["dd"], got["trades"], got["trips"], got["fees"], got["final"]) == \
        (s.total_return, s.annual_return, s.max_drawdown, s.trades, s.round_trips, s.fees, s.final)
    assert (out["dates"][got["dd_from"]], out["dates"][got["dd_to"]]) == (str(s.dd_peak), str(s.dd_trough))
    assert out["health"] == json.loads(json.dumps({"n": h.checked, "passed": h.passed, "made": h.profitable,
                                                   "items": [asdict(i) for i in h.items]}))
    assert out["notes"] == notes.notes(res, m)
    assert [(out["dates"][t["i"]], t["side"], t["status"], t["price"], t["qty"], t["reason"], t["note"]) for t in out["trades"]] == \
        [(str(t.t), t.side, t.status, t.price, t.qty, t.reason, t.note) for t in res.trades]
    if spec is RULE:  # 每次都全部卖出的规则：单笔盈亏加上还拿着的，等于总盈亏
        held = sum(r.pnl for r in round_trips(res, m) if r.closed is None)
        assert sum(t["pnl"] or 0 for t in out["trades"]) + held == pytest.approx(s.final - 10_000)


def test_ma_lines_follow_price_through_ex_dividend(start, con):
    """均线换回当天价格：除权那天和价格一起跳，画在 K 线上不会错位。"""
    out = start().ok("POST", "/api/backtest", {**RULE, "sample": True})
    m = market.load(con, "DEMOA")
    line = out["lines"][0]["vals"]
    assert line[:4] == [None] * 4
    for i in (4, 199, 200, 202, 900):
        px = [m.bars["DEMOA"][t] for t in m.times[i - 4:i + 1]]
        assert line[i] == pytest.approx(sum(b.close * b.factor for b in px) / 5 / px[-1].factor)


@pytest.mark.parametrize("bad", [
    {"template": "nope"}, {"code": "没有"}, {"code": None}, {"params": {"short": 30}}, {"params": {"short": 0}}, {"params": {"short": 2.5}},
    {"params": {"short": True}}, {"params": {"oops": 1}}, {"params": {"direction": "short"}}, {"cash": -1}, {"cash": float("nan")},
    {"start": "2024-13-01"}, {"start": "2025-01-02", "end": "2024-01-02"}, {"start": "2030-01-01"}, {"lots": 0},
    {"costs": {"stamp": 0}}, {"costs": {"slippage": 1}}, {"period": "1m"}])
def test_bad_rule_is_refused(start, bad):
    status, text = start().send("POST", "/api/backtest", {**RULE, "sample": True, **bad})
    assert status == 400 and json.loads(text)["error"]


def test_own_data_and_sample_do_not_mix(start, packs):
    c = start()
    c.ok("POST", "/api/backtest", {**RULE, "sample": True})
    assert c.ok("GET", "/api/state")["tables"] == []
    assert c.send("POST", "/api/backtest", RULE)[0] == 400  # 自己的库里还没有
    c.load(packs[0])
    assert c.ok("POST", "/api/backtest", RULE)["rule"]["sample"] is False


# ---- 记录 ----
def test_records_survive_restart(start):
    c = start()
    a = c.ok("POST", "/api/backtest", {**RULE, "sample": True})
    b = c.ok("POST", "/api/backtest", {"template": "grid", "code": "DEMOA", "sample": True, "cash": 100_000})
    for x in (a, b):
        c.ok("POST", "/api/records/save", {"id": x["id"]})
    assert c.send("POST", "/api/records/save", {"id": "0" * 32})[0] == 404  # 不是这里跑出来的不能存

    c = start()
    assert {r["id"] for r in c.ok("GET", "/api/records")["records"]} == {a["id"], b["id"]}
    kept = c.ok("GET", f"/api/record?id={a['id']}")
    assert kept.pop("saved_at") and kept == a
    c.ok("POST", "/api/records/delete", {"id": a["id"]})
    assert [r["id"] for r in c.ok("GET", "/api/records")["records"]] == [b["id"]]
    c.ok("POST", "/api/records/restore", {"id": a["id"]})
    assert c.ok("GET", "/api/state")["records"] == 2
    c.ok("POST", "/api/records/delete", {"id": a["id"]})
    for bad in ("../data", "", "x" * 32, None, 3):
        assert c.send("POST", "/api/records/delete", {"id": bad})[0] == 404

    c = start()
    assert [r["id"] for r in c.ok("GET", "/api/records")["records"]] == [b["id"]]
    assert c.send("POST", "/api/records/restore", {"id": a["id"]})[0] == 404  # 重启后就真的删掉了


def test_broken_record_does_not_hide_others(start):
    c = start()
    x = c.ok("POST", "/api/backtest", {**RULE, "sample": True})
    c.ok("POST", "/api/records/save", {"id": x["id"]})
    (c.app.records_dir / f"{'a' * 32}.json").write_text("{坏了", encoding="utf-8")
    got = c.ok("GET", "/api/records")
    assert len(got["records"]) == 1 and got["bad"] == 1


# ---- 写 Python ----
def finish(c, rid, upto="health"):
    """一直问到跑完（upto='result' 时出结果就停），返回最后一次的回答和全部日志。"""
    logs, end = [], time.time() + 60
    while time.time() < end:
        j = c.ok("GET", f"/api/py/job?id={rid}&after={len(logs)}")
        logs += j["logs"]
        if j["status"] in ("error", "stopped") or (j["status"] == "done" and (upto == "result" or j["health"] != "running")):
            return j, logs
        time.sleep(0.05)
    raise AssertionError("没跑完")


def py(c, src, **kw):
    return c.ok("POST", "/api/py/run", {"src": src, "title": "试试", "start": "2021-01-04", "end": "2025-12-31", "cash": 200_000, "sample": True, **kw})["id"]


LOOP = "def initialize(context):\n    run_daily(f)\n\ndef f(context):\n    log.info('go')\n    while True:\n        pass\n"


def test_python_run_result_health_bars_and_record(start):
    c = start()
    ex = {e["id"]: e for e in c.ok("GET", "/api/examples")["examples"]}
    assert set(ex) == {"ma", "equal", "rise", "fall"} and all("不是推荐" in ex[k]["src"] for k in ("rise", "fall"))
    j, logs = finish(c, py(c, ex["equal"]["src"]))
    assert (j["status"], j["health"], j["health_done"]) == ("done", "done", j["health_total"]) and logs
    r = c.ok("GET", f"/api/py/result?id={j['result']}")
    assert r["bench"]["name"] == "示例指数" and len(r["bench"]["vals"]) == len(r["dates"]) == len(r["equity"])
    assert [i["key"] for i in r["health"]["items"]] == ["hold", "top3", "params", "split", "costs", "delist"]
    assert "示例指数涨跌" in r["health"]["items"][0]["text"]
    assert r["sum"]["zero"] is None and r["names"]["DEMOA"] == "示例股票 A" and all(t["line"] for t in r["trades"] if t["status"] == "filled")
    # 最后一天：持仓乘收盘价加现金，等于总资金
    total = r["pos"][-1][2] + sum(q * c.ok("GET", f"/api/py/bars?id={r['id']}&code={k}")["bars"][-1][3] for k, q, *_ in r["pos"][-1][1])
    assert abs(total - r["equity"][-1]) < 0.01
    saved = c.ok("POST", "/api/records/save", {"id": r["id"]})
    assert saved["rule"]["name"] == "试试"
    again = start()
    assert again.ok("GET", "/api/records")["records"] == [saved]
    assert again.ok("GET", f"/api/record?id={r['id']}")["trades"] == r["trades"]
    assert len(again.ok("GET", f"/api/py/bars?id={r['id']}&code=DEMOB")["bars"]) == len(r["dates"])


def test_python_errors_stop_and_one_at_a_time(start):
    c = start()
    status, text = c.send("POST", "/api/py/run", {"src": LOOP.replace("pass", "xyz"), "start": "2021-01-04", "end": "2021-02-01", "cash": 1, "sample": True})
    assert status == 400 and json.loads(text)["issues"][0]["line"] == 7
    j, _ = finish(c, py(c, LOOP.replace("while True:\n        pass", "1 / len([])")))
    assert (j["status"], j["error"]) == ("error", {"line": 6, "text": "除数是 0"})
    rid = py(c, LOOP)
    assert c.send("POST", "/api/py/run", {"src": LOOP, "start": "2021-01-04", "end": "2021-02-01", "cash": 1, "sample": True})[0] == 409
    assert c.ok("POST", "/api/backtest", {**RULE, "sample": True})["sum"]["trades"] > 0  # 跑着的时候别的照样能用
    proc = c.app.py["proc"]
    c.ok("POST", "/api/py/stop", {"id": rid})
    assert finish(c, rid)[0]["status"] == "stopped" and proc.poll() is not None
    assert c.ok("POST", "/api/py/check", {"src": LOOP.replace("run_daily(f)", "run_daily(f, '14:50')")})["issues"][0]["time"] == "14:50"


def test_own_data_is_kept_still_while_script_runs(start, packs):
    c = start()
    assert c.send("GET", "/api/py/range")[0] == 400  # 还没有数据
    for p in packs:
        c.load(p)
    span = c.ok("GET", "/api/py/range?whole=1")
    assert span["first"] == "2021-01-04" and span["last"] == "2025-12-31" and span["last_seconds"] is None
    rid = py(c, LOOP, sample=False)
    assert c.send("POST", "/api/table/delete", {"table": "daily"})[0] == 409
    assert c.ok("GET", "/api/table?table=daily")["bars"] and c.ok("POST", "/api/backtest", RULE)["sum"]["trades"] > 0
    assert c.ok("GET", "/api/codes?q=demoa")["codes"][0]["name"] == "示例股票 A"
    c.ok("POST", "/api/py/stop", {"id": rid})
    c.ok("POST", "/api/table/delete", {"table": "daily"})


def test_blanks_to_code(start):
    c = start()
    src = c.ok("POST", "/api/to-code", {k: RULE[k] for k in ("template", "params", "code")})["src"]
    assert "FAST = 5" in src and c.ok("POST", "/api/py/check", {"src": src}) == {"issues": [], "whole_market": False}
    assert c.send("POST", "/api/to-code", {"template": "ma_cross", "code": "X", "params": {"direction": "short"}})[0] == 400


def test_old_code_is_swapped_and_told(start, monkeypatch):
    from zsbt import rules
    monkeypatch.setitem(rules.RENAMED, "OLD", "DEMOA")
    c = start()
    assert [(x["code"], x["name"]) for x in c.ok("GET", "/api/codes?sample=1&q=old")["codes"]] == [("OLD", "示例股票 A（已换成 DEMOA）")]
    a, b = (c.ok("POST", "/api/backtest", {**RULE, "sample": True, "code": k}) for k in ("OLD", "DEMOA"))
    assert a["notes"][0].startswith("OLD 已换成 DEMOA") and a["notes"][1:] == b["notes"]
    assert (a["rule"], a["sum"], a["health"]) == (b["rule"], b["sum"], b["health"])


def test_examples_say_what_to_compare_with(start):
    """三个多只的例子都写了和谁比：示例数据用示例指数，全市场的用沪深 300；没有这份数据就提示，不出错。"""
    c = start()
    ex = {e["id"]: e["src"] for e in c.ok("GET", "/api/examples")["examples"]}
    assert "'DEMOIDX'" in ex["equal"] and all("set_benchmark('000300.SH')" in ex[k] for k in ("rise", "fall"))
    j, _ = finish(c, py(c, ex["equal"]))
    assert c.ok("GET", f"/api/py/result?id={j['result']}")["bench"]["name"] == "示例指数"
    assert c.ok("GET", "/api/py/range?sample=1&whole=0")["last_health"] is not None
    j, logs = finish(c, py(c, ex["rise"]))
    assert j["status"] == "done" and any("000300.SH" in x["text"] for x in logs)


def test_import_standard_parquet_and_csv(start, tmp_path):
    """支持直接导入标准 OHLCV Parquet 与 CSV（含 D1/D3/D4 标准表结构），并可直接回测。"""
    import duckdb
    c = start()
    # 1. 标准 Parquet（D1/D3/D4 同构）
    pq = tmp_path / "daily_2025.parquet"
    con = duckdb.connect()
    con.execute(f"""COPY (
        SELECT '600519.SH' AS ts_code,
               DATE '2025-01-02' + INTERVAL (i) DAY AS trade_date,
               100.0 + i * 0.5 AS open,
               101.0 + i * 0.5 AS high,
               99.5 + i * 0.5 AS low,
               100.5 + i * 0.5 AS close,
               10000.0 AS vol
        FROM range(60) t(i)
    ) TO '{pq}' (FORMAT PARQUET)""")
    con.close()
    rep_pq = c.load(pq)
    assert any(t["table"] == "daily" and t["rows_added"] == 60 for t in rep_pq["tables"])
    bt = c.ok("POST", "/api/backtest", {"template": "buy_hold", "code": "600519.SH", "sample": False, "cash": 100_000})
    assert bt["sum"]["final"] > 100_000

    # 2. 标准通用 OHLCV CSV（别名列名 date / symbol / volume）
    csv_file = tmp_path / "etf_510300.csv"
    lines = ["date,symbol,open,high,low,close,volume"]
    for i in range(40):
        d = date.fromordinal(date(2025, 1, 2).toordinal() + i)
        if d.weekday() < 5:
            lines.append(f"{d.isoformat()},510300.SH,{4.0+i*0.01:.3f},{4.05+i*0.01:.3f},{3.98+i*0.01:.3f},{4.02+i*0.01:.3f},50000")
    csv_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    rep_csv = c.load(csv_file)
    assert any(t["table"] in ("daily", "fund_daily") and t["rows_added"] > 20 for t in rep_csv["tables"])
    bt2 = c.ok("POST", "/api/backtest", {"template": "buy_hold", "code": "510300.SH", "sample": False, "cash": 100_000})
    assert bt2["sum"]["trades"] >= 1

