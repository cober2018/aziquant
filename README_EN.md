<div align="center">

# AziQuant Pro V2 (知数回测)

**An Institutional-Grade, 100% Offline Quantitative Data Pipeline & Strategy Backtesting Workbench for China Equities, ETFs, Convertible Bonds, and Index Futures**

[![License: Apache-2.0](https://img.shields.io/badge/License-Apache_2.0-2563eb.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-0f172a.svg)](pyproject.toml)
[![Engine: DuckDB Local](https://img.shields.io/badge/Engine-DuckDB_100%25_Offline-059669.svg)](#4-100-offline-zero-cloud-upload-local-first--zero-telemetry)
[![Contract: v2.0 Attribution](https://img.shields.io/badge/Strategy_Contract-v2.0_FIFO_Verified-7c3aed.svg)](#3-enforced-tag--reason-contract-hfq-k-line-bs-markers--fifo-reconciled-attribution)

<p>
  <a href="README.md">简体中文</a> · <b>English</b>
</p>

</div>

**AziQuant Pro V2** is a **100% offline, 100% free and open-source (`Apache-2.0`)** local quantitative research workbench powered by embedded **DuckDB**. No database server setup, no hidden transaction-cost drawers, and zero cloud uploads of your proprietary alpha code. Bundled with a compliant `< 200 KB` synthetic ODS Parquet + standalone `adj_factor.parquet` dataset and two Contract v2.0 strategies, **a single command after `git clone` launches the workbench in 30 seconds with all 6 `ODS → HFQ` pipeline checks green, interactive HFQ candlestick `B/S` trade markers, signal attribution tables, and a 100% FIFO-reconciled trade ledger**.

![AziQuant Pro V2 — HFQ Candlestick B/S Trade Markers, 14 Institutional Quant Metrics, and Synchronized Equity/Drawdown Terminal](docs/images/03_kline_buysell_markers_and_nav.png)

---

## 30-Second Quickstart (1 Command)

Requires **Python `>= 3.10`** on macOS, Windows, or Linux.

```bash
git clone https://github.com/cober2018/aziquant.git
cd aziquant
./quickstart.sh          # On Windows: quickstart.bat
```

> If you already work inside an active Python virtual environment:
> ```bash
> pip install -e . && aziquant
> ```

**What you see immediately out of the box (zero manual setup):**
1. **Automated `ODS → HFQ` DuckDB Pipeline Materialization**: Scans [`zsbt/demo/ods_parquet/`](zsbt/demo/ods_parquet/) (`ods_stock_daily.parquet` + standalone `adj_factor.parquet`), passes **all 6 data-quality & adjustment checks (`ALL CHECKS GREEN`)**, and materializes the backward-adjusted `daily_hfq` table;
2. **2 Built-in Contract v2.0 Reference Strategies**: [`01_donchian_atr_breakout.py`](zsbt/demo/strategies/01_donchian_atr_breakout.py) (Donchian Breakout + Dynamic ATR Trailing Stop) and [`02_rsi_bollinger_reversion.py`](zsbt/demo/strategies/02_rsi_bollinger_reversion.py) (RSI + Bollinger Mean Reversion);
3. **Full Panoramic Backtest Terminal on First Paint**: **HFQ candlestick `B/S` execution markers + Why-Buy / Why-Sell attribution matrix + complete FIFO round-trip order ledger**!

---

## Four Core Differentiators

### 1. Local DuckDB `ODS Parquet → HFQ` Auto-Adjustment Pipeline

Stop writing brittle ad-hoc ETL scripts for ex-dividend splits. AziQuant Pro embeds a dedicated local DuckDB data pipeline ([`zsbt/pipeline.py`](zsbt/pipeline.py)) **natively compatible with cloud-drive distributed standardized ODS Parquet data warehouses, multi-shard directories, and CSV files**:

- **3-Step Deterministic Workflow**: Bind any local ODS folder → auto-detect and fine-tune column mappings (supports inline factors or automatic cross-table `JOIN` against standalone `adj_factor.parquet`) → run a **6-point continuity & adjustment factor completeness audit** and materialize `daily_hfq`.
- **China Exchange Microstructure Derivation**: Automatically computes backward-adjusted (`HFQ`) price series (`raw × adj_factor`), derives **board-specific daily price limits from ex-rights previous close (Main Board ±10% / STAR & ChiNext ±20% / BSE ±30%)**, and flags suspensions and `T+1` settlement rules directly inside DuckDB.

![Local DuckDB ODS Parquet -> HFQ Pipeline & 6-Check Green Audit](docs/images/01_data_pipeline_ods_parquet.png)

---

### 2. No-Nonsense Institutional Dark Workbench + 12 Explicit Friction Controls

Designed for serious quantitative researchers—high-density **Obsidian Slate dark theme** by default (with one-click light theme toggle and strict `tabular-nums` alignment across every financial column) and zero patronizing filler text:

- **All 12 Core Execution & Friction Controls Explicitly Surfaced on the Master Bar (Zero `<details>` Hidden Drawers)**:
  `Data Source (Local ODS→HFQ / Built-in Sample)` · `Symbol / Continuous Contract` · `Date Range (ALL/3Y/1Y)` · `Bar Frequency (1d/30m/15m/5m/1m)` · `Adjustment Mode (HFQ Default / Raw)` · `Initial Capital` · `Execution Benchmark (Next Open / Same Close)` · `Slippage (bps / Ticks)` · `Commission Rate` · `Minimum Commission (¥5)` · `Stamp Duty Rate` · `Benchmark & Exchange T+1 / Price-Limit Toggles`.
- **Contract v2.0 Python Strategy IDE + Live API Spec Panel + 10 Parametric Templates**: Write multi-asset cross-sectional strategies using `initialize(context)` + `on_bar(context, data)` backed by static AST contract linting ([`zsbt/lint.py`](zsbt/lint.py)) and isolated child-process execution, or convert any of the 10 parametric factor templates into clean Python code with one click.

![Strategy R&D Master Control Bar with 12 Explicit Friction Parameters & Contract v2.0 API Spec](docs/images/02_strategy_editor_and_spec.png)

---

### 3. Enforced `tag / reason` Contract: HFQ K-Line `B/S` Markers & FIFO-Reconciled Attribution

Go beyond aggregate equity curves to audit the exact alpha contribution of every entry signal and exit rule:

- **Interactive HFQ Candlestick `B/S` Anchors & Synchronized Tri-Chart**: Plots collision-safe **`B` (Buy) / `S` (Sell) / `×` (Limit-Up/Down or Suspension Rejection)** pins directly on backward-adjusted candlesticks alongside an Order Inspector HUD comparing **HFQ fill price, raw fill price, commission + stamp duty, slippage drag, and trigger reason**, synchronized with Portfolio NAV vs. Benchmark and Underwater Drawdown curves.
- **Dual-Column Entry & Exit Signal Attribution**: Aggregates every `tag` and `reason` attached to your orders into **Why-Buy (Entry Signal Attribution)** and **Why-Sell (Exit Reason Attribution)** tables—reporting round-trip count, win rate, payoff ratio, mean return, average holding bars, and net PnL contribution (`¥` & `%`), **100% reconciled to the penny with FIFO round-trip PnL and total account NAV delta**.
- **14 Institutional Quant Metrics + Independent Pure-SQL Double-Entry Verifier**: Computes `Net Return, CAGR, Alpha, Beta, Sharpe, Sortino, Calmar, MaxDD, Win Rate, Payoff Ratio, Profit Factor, Turnover, Exposure/Cash, Friction Drag` with 1-click `1200×780` 2× Retina PNG tearsheet export. Backed by an engine-independent pure-SQL double-entry verifier ([`zsbt/check.py`](zsbt/check.py)) and truncation lookahead probes.

![Signal & Exit Attribution Breakdown with 100% FIFO Net PnL Reconciliation](docs/images/04_signal_attribution_breakdown.png)

![Complete Round-Trip & Order Trade Ledger with One-Click K-Line Locator](docs/images/05_trade_ledger_records.png)

---

### 4. 100% Offline, Zero Cloud Upload (Local-First & Zero Telemetry)

- **Strict Loopback Isolation**: Binds exclusively to `127.0.0.1` with a per-session random HMAC token and strict `Host` / `Origin` / `X-Zsbt-Token` verification.
- **Air-Gapped Static Assets**: Zero external CDNs, fonts, or analytics scripts—enforced by `Content-Security-Policy: default-src 'none'` and automated test gates prohibiting any `https://` reference in static UI assets.
- **OS Keychain Credential Vault**: Runs completely air-gapped by default; optional incremental data API keys are stored solely in your OS native credential vault (macOS Keychain / Windows Credential Locker) via [`zsbt/secret.py`](zsbt/secret.py) and never touch DuckDB, logs, or exported files.

---

## Strategy Contract Snapshot (Contract v2.0)

Full working examples are bundled in [`zsbt/demo/strategies/`](zsbt/demo/strategies/):

```python
SYMBOL = '300750.SZ'

def initialize(context):
    set_benchmark('000300.SH')
    g.symbol = SYMBOL

def on_bar(context, data):
    df = attribute_history(g.symbol, 22, '1d', ['high', 'low', 'close'], fq='post')
    if len(df) < 22:
        return
    px = float(df['close'].iloc[-1])
    upper = float(df['high'].iloc[-21:-1].max())
    ma20 = float(df['close'].iloc[-20:].mean())
    record(UPPER_20=upper, MA_20=ma20)

    has_pos = bool(context.portfolio.positions.get(g.symbol) and context.portfolio.positions[g.symbol].total_amount > 0)
    if not has_pos and px > upper:
        order_target_value(
            g.symbol,
            context.portfolio.available_cash * 0.95,
            tag='Donchian_20D_Breakout',
            reason=f'HFQ close ({px:.2f}) broke above 20D high ({upper:.2f})',
        )
    elif has_pos and px < ma20:
        order_target(
            g.symbol,
            0,
            tag='MA20_Trend_Exit',
            reason=f'HFQ close ({px:.2f}) fell below MA20 ({ma20:.2f})',
        )
```

---

## Testing & Native Desktop Packaging

```bash
# 1. Run the full automated test suite (SQL double-entry check, lookahead probes, ODS->HFQ pipeline, security gates)
.venv/bin/pytest -q

# 2. Build native macOS desktop bundle (.app & .dmg; requires `pip install -e ".[app]"`)
packaging/mac.sh
```

See [`packaging/README.md`](packaging/README.md) and [`.github/workflows/package.yml`](.github/workflows/package.yml) for Windows installer (`Inno Setup` + `WebView2`) and automated GUI self-check workflows.

---

## Ecosystem & Standardized Historical Datasets

- **100% Free & Open-Source Forever**: Both **AziQuant Pro** and its zero-install single-file HTML companion toolkit **[`quant-tools`](https://github.com/cober2018/quant-tools)** (offline Parquet inspector/resampler/converter + instant NAV tearsheet card) are licensed under **Apache-2.0** with zero paywalls or feature gates. Any standard local CSV or Parquet dataset works out of the box.
- **Ready-to-Use Historical Standardized Parquet Data & Market Analytics**: If you prefer ready-cleaned, multi-year historical standardized ODS Parquet & 1-minute market datasets (complete with verified `adj_factor` tables, suspension records, continuous futures mappings, and drag-and-drop compatibility with AziQuant's `ODS → HFQ` pipeline) as well as daily quantitative market breadth dashboards, visit **[ZhiShu Starlight (`dk.dreamotech.cn`)](https://dk.dreamotech.cn)** and **[DreamOtech (`dreamotech.cn`)](https://dreamotech.cn)**.

---

## License & Disclaimer

- **License**: Distributed under the **[Apache License 2.0](LICENSE)**. Third-party open-source attributions (DuckDB / NumPy / pandas / keyring / pywebview — 0 GPL runtime infection) are documented in **[NOTICE](NOTICE)**.
- **Disclaimer**: AziQuant Pro and its bundled synthetic benchmark datasets are strictly local historical backtesting and quantitative research tools. Nothing in this software constitutes financial or investment advice, stock recommendation, or live trading automation. Past backtest performance does not guarantee future results.
