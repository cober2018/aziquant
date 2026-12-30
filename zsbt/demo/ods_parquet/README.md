# Built-in Mini ODS Parquet Demo Dataset (`< 200 KB`)

All `.parquet` files in this directory are **100% synthetic geometric-Brownian-motion benchmark series** deterministically generated via `zsbt/sample.py` (Apache-2.0) to demonstrate AziQuant Pro V2's local DuckDB `ODS → HFQ` data engineering pipeline out of the box. They contain zero proprietary exchange market data.

- `ods_stock_daily.parquet`: Raw unadjusted OHLCV daily bars (`600519.SH` Main Board ±10%, `300750.SZ` ChiNext ±20%, `688981.SH` STAR ±20%; `2021-01-04` ~ `2025-12-31`, 3,858 rows).
- `adj_factor.parquet`: Standalone cumulative adjustment factor table (`ts_code`, `trade_date`, `adj_factor`) with 6 deterministic ex-rights / ex-dividend factor jumps (100% row coverage).
- `index_daily_000300.parquet`: Synthetic `000300.SH` benchmark index daily series (1,288 rows).
- `ods_trade_calendar.parquet`, `ods_stock_basic.parquet`, `ods_index_basic.parquet`, `ods_suspend.parquet`: Auxiliary metadata and suspension records.
