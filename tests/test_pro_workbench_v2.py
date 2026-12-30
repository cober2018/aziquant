"""TDD tests for AZIQUANT-PRO-WORKBENCH-V2-1230:
1. Local ODS Parquet -> DuckDB HFQ pipeline, schema mapping & data quality continuity validation;
2. Custom Python strategy contract validation (required hooks, signatures, order tag/reason attribution) & script workspace CRUD;
3. Explicit friction/execution controls, K-line B/S coordinates (Raw + HFQ), buy/sell reason attribution accounting identity, and 14-metric quant matrix;
4. Pro terminal UI contract (default dark theme, zero colloquial filler, zero hidden friction <details>, 100% offline).
"""
from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import duckdb
import pytest

from zsbt import server


def _make_ods_parquet_dir(root: Path) -> Path:
    """Create a realistic local ODS Parquet directory with custom column aliases, ex-dividend jump, and separate adj_factor."""
    ods_dir = root / "ods_daily_bundle"
    ods_dir.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect()
    try:
        rows = []
        adj_rows = []
        d = date(2024, 1, 2)
        factor = 1.0
        px_close = 20.0
        idx = 0
        while idx < 80:
            if d.weekday() < 5:
                # Simulate ex-dividend event at bar 30: raw price halves, adj_factor doubles -> HFQ price stays smooth!
                if idx == 30:
                    factor = 2.0
                    px_close = px_close / 2.0
                drift = 0.015 if (idx // 10) % 2 == 0 else -0.010
                c = round(px_close * (1.0 + drift), 2)
                o = round(px_close * (1.0 + (0.002 if idx % 3 == 0 else -0.002)), 2)
                h = round(max(o, c) * 1.012, 2)
                l = round(min(o, c) * 0.988, 2)
                vol = float(15000 + (idx % 7) * 1200)
                amt = round(vol * c * 100.0, 2)
                rows.append(("688088.SH", d.isoformat(), o, h, l, c, vol, amt))
                adj_rows.append(("688088.SH", d.isoformat(), factor))
                px_close = c
                idx += 1
            d += timedelta(days=1)

        con.execute("CREATE TABLE raw_ods (symbol VARCHAR, dt DATE, px_open DOUBLE, px_high DOUBLE, px_low DOUBLE, px_close DOUBLE, volume DOUBLE, turnover DOUBLE)")
        con.executemany("INSERT INTO raw_ods VALUES (?, ?, ?, ?, ?, ?, ?, ?)", rows)
        con.execute(f"COPY raw_ods TO '{ods_dir / 'ods_quotes_2024.parquet'}' (FORMAT PARQUET)")

        con.execute("CREATE TABLE raw_adj (ts_code VARCHAR, trade_date DATE, adj_factor DOUBLE)")
        con.executemany("INSERT INTO raw_adj VALUES (?, ?, ?)", adj_rows)
        con.execute(f"COPY raw_adj TO '{ods_dir / 'adj_factor_2024.parquet'}' (FORMAT PARQUET)")
    finally:
        con.close()
    return ods_dir


# ---- 1. ODS Parquet -> DuckDB HFQ Pipeline & Schema Mapping ----
def test_ods_parquet_pipeline_inspect_map_validate_and_hfq_materialize(tmp_path):
    from tests.test_server import Client

    ods_dir = _make_ods_parquet_dir(tmp_path)
    c = Client(tmp_path)
    try:
        # Step 1: Inspect local ODS Parquet directory
        insp = c.ok("POST", "/api/pipeline/inspect", {"path": str(ods_dir)})
        assert insp["files_count"] >= 2
        assert "symbol" in insp["columns"]
        assert insp["has_adj_table"] is True
        # Auto-detected mapping picks symbol -> ts_code, dt -> trade_date, volume -> vol, turnover -> amount
        mp = insp["mapping"]
        assert mp["ts_code"] == "symbol"
        assert mp["trade_date"] == "dt"
        assert mp["vol"] == "volume"
        assert mp["amount"] == "turnover"

        # Custom override for non-standard price column names px_open / px_high / px_low / px_close
        custom_map = {
            **mp,
            "open": "px_open",
            "high": "px_high",
            "low": "px_low",
            "close": "px_close",
        }

        # Step 2: Validate schema, missing values, continuity & adj_factor completeness
        val = c.ok("POST", "/api/pipeline/validate", {"path": str(ods_dir), "mapping": custom_map})
        assert val["passed"] is True
        assert val["rows_total"] == 80
        assert val["symbol_count"] == 1
        assert val["missing_ohlc"] == 0
        assert val["adj_factor_coverage"] == pytest.approx(1.0)
        assert val["ex_rights_events"] == 1
        check_map = {item["key"]: item["status"] for item in val["checks"]}
        assert check_map["schema"] == "pass"
        assert check_map["missing"] == "pass"
        assert check_map["adj_factor"] == "pass"

        # Missing/broken column mapping must fail cleanly with 400 or passed=False
        bad_val = c.ok("POST", "/api/pipeline/validate", {"path": str(ods_dir), "mapping": {**custom_map, "close": "non_existent_col"}})
        assert bad_val["passed"] is False

        # Step 3: Materialize ODS -> HFQ into local DuckDB and verify HFQ prices & seamless backtest
        mat = c.ok("POST", "/api/pipeline/materialize", {"path": str(ods_dir), "mapping": custom_map})
        assert mat["rows_materialized"] == 80
        assert "daily_hfq" in mat["tables"]

        # Verify DuckDB materialized daily_hfq continuity across ex-dividend jump at bar 30
        with duckdb.connect(str(c.app.db_path), read_only=True) as con:
            hfq_rows = con.execute(
                "SELECT trade_date, open, close, adj_factor, hfq_open, hfq_close, up_limit, down_limit "
                "FROM daily_hfq WHERE ts_code = '688088.SH' ORDER BY trade_date"
            ).fetchall()
            assert len(hfq_rows) == 80
            # At index 30, factor jumped to 2.0, hfq_close == close * 2.0, and STAR Market 688 limit is ±20%
            r29, r30 = hfq_rows[29], hfq_rows[30]
            assert r29[3] == pytest.approx(1.0) and r30[3] == pytest.approx(2.0)
            assert r30[5] == pytest.approx(r30[2] * 2.0)
            # Continuity: HFQ close change across ex-dividend day is just the 1.5% drift, NOT a -50% crash!
            assert abs(r30[5] / r29[5] - 1.0) < 0.05
            # STAR board 20% price limits derived automatically
            assert r30[6] > r30[2] and r30[7] < r30[2]

        # Immediately run both template backtest AND custom Python strategy on materialized ODS data!
        bt = c.ok("POST", "/api/backtest", {
            "template": "ma_cross",
            "code": "688088.SH",
            "params": {"short": 5, "long": 15, "max_days": 0},
            "sample": False,
            "cash": 200_000,
            "adj_mode": "hfq",
        })
        assert len(bt["bars"]) == 80
        # HFQ candlestick bar at index 30 reflects HFQ close (around ~20+), not halved raw ~10
        assert bt["bars"][30][3] == pytest.approx(r30[5])
        assert bt["raw_bars"][30][3] == pytest.approx(r30[2])
    finally:
        c.srv.shutdown()
        c.srv.server_close()


# ---- 2. Custom Strategy Script Contract Validation & Workspace CRUD ----
def test_custom_strategy_contract_validation_and_workspace_crud(tmp_path):
    from tests.test_server import Client
    from zsbt import lint

    # Missing initialize(context)
    r1 = lint.validate_contract("def on_bar(context, data):\n    pass\n")
    assert r1["ok"] is False
    assert any("initialize" in x["text"] for x in r1["issues"])

    # initialize(context) exists, but no on_bar / handle_data / run_daily execution hook
    r2 = lint.validate_contract("def initialize(context):\n    g.x = 1\n")
    assert r2["ok"] is False
    assert any("on_bar" in x["text"] or "执行" in x["text"] for x in r2["issues"])

    # Wrong signature on on_bar (only 1 arg instead of (context, data))
    r3 = lint.validate_contract("def initialize(context):\n    pass\n\ndef on_bar(context):\n    pass\n")
    assert r3["ok"] is False
    assert any(x["line"] == 4 for x in r3["issues"])

    # Valid contract with on_bar(context, data) and tagged orders
    good_src = """SYMBOL = 'DEMOA'

def initialize(context):
    set_benchmark('DEMOIDX')
    g.symbol = SYMBOL

def on_bar(context, data):
    closes = attribute_history(g.symbol, 10, '1d', ['close'], fq='post')['close']
    if len(closes) < 10:
        return
    if g.symbol not in context.portfolio.positions and closes.iloc[-1] > closes.mean():
        order_target_value(g.symbol, context.portfolio.available_cash * 0.95, tag='均线突破买入', reason='收盘站上10日均线')
    elif g.symbol in context.portfolio.positions and closes.iloc[-1] < closes.mean():
        order_target(g.symbol, 0, tag='跌破均线止损', reason='收盘跌破10日均线离场')
"""
    r4 = lint.validate_contract(good_src)
    assert r4["ok"] is True
    assert r4["tagged_orders"] == 2 and r4["untagged_orders"] == 0

    c = Client(tmp_path)
    try:
        # Built-in standard architecture demo scripts pass strict contract validation
        listing = c.ok("GET", "/api/scripts")
        assert len(listing["presets"]) >= 3
        for preset in listing["presets"]:
            chk = c.ok("POST", "/api/py/contract", {"src": preset["src"]})
            assert chk["ok"] is True, f"Preset {preset['id']} failed contract: {chk['issues']}"
            assert chk["tagged_orders"] >= 2 and chk["untagged_orders"] == 0

        # Save, list, update, and delete user custom script in workspace
        saved = c.ok("POST", "/api/scripts/save", {"name": "my_alpha_v1.py", "title": "自定义双因子突破", "src": good_src})
        assert saved["script"]["name"] == "my_alpha_v1.py"
        listing2 = c.ok("GET", "/api/scripts")
        assert any(s["name"] == "my_alpha_v1.py" for s in listing2["custom"])
        c.ok("POST", "/api/scripts/delete", {"name": "my_alpha_v1.py"})
        listing3 = c.ok("GET", "/api/scripts")
        assert not any(s["name"] == "my_alpha_v1.py" for s in listing3["custom"])
    finally:
        c.srv.shutdown()
        c.srv.server_close()


# ---- 3. Buy/Sell Coordinates, Attribution Accounting Identity & Explicit Friction Controls ----
def test_kline_markers_attribution_and_explicit_friction_controls(tmp_path):
    from tests.test_server import Client, finish

    src = """SYMBOL = 'DEMOA'
FAST = 5
SLOW = 20

def initialize(context):
    set_benchmark('DEMOIDX')

def on_bar(context, data):
    df = attribute_history(SYMBOL, 25, '1d', ['high', 'low', 'close'], fq='post')
    if len(df) < 22:
        return
    c = df['close']
    ma_f = c.iloc[-FAST:].mean()
    ma_s = c.iloc[-SLOW:].mean()
    atr = (df['high'] - df['low']).iloc[-14:].mean()
    record(MA_FAST=ma_f, MA_SLOW=ma_s)

    has_pos = SYMBOL in context.portfolio.positions and context.portfolio.positions[SYMBOL].total_amount > 0
    if not has_pos:
        if ma_f > ma_s and c.iloc[-1] > c.iloc[-10:-1].max():
            g.entry_hfq = c.iloc[-1]
            g.bars = 0
            order_target_value(SYMBOL, context.portfolio.available_cash * 0.95, tag='趋势金叉突破', reason='MA5>MA20且突破近10日高点')
        elif c.iloc[-1] < ma_s * 0.93:
            g.entry_hfq = c.iloc[-1]
            g.bars = 0
            order_target_value(SYMBOL, context.portfolio.available_cash * 0.50, tag='超跌偏离反弹', reason='收盘低于MA20达7%触发均值回归')
    else:
        g.bars = getattr(g, 'bars', 0) + 1
        if c.iloc[-1] < getattr(g, 'entry_hfq', c.iloc[-1]) - 2.0 * atr:
            order_target(SYMBOL, 0, tag='ATR动态止损', reason='回撤超2.0倍ATR止损平仓')
        elif ma_f < ma_s:
            order_target(SYMBOL, 0, tag='均线死叉离场', reason='MA5下穿MA20趋势结束')
        elif g.bars >= 25:
            order_target(SYMBOL, 0, tag='最大持仓期满', reason='持仓满25个交易日时间退出')
"""
    c = Client(tmp_path)
    try:
        rid = c.ok("POST", "/api/py/run", {
            "src": src,
            "title": "归因核验策略",
            "start": "2021-01-04",
            "end": "2025-12-31",
            "cash": 500_000,
            "sample": True,
            "adj_mode": "hfq",
            "costs": {"commission_rate": 0.0003, "min_commission": 5.0, "slippage": 0.001},
            "stamp_rate": 0.0005,
            "t_plus": True,
            "limit_check": True,
        })["id"]
        job, _ = finish(c, rid, upto="result")
        assert job["status"] == "done"
        res = c.ok("GET", f"/api/py/result?id={job['result']}")

        # 1. K-line bars & B/S marker coordinates
        assert len(res["bars"]) == len(res["dates"])
        assert len(res["raw_bars"]) == len(res["dates"])
        filled = [t for t in res["trades"] if t["status"] == "filled"]
        assert len(filled) >= 6
        for t in filled:
            idx = t["i"]
            assert 0 <= idx < len(res["dates"])
            assert t["tag"] in ("趋势金叉突破", "超跌偏离反弹", "ATR动态止损", "均线死叉离场", "最大持仓期满")
            assert t["reason"] and len(t["reason"]) >= 4
            assert t["hfq_price"] == pytest.approx(t["price"] * res["factors"][idx], rel=1e-4)

        # 2. Round-trips & Buy/Sell Attribution exact accounting identity
        trips = res["round_trips"]
        assert len(trips) >= 3
        total_trip_pnl = sum(rt["net_pnl"] for rt in trips)
        assert total_trip_pnl == pytest.approx(res["sum"]["final"] - 500_000, abs=1.0)

        attr = res["attribution"]
        assert len(attr["buy"]) >= 1 and len(attr["sell"]) >= 1
        assert sum(b["count"] for b in attr["buy"]) == len(trips)
        assert sum(s["count"] for s in attr["sell"]) == len(trips)
        assert sum(b["net_pnl"] for b in attr["buy"]) == pytest.approx(total_trip_pnl, abs=1e-2)
        assert sum(s["net_pnl"] for s in attr["sell"]) == pytest.approx(total_trip_pnl, abs=1e-2)

        # 3. 14 Core Institutional Quantitative Metrics present and finite
        qm = res["quant_metrics"]
        required_metrics = {
            "net_return", "cagr", "alpha", "beta", "sharpe", "sortino", "calmar",
            "max_dd", "win_rate", "payoff_ratio", "profit_factor", "turnover",
            "exposure", "cash_ratio", "friction_drag", "friction_amount",
        }
        assert required_metrics <= set(qm.keys())
        assert 0.0 <= qm["win_rate"] <= 1.0
        assert qm["exposure"] + qm["cash_ratio"] == pytest.approx(1.0, abs=1e-4)

        # 4. Explicit friction / execution controls on /api/backtest (e.g., high stamp_rate vs zero stamp_rate, same_close vs next_open)
        bt_zero_cost = c.ok("POST", "/api/backtest", {
            "template": "ma_cross", "code": "DEMOA", "sample": True, "cash": 100_000,
            "costs": {"commission_rate": 0.0, "min_commission": 0.0, "slippage": 0.0},
            "stamp_rate": 0.0, "adj_mode": "hfq", "exec_mode": "next_open",
        })
        bt_heavy_cost = c.ok("POST", "/api/backtest", {
            "template": "ma_cross", "code": "DEMOA", "sample": True, "cash": 100_000,
            "costs": {"commission_rate": 0.001, "min_commission": 5.0, "slippage": 0.002},
            "stamp_rate": 0.002, "adj_mode": "hfq", "exec_mode": "next_open",
        })
        assert bt_zero_cost["sum"]["fees"] == 0.0 and bt_zero_cost["sum"]["slip"] == 0.0
        assert bt_heavy_cost["sum"]["fees"] > 500.0 and bt_heavy_cost["sum"]["final"] < bt_zero_cost["sum"]["final"]
        assert "quant_metrics" in bt_heavy_cost and "attribution" in bt_heavy_cost and "round_trips" in bt_heavy_cost
    finally:
        c.srv.shutdown()
        c.srv.server_close()


# ---- 4. Pro Quantitative Terminal UI Contract (No colloquial filler, no hidden friction details, dark default) ----
def test_pro_terminal_ui_static_contract():
    ui_dir = Path(server.__file__).parent / "ui"
    html = (ui_dir / "index.html").read_text(encoding="utf-8")
    js = (ui_dir / "app.js").read_text(encoding="utf-8")
    css = (ui_dir / "app.css").read_text(encoding="utf-8")
    theme_js = (ui_dir / "theme.js").read_text(encoding="utf-8")

    # Default theme must be Obsidian Slate Dark when localStorage has no override
    assert "'dark'" in theme_js or '"dark"' in theme_js

    # Strictly banned colloquial/patronizing phrases from V1
    banned_phrases = [
        "一直拿着不动",
        "去掉盈利最多的 3 笔",
        "去掉赚得最多的三笔",
        "这一页用的是示例数据",
        "高级设置：交易成本与滑点",
        "鼠标放到空格上，或者用 Tab 键移过去",
        "先说清楚股指期货的三件事",
        "用过去的数据，看一条规则当时如果照做会怎样",
    ]
    combined = html + "\n" + js
    for phrase in banned_phrases:
        assert phrase not in combined, f"Banned colloquial phrase still in UI: {phrase}"

    # Friction controls must NOT be wrapped inside <details class="adv-fees">
    assert "adv-fees" not in html and "adv-fees" not in js

    # Offline gate: zero external https:// URLs in static UI assets
    for content in (html, js, css, theme_js):
        assert "https://" not in content
