"""TDD verification for AZIQUANT-OPENSOURCE-PACK-READY-1230:
1. Cleanroom security & Apache-2.0 license compliance (LICENSE + NOTICE, 0 leaks, .gitignore isolation);
2. Built-in <2 MB mini demo ODS Parquet + standalone adj_factor.parquet + 2 Contract v2.0 strategies;
3. 1-command out-of-the-box bootstrap (6/6 ODS->HFQ checks green + HFQ K-line B/S + attribution + FIFO ledger);
4. Bilingual showcase README.md & README_EN.md with 5 2x Retina screenshots and data ecosystem entry.
"""
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

import pytest

from test_server import Client
from zsbt import lint, pipeline

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_cleanroom_license_and_zero_leak_gate():
    lic = REPO_ROOT / "LICENSE"
    notice = REPO_ROOT / "NOTICE"
    gitignore = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8")

    assert lic.exists() and "Apache License" in lic.read_text(encoding="utf-8")
    assert notice.exists(), "Apache-2.0 NOTICE file must exist at repository root"
    notice_txt = notice.read_text(encoding="utf-8")
    assert "Apache License, Version 2.0" in notice_txt or "Apache-2.0" in notice_txt
    assert "DuckDB" in notice_txt and "MIT" in notice_txt

    assert ".agents/" in gitignore
    assert "HANDOFF*.md" in gitignore

    leak_patterns = [
        re.compile(r"/Users/mshengran", re.I),
        re.compile(r"\b100\.119\.\d{1,3}\.\d{1,3}\b"),
        re.compile(r"(gh[pousr]_[A-Za-z0-9_]{16,}|sk-[A-Za-z0-9_-]{20,}|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY-----)"),
    ]
    tracked = subprocess.check_output(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard"],
        cwd=REPO_ROOT,
        text=True,
    ).splitlines()
    for rel in tracked:
        if rel == "tests/test_opensource_pack_1230.py":
            continue
        p = REPO_ROOT / rel
        if not p.is_file() or p.suffix.lower() in (".png", ".icns", ".ico", ".parquet"):
            continue
        txt = p.read_text(encoding="utf-8", errors="ignore")
        for pat in leak_patterns:
            m = pat.search(txt)
            assert m is None, f"Cleanroom leak detected in {rel}: {m.group(0)!r}"


def test_builtin_demo_ods_parquet_and_contract_v2_strategies():
    demo_ods = REPO_ROOT / "zsbt" / "demo" / "ods_parquet"
    demo_strats = REPO_ROOT / "zsbt" / "demo" / "strategies"

    assert demo_ods.is_dir(), "Built-in zsbt/demo/ods_parquet directory must exist"
    assert (demo_ods / "ods_stock_daily.parquet").is_file()
    assert (demo_ods / "adj_factor.parquet").is_file(), "Standalone adj_factor.parquet sample must exist"

    total_bytes = sum(f.stat().st_size for f in demo_ods.rglob("*") if f.is_file())
    assert 10_000 < total_bytes < 2 * 1024 * 1024, f"Demo ODS bundle must be < 2 MB, got {total_bytes} bytes"

    val = pipeline.validate_source(demo_ods)
    assert val["passed"] is True
    assert val["adj_factor_coverage"] >= 0.999
    assert val["ex_rights_events"] >= 1
    assert len(val["checks"]) == 6
    for ck in val["checks"]:
        assert ck["status"] == "pass", f"ODS->HFQ check {ck['key']} not green: {ck}"

    assert demo_strats.is_dir(), "Built-in zsbt/demo/strategies directory must exist"
    py_files = sorted(demo_strats.glob("*.py"))
    assert len(py_files) >= 2
    for pf in py_files:
        src = pf.read_text(encoding="utf-8")
        res = lint.validate_contract(src)
        assert res["ok"] is True, f"Demo strategy {pf.name} failed Contract v2.0: {res['issues']}"
        assert res["tagged_orders"] >= 4 and res["untagged_orders"] == 0


def test_one_command_demo_bootstrap_full_experience(tmp_path):
    pyproject = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert "[project.scripts]" in pyproject and "aziquant" in pyproject
    assert (REPO_ROOT / "zsbt" / "__main__.py").is_file()
    qs = REPO_ROOT / "quickstart.sh"
    assert qs.is_file() and os.access(qs, os.X_OK)

    c = Client(tmp_path)
    try:
        boot = c.ok("POST", "/api/demo/bootstrap", {})
        assert boot["validation"]["passed"] is True
        assert all(ck["status"] == "pass" for ck in boot["validation"]["checks"])
        assert "daily_hfq" in boot["materialized"]["tables"]
        assert boot["materialized"]["rows_materialized"] >= 1000

        res = boot["result"]
        assert res["rule"]["adj_mode"] == "hfq"
        assert len(res["bars"]) == len(res["dates"]) and len(res["bars"]) >= 500

        filled = [t for t in res["trades"] if t["status"] == "filled"]
        assert any(t["side"] == "buy" for t in filled) and any(t["side"] == "sell" for t in filled)
        for t in filled:
            assert t["tag"] and t["reason"]

        trips = res["round_trips"]
        assert len(trips) >= 10
        total_pnl = sum(rt["net_pnl"] for rt in trips)
        assert total_pnl == pytest.approx(res["sum"]["final"] - res["rule"]["cash"], abs=1.0)

        attr = res["attribution"]
        assert len(attr["buy"]) >= 1 and len(attr["sell"]) >= 1
        assert sum(b["net_pnl"] for b in attr["buy"]) == pytest.approx(total_pnl, abs=1e-2)
        assert sum(s["net_pnl"] for s in attr["sell"]) == pytest.approx(total_pnl, abs=1e-2)
        assert len(res["quant_metrics"]) >= 14

        scripts = c.ok("GET", "/api/scripts")
        assert len(scripts["custom"]) >= 2
    finally:
        c.srv.shutdown()
        c.srv.server_close()


def test_bilingual_readmes_and_retina_screenshots():
    expected_imgs = [
        "01_data_pipeline_ods_parquet.png",
        "02_strategy_editor_and_spec.png",
        "03_kline_buysell_markers_and_nav.png",
        "04_signal_attribution_breakdown.png",
        "05_trade_ledger_records.png",
    ]
    for name in expected_imgs:
        img = REPO_ROOT / "docs" / "images" / name
        assert img.is_file(), f"Missing Retina screenshot docs/images/{name}"
        raw = img.read_bytes()
        assert raw[:8] == b"\x89PNG\r\n\x1a\n" and len(raw) > 50_000

    readme_zh = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    readme_en = (REPO_ROOT / "README_EN.md").read_text(encoding="utf-8")

    for doc in (readme_zh, readme_en):
        for name in expected_imgs:
            assert f"docs/images/{name}" in doc, f"Screenshot {name} not embedded in README"
        assert "Apache-2.0" in doc
        assert "dk.dreamotech.cn" in doc
        assert "dreamotech.cn" in doc
    assert "README_EN.md" in readme_zh
    assert "README.md" in readme_en
