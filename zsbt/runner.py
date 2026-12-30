"""把脚本放在单独的进程里跑：卡住、占满内存、想停下，都不影响界面。

命令行：python -m zsbt.runner 脚本.py --db 数据库 [--start 2017-01-03] [--end 2026-12-23] [--cash 1000000]
界面用 start()，一行一个 JSON 读进度、日志和结果；停止就是结束那个进程。
脚本能读写电脑上的文件，这里没有做隔离，所以界面要提醒用户先看懂代码再运行。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import threading
import time
import traceback
from dataclasses import asdict, replace
from datetime import date
from pathlib import Path

import duckdb

from . import check, health, importer, lint, notes, rules, script, win
from .engine import _derive_tag
from .market import CUT_OFF
from .metrics import compute_quant_metrics, detailed_round_trips, round_trips, summarize, summarize_attribution

LOW_MEMORY = 1.6e9  # 全市场 10 年实测要 1.8 GB 左右，可用的比这还少就先建议 3 年


def utf8() -> None:
    """Windows 的命令行默认不是 UTF-8，直接打印中文可能会报错。双击打开时没有命令行，sys.stdout 是 None。"""
    for f in (sys.stdout, sys.stderr):
        if f:
            f.reconfigure(encoding="utf-8", errors="replace")


def free_memory() -> int | None:
    """现在可用的内存（字节）。查不到返回 None。"""
    try:
        if sys.platform == "darwin":
            out = subprocess.run(["vm_stat"], capture_output=True, text=True, timeout=5).stdout
            page = int(re.search(r"page size of (\d+)", out)[1])
            n = {k: int(v) for k, v in re.findall(r"Pages (free|inactive|speculative|purgeable):\s+(\d+)", out)}
            return sum(n.values()) * page
        if sys.platform == "win32":
            import ctypes

            class Status(ctypes.Structure):
                _fields_ = [("size", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
                    (k, ctypes.c_ulonglong) for k in ("total", "free", "a", "b", "c", "d", "e")]
            st = Status(size=ctypes.sizeof(Status))
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st))
            return st.free or None
        return int(re.search(r"MemAvailable:\s+(\d+)", Path("/proc/meminfo").read_text())[1]) * 1024
    except (OSError, TypeError, ValueError, subprocess.SubprocessError):
        return None


def whole_market(src: str) -> bool:
    return bool(re.search(r"\b(get_all_securities|get_fundamentals)\b", src))


def years_back(last: date, years: int) -> date:
    return date(last.year - years, last.month, min(last.day, 28))


def suggest(first: date, last: date, whole: bool, free: int | None) -> tuple[date, str]:
    """默认从哪天开始，和为什么。"""
    if whole and free is not None and free < LOW_MEMORY:
        return max(first, years_back(last, 3)), f"现在可用内存只有 {free / 1e9:.1f} GB，先跑最近 3 年，免得电脑卡住"
    return max(first, years_back(last, 10)), ""


def data_range(con) -> tuple[date, date]:
    return con.execute("SELECT min(trade_date), max(trade_date) FROM daily").fetchone()


def _peak() -> int | None:
    if sys.platform == "win32":
        return win.peak_memory()
    import resource
    r = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return r if sys.platform == "darwin" else r * 1024


def row(t) -> tuple:
    return (t.t, t.code, t.side, t.status, t.qty, t.price, t.commission, t.stamp)


def work(spec: dict, send) -> None:
    """跑一次。send(类型, 内容)：step 进度 / log 日志 / done 结果 / hstep 体检进度 / health 体检 / error 出错。"""
    t0, last = time.time(), [0.0]

    def step(k, n, d):
        if time.time() - last[0] > 0.1 or k == n:
            last[0] = time.time()
            send("step", {"done": k, "total": n, "day": d})

    con = duckdb.connect(spec["db"], read_only=True)
    send("open", {})
    con.execute("SET memory_limit = '512MB'")
    src, start, end = spec["src"], date.fromisoformat(spec["start"]), date.fromisoformat(spec["end"])
    adj_mode = spec.get("adj_mode") or "hfq"
    limit_check = bool(spec.get("limit_check", True))
    t_plus_opt = spec.get("t_plus")
    bench_opt = spec.get("benchmark")
    costs_map = _build_script_costs(spec)
    pos: list = []
    active_days = [0]

    def watch(k, n, d):
        now = [[c, p.qty, p.avg, p.opened, int(cur[c].is_delisting)] for c, p in r.pos.items()]
        if any(abs(p.qty) > 1e-9 for p in r.pos.values()):
            active_days[0] += 1
        if not pos or pos[-1][1:] != [now, r.cash]:
            pos.append([d, now, r.cash])
        step(k, n, d)

    try:
        r = script.Runner(
            con, src, start, end, cash=spec["cash"], costs=costs_map,
            adj_mode=adj_mode, limit_check=limit_check, t_plus_override=t_plus_opt,
            default_benchmark=bench_opt, on_step=watch,
            on_log=lambda d, level, text: send("log", {"day": d, "level": level, "text": text}),
        )
        r.known = spec.get("names", {})
        cur = script._CurrentData(r)
        res = r.run()
        first = res, summarize(res, r.market), round_trips(res, r.market)
        bench = _bench(r)
        names_map = {c: r.name_of(c) for c in {t.code for t in res.trades}}
        opens = r.panel.m.get("open")  # 从头到尾没碰过一只股票时没有
        fac_mat = r.panel.m.get("factor")
        trades = []
        slip_total = 0.0
        for t in res.trades:
            di, cj = r.panel.day_ix[t.t], r.panel.ix[t.code]
            o = float(opens[di, cj]) if opens is not None else float("nan")
            fac = float(fac_mat[di, cj]) if fac_mat is not None else 1.0
            if fac != fac and fac_mat is not None:
                at_i = int(r.panel.at[di, cj])
                fac = float(fac_mat[at_i, cj]) if at_i >= 0 else 1.0
            if t.status == "filled" and o == o:
                slip_total += abs(t.price - o) * t.qty
            pnl = [x.pnl for x in first[2] if x.code == t.code and x.closed == t.t] if t.side == "sell" else []
            trades.append({
                **asdict(t),
                "tag": t.tag or _derive_tag(t.reason),
                "open": o if o == o else None,
                "hfq_price": round(t.price * fac, 6),
                "factor": round(fac, 6),
                "pnl": sum(pnl) if pnl else None,
            })
        detail_trips = detailed_round_trips(res, r.market, names=names_map)
        attribution = summarize_attribution(detail_trips, res.cash0)
        exp_ratio = active_days[0] / len(r.times) if r.times else 0.0
        quant_metrics = compute_quant_metrics(
            res, first[1], detail_trips,
            bench_equity=bench["vals"] if bench else None,
            slip_total=slip_total,
            exposure_ratio=exp_ratio,
        )
        dates_str = [str(t) for t, _ in res.equity]
        p_code, bars, raw_bars, factors, lines = _primary_series(con, r, res, dates_str, adj_mode)

        times = sum(t.status == "delisted" for t in res.trades)
        zero = None
        if times:
            z = script.Runner(con, src, start, end, cash=spec["cash"], costs=costs_map, panel=r.panel, delist_zero=True).run().equity[-1][1]
            zero = {"times": times, "final": z, "ret": z / res.cash0 - 1}
        send("done", {"cash": res.cash0, "equity": res.equity, "codes": len(r.panel.codes), "seconds": time.time() - t0,
                      "peak": _peak(), "bench": bench, "records": r.records, "pos": pos,
                      "adj_mode": adj_mode, "primary_code": p_code,
                      "bars": bars, "raw_bars": raw_bars, "factors": factors, "lines": lines,
                      "round_trips": detail_trips, "attribution": attribution, "quant_metrics": quant_metrics,
                      "sum": {**asdict(first[1]), "open_trips": sum(x.closed is None for x in first[2]),
                              "zero": zero},
                      "notes": notes.script_limits(res, r.panel) + notes.script_notes(res, r.unmarked_days()) + [notes.ORDER_SIZE] + [
                          CUT_OFF.format(a, b) for a, b in r.panel.cut_off.items() if r.panel.ix.keys() & {b}],
                      "names": names_map, "trades": trades})
        if spec.get("health"):
            _health(con, spec, r, first, bench, zero, send)
    except script.ScriptError as e:
        send("error", {"line": e.line, "text": e.text})
    except MemoryError:
        send("error", {"line": 0, "text": "内存不够了，请把时间缩短一些再跑"})
    except Exception as e:
        at = traceback.extract_tb(e.__traceback__)[-1]
        send("error", {"line": 0, "text": f"软件自己出错了，不是你的代码的问题（{type(e).__name__}，{Path(at.filename).name} 第 {at.lineno} 行）"})
    finally:
        con.close()


def _build_script_costs(spec: dict) -> dict[str, rules.Costs] | None:
    given = spec.get("costs")
    stamp_rate = spec.get("stamp_rate")
    slip_mode = spec.get("slip_mode", "pct")
    if not given and stamp_rate is None:
        return None
    out: dict[str, rules.Costs] = {}
    for kind, base in rules.DEFAULT_COSTS.items():
        c = base
        if isinstance(given, dict):
            cr = given.get("commission_rate", c.commission_rate)
            mc = given.get("min_commission", c.min_commission)
            sl = given.get("slippage", c.slippage)
            if slip_mode == "ticks" and kind != "future":
                spec_tick = {"stock": 0.01, "etf": 0.001, "cb": 0.001, "index": 0.01}.get(kind, 0.01)
                c = replace(c, commission_rate=float(cr), min_commission=float(mc), slippage=0.0, slip_abs=float(sl) * spec_tick)
            else:
                c = replace(c, commission_rate=float(cr), min_commission=float(mc), slippage=float(sl))
        if stamp_rate is not None:
            c = replace(c, stamp=float(stamp_rate))
        out[kind] = c
    return out


def _load_code_bars(con, code: str, dates: list[str], adj_mode: str) -> tuple[list, list, list[float]]:
    got: dict[str, tuple[float, float, float, float, float]] = {}
    for tbl in ("daily", "fund_daily", "cb_daily", "index_daily"):
        if not got and importer._exists(con, tbl):
            cols = {c for c, _ in importer._columns(con, tbl)}
            has_adj = "adj_factor" in cols
            vol_col = "coalesce(vol, 1)" if "vol" in cols else "1"
            if has_adj:
                q = f"SELECT trade_date, open, high, low, close, coalesce(adj_factor, 1.0) FROM {tbl} WHERE ts_code = ? AND trade_date <= ? AND {vol_col} > 0 ORDER BY 1"
                rows = con.execute(q, [code, dates[-1]]).fetchall()
            elif tbl == "fund_daily" and importer._exists(con, "adj_factor"):
                q = f"SELECT f.trade_date, f.open, f.high, f.low, f.close, coalesce(a.adj_factor, 1.0) FROM {tbl} f LEFT JOIN adj_factor a USING (ts_code, trade_date) WHERE f.ts_code = ? AND f.trade_date <= ? AND {vol_col} > 0 ORDER BY 1"
                rows = con.execute(q, [code, dates[-1]]).fetchall()
            else:
                q = f"SELECT trade_date, open, high, low, close, 1.0 FROM {tbl} WHERE ts_code = ? AND trade_date <= ? AND {vol_col} > 0 ORDER BY 1"
                rows = con.execute(q, [code, dates[-1]]).fetchall()
            got = {str(d): (float(o), float(h), float(l), float(c), float(f)) for d, o, h, l, c, f in rows}
    if not got:
        return [None] * len(dates), [None] * len(dates), [1.0] * len(dates)

    prev_raw = next((v[3] for d, v in reversed(got.items()) if d < dates[0]), None)
    prev_fac = next((v[4] for d, v in reversed(got.items()) if d < dates[0]), 1.0)
    bars, raw_bars, factors = [], [], []
    for d in dates:
        if d in got:
            o, h, l, c, f = got[d]
            eff_f = 1.0 if adj_mode == "raw" else f
            prev_raw, prev_fac = c, eff_f
            raw_bars.append([round(o, 4), round(h, 4), round(l, 4), round(c, 4), 0])
            bars.append([round(o * eff_f, 4), round(h * eff_f, 4), round(l * eff_f, 4), round(c * eff_f, 4), 0])
            factors.append(round(eff_f, 6))
        else:
            factors.append(round(prev_fac, 6))
            if prev_raw is None:
                raw_bars.append(None)
                bars.append(None)
            else:
                raw_bars.append([round(prev_raw, 4)] * 4 + [1])
                bars.append([round(prev_raw * prev_fac, 4)] * 4 + [1])
    return bars, raw_bars, factors


def _primary_series(con, r: script.Runner, res, dates: list[str], adj_mode: str) -> tuple[str | None, list, list, list[float], list[dict]]:
    from collections import Counter
    counts = Counter(t.code for t in res.trades if t.status == "filled")
    if not counts:
        counts = Counter(t.code for t in res.trades)
    if counts:
        p_code = counts.most_common(1)[0][0]
    else:
        cands = [c for c in r.panel.codes if c != r.benchmark and r.panel.home.get(c) != "index_daily"]
        p_code = cands[0] if cands else (r.panel.codes[0] if r.panel.codes else None)
    if not p_code:
        return None, [], [], [1.0] * len(dates), []

    bars, raw_bars, factors = _load_code_bars(con, p_code, dates, adj_mode)
    valid_closes = [b[3] for b in bars if b and not b[4]]
    lo_px = min(valid_closes) if valid_closes else 0.0
    hi_px = max(valid_closes) if valid_closes else 0.0

    date_ix = {d: i for i, d in enumerate(dates)}
    lines: list[dict] = []
    for key, pts in (r.records or {}).items():
        arr: list[float | None] = [None] * len(dates)
        for d, val in pts:
            idx = date_ix.get(str(d))
            if idx is not None and val == val:
                arr[idx] = round(float(val), 4)
        non_null = [v for v in arr if v is not None]
        # 若该 record 指标序列与当前主图后复权价格同量级，自动叠加到主图 K 线上
        if non_null and hi_px > 0 and min(non_null) >= lo_px * 0.25 and max(non_null) <= hi_px * 3.5:
            lines.append({"label": key, "vals": arr})
    return p_code, bars, raw_bars, factors, lines


def _bench(r: script.Runner) -> dict | None:
    """脚本里 set_benchmark 写的那个：从回测前一个交易日的收盘算起，折成和本金一样多的钱。"""
    if r.benchmark is None:
        return None
    r.need([r.benchmark])
    p, j = r.panel, r.panel.ix[r.benchmark]
    rows = [p.day_ix[t] for t in r.times]
    at = p.at[:, j]
    if at[rows[0]] < 0:
        return None
    before = at[rows[0] - 1] if rows[0] and at[rows[0] - 1] >= 0 else at[rows[0]]
    px = p.m["close"][:, j] * p.m["factor"][:, j]
    vals = [float(px[at[i]] / px[before]) for i in rows]
    top, dd = 1.0, 0.0
    for v in vals:
        top = max(top, v)
        dd = max(dd, 1 - v / top)
    return {"code": r.benchmark, "name": r.name_of(r.benchmark), "ret": vals[-1] - 1, "dd": dd, "vals": [v * r.cash0 for v in vals]}


def _health(con, spec: dict, r: script.Runner, first, bench: dict | None, zero: dict | None, send) -> None:
    numbers = lint.constants(spec["src"])
    days = [t for t, _ in first[0].equity]
    total = 1 + (2 if len(days) >= health.MIN_DAYS_SPLIT else 0) + 2 * sum(bool(v) for v in numbers.values())
    done = [0]
    send("hstep", {"done": 0, "total": total})

    def run(change=None, a=None, b=None, doubled=False):
        # 接着用已经读好的行情：它从回测开始前很久读起，参数加大 20% 也够用
        x = script.Runner(con, spec["src"], a or days[0], b or days[-1], cash=spec["cash"], params=change,
                          scale=2.0 if doubled else 1.0, panel=r.panel)
        res = x.run()
        out = res, summarize(res, x.market), round_trips(res, x.market)
        done[0] += 1
        send("hstep", {"done": min(done[0], total), "total": total})
        return out

    h = health.check_script(run, first, numbers, (bench["name"], bench["ret"], bench["dd"]) if bench else None,
                            (zero["times"], zero["final"]) if zero else None, r.asked)
    send("health", {"n": h.checked, "passed": h.passed, "made": h.profitable, "items": [asdict(i) for i in h.items]})


def start(spec: dict) -> subprocess.Popen:
    """开一个新进程跑。从 stdout 一行一行读；停止用 .kill()。"""
    if not getattr(sys, "frozen", False):
        cmd = [sys.executable, "-m", "zsbt.runner", "--child"]
    elif sys.platform == "win32":  # 带窗口的程序收不到管道里的内容，所以另有一个不带窗口的
        cmd = [str(Path(sys.executable).with_name("zhishu-runner.exe")), "--child"]
    else:
        cmd = [sys.executable, "--child"]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8",
                         cwd=Path(__file__).parent.parent, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))  # 不闪黑窗口
    p.stdin.write(json.dumps(spec) + "\n")
    p.stdin.flush()  # 不关：这根管子断了，那边就知道软件已经退出
    return p


def _leave_with(pipe: int) -> None:
    """软件退出或者崩了，管子会断，这边跟着结束，不留在后台占处理器。"""
    while os.read(pipe, 1024):
        pass
    os._exit(1)


def child() -> None:
    pipe, none = os.dup(0), os.open(os.devnull, os.O_RDONLY)
    os.dup2(none, 0)  # 脚本里写了 input() 的话马上报错，不会一直等
    got = b""
    while not got.endswith(b"\n"):
        part = os.read(pipe, 1 << 16)
        if not part:
            return
        got += part
    threading.Thread(target=_leave_with, args=(pipe,), daemon=True).start()
    out = os.fdopen(os.dup(1), "w", encoding="utf-8")
    os.dup2(2, 1)  # 脚本或别的库直接往屏幕写的东西，不混进结果里
    work(json.loads(got), lambda kind, body: print(json.dumps({"type": kind, **body}, ensure_ascii=False, default=str), file=out, flush=True))


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m zsbt.runner", description="运行一个 Python 脚本，并核对账本")
    p.add_argument("script")
    p.add_argument("--db", required=True)
    p.add_argument("--start")
    p.add_argument("--end")
    p.add_argument("--cash", type=float, default=1_000_000)
    utf8()
    a = p.parse_args(argv)
    src = Path(a.script).read_text(encoding="utf-8")
    stop = False
    for x in lint.check(src):
        stop = stop or not x.warn
        print(f"{'提醒' if x.warn else '不能运行'}：第 {x.line} 行，{x.text}")
    if stop:
        return 1
    with duckdb.connect(a.db, read_only=True) as con:
        first, last = data_range(con)
    begin, why = suggest(first, last, whole_market(src), free_memory())
    if a.start is None and why:
        print(why)
    out: dict = {}
    logs = []
    work({"db": a.db, "src": src, "start": a.start or str(begin), "end": a.end or str(last), "cash": a.cash},
         lambda kind, body: logs.append(body) if kind == "log" else out.update({kind: body}))
    for x in logs[-10:]:
        print(f"  {x['day']} {x['text']}")
    if "error" in out:
        print(f"出错：第 {out['error']['line']} 行，{out['error']['text']}")
        return 1
    d = out["done"]
    n = {s: sum(t["status"] == s for t in d["trades"]) for s in ("filled", "rejected")}
    print(f"{d['equity'][0][0]} 到 {d['equity'][-1][0]}，读了 {d['codes']} 只，{d['seconds']:.1f} 秒，内存最多 {(d['peak'] or 0) / 1e9:.2f} GB\n"
          f"本金 {d['cash']:,.0f}，期末 {d['equity'][-1][1]:,.0f}；成交 {n['filled']} 笔，没成交 {n['rejected']} 笔")
    keys = ("t", "code", "side", "status", "qty", "price", "commission", "stamp")
    if re.search(r"\bset_(order_cost|slippage)\b", src):
        print("脚本自己设了成本，命令行里不做账本核对")
        return 0
    with duckdb.connect(a.db, read_only=True) as con:
        con.execute("SET memory_limit = '1GB'")
        unsure: list[str] = []
        bad = check.check_ledger(con, [tuple(t[k] for k in keys) for t in d["trades"]], d["equity"], d["cash"], unsure=unsure)
    print((f"账本核对：{len(bad)} 处不一致，例如 {bad[0]}" if bad else "账本核对：没有发现不一致" if unsure else "账本核对：全部一致")
          + (f"；另有 {len(unsure)} 笔没有涨跌停价，核不了" if unsure else ""))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(child() if sys.argv[1:] == ["--child"] else main())
