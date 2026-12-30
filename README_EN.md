# AziQuant (知数回测)

**A 100% free, open-source, local-first quantitative backtesting workbench for China A-shares, ETFs, convertible bonds, and index futures (`Apache-2.0`).**

Zero cloud lock-in, zero strategy upload, zero paywalls. Launch locally and run your first full backtest in 30 seconds with built-in sample data — complete with synchronized equity & drawdown charts, trade frequency / cash-idle ratio, bilateral friction breakdown, 5-point robustness diagnostics, and 1-click high-DPI PNG scorecard export.

---

## Key Features

- **Local-First & Private**: Powered by embedded **DuckDB** on your own machine (`127.0.0.1` only). Your strategies and datasets never leave your computer.
- **Realistic A-Share & ETF Execution**: Accurately models T+1 settlement, open limit-up / limit-down fills, trading suspensions, ex-dividend share adjustments, tiered stamp duty, minimum commissions, and slippage.
- **Friction & Activity Transparency**: Surfaces **annualized trade frequency, empty-position (cash) ratio, return/drawdown ratio, and total fee + slippage drag** right on the primary scorecard.
- **30-Second Zero-Setup Onboarding**: Includes 10 no-code strategy templates (MA Cross, Grid, Bollinger, RSI, Donchian, DCA, etc.) with 1-click conversion to editable Python scripts for full-market multi-asset backtesting.
- **Automated 5-Point Stress Diagnostics**: Automatically checks Buy-and-Hold benchmark, Ex-Top-3 trades, ±20% parameter perturbation, split-period consistency, and 2× transaction cost resilience.
- **1-Click Shareable Scorecard**: Export a crisp 2× Retina PNG summary card directly from the results view.

---

## 30-Second Quickstart

Requires Python `>= 3.10`.

```bash
git clone <your-repo-url> aziquant
cd aziquant
python3 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e .
python -m zsbt.server
```

Open the local URL printed in your terminal and click **Run Sample Backtest** to see results in under 2 seconds.

---

## Data Compatibility

Drag and drop local datasets directly into the Data workbench:

1. **Standard OHLCV `.parquet` / `.csv`**: Automatically maps standard columns (`trade_date`/`date`, `ts_code`/`symbol`, `open`, `high`, `low`, `close`, `vol`/`volume`, `adj_factor`).
2. **Structured Time-Series Packages (`.zip`)**: Natively compatible with **ZhiShu / DreamOtech (`dk.dreamotech.cn`)** historical market data packages (A-share daily/1-min, ETF, convertible bonds, index futures continuous contracts, adjustment factors, suspension & calendar tables).

For standalone offline Parquet-to-Excel/CSV conversion and NAV tearsheets, see the companion open-source repo **`quant-tools`**.

---

## Running Tests

```bash
pytest -q
```

---

## License & Disclaimer

- Licensed under the **Apache License 2.0** ([LICENSE](LICENSE)). 100% free and open source.
- **Disclaimer**: AziQuant is strictly a local historical backtesting and quantitative research tool. It does not provide investment advice, stock recommendations, or return guarantees. Past backtest performance does not indicate future results.
