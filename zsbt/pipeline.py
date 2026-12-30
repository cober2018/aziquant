"""本地 ODS Parquet / CSV -> DuckDB 后复权（HFQ）数据加工与质量校验管道。

职责：
1. 扫描本地 ODS Parquet 目录或单文件，自动识别行情主表与复权因子/停牌/日历附表，推导标准字段映射；
2. 执行核心字段完整性、缺失值/异常高低价、主键唯一性、时间连续性及 adj_factor 复权因子覆盖率校验；
3. 在本地 DuckDB 独立完成 ODS -> HFQ 后复权价格序列计算、A 股分板块涨跌停价派生、停牌与 T+1 状态标记落表。
"""
from __future__ import annotations

import re
from datetime import date, timedelta
from pathlib import Path

import duckdb

from . import importer, sample

FIELD_SPECS: list[tuple[str, str, bool, tuple[str, ...]]] = [
    ("ts_code", "标的代码", True, ("ts_code", "symbol", "code", "ticker", "stock_code", "instrument", "sec_code", "index_code", "代码", "标的代码")),
    ("trade_date", "交易时间", True, ("trade_date", "trade_time", "bar_time", "datetime", "date", "dt", "day", "time", "交易日期", "日期")),
    ("open", "开盘价", True, ("open", "px_open", "open_price", "raw_open", "开盘", "开盘价")),
    ("high", "最高价", True, ("high", "px_high", "high_price", "raw_high", "最高", "最高价")),
    ("low", "最低价", True, ("low", "px_low", "low_price", "raw_low", "最低", "最低价")),
    ("close", "收盘价", True, ("close", "px_close", "close_price", "raw_close", "收盘", "收盘价")),
    ("vol", "成交量", False, ("vol", "volume", "qty", "成交量")),
    ("amount", "成交额", False, ("amount", "turnover", "money", "val", "成交额")),
    ("adj_factor", "复权因子", False, ("adj_factor", "hfq_factor", "factor", "复权因子")),
    ("pre_close", "昨收价", False, ("pre_close", "prev_close", "昨收", "昨收价")),
    ("up_limit", "涨停价", False, ("up_limit", "high_limit", "limit_up", "涨停价")),
    ("down_limit", "跌停价", False, ("down_limit", "low_limit", "limit_down", "跌停价")),
]

AUX_PATTERNS = {
    "adj_factor": re.compile(r"(^|[_-])adj[_-]?factor", re.I),
    "suspend": re.compile(r"(^|[_-])suspend", re.I),
    "trade_calendar": re.compile(r"(^|[_-])(trade[_-]?calendar|calendar)", re.I),
    "stock_basic": re.compile(r"(^|[_-])stock[_-]?basic", re.I),
    "fund_basic": re.compile(r"(^|[_-])fund[_-]?basic", re.I),
    "index_basic": re.compile(r"(^|[_-])index[_-]?basic", re.I),
    "index_daily": re.compile(r"(^|[_-])index[_-]?daily", re.I),
}

SUPPORTED_EXTS = (".parquet", ".parq", ".csv")


def _q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _lit_list(paths: list[Path]) -> str:
    escaped = ", ".join("'" + str(p).replace("'", "''") + "'" for p in paths)
    return f"[{escaped}]"


def _read_sql(paths: list[Path]) -> str:
    ext = paths[0].suffix.lower()
    if ext in (".parquet", ".parq"):
        return f"read_parquet({_lit_list(paths)}, union_by_name=true)"
    return f"read_csv_auto({_lit_list(paths)}, header=true, union_by_name=true)"


def _classify_files(target: Path) -> dict[str, list[Path]]:
    if not target.exists():
        raise FileNotFoundError(f"路径不存在：{target}")
    if target.is_file():
        if target.suffix.lower() not in SUPPORTED_EXTS:
            raise ValueError(f"不支持的数据文件后缀：{target.suffix}（仅支持 .parquet / .parq / .csv）")
        return {"quotes": [target], "all": [target]}

    files = sorted(
        p for p in target.rglob("*")
        if p.is_file() and p.suffix.lower() in SUPPORTED_EXTS and not p.name.startswith(".")
    )
    if not files:
        raise ValueError(f"目录内未发现 Parquet 或 CSV 文件：{target}")

    buckets: dict[str, list[Path]] = {"quotes": [], "all": files}
    for p in files:
        stem = p.stem.lower()
        matched = False
        for key, pat in AUX_PATTERNS.items():
            if pat.search(stem):
                buckets.setdefault(key, []).append(p)
                matched = True
                break
        if not matched:
            buckets["quotes"].append(p)

    # 若目录下全是同构行情文件但名字恰好命中 index_daily，作为主行情处理
    if not buckets["quotes"] and "index_daily" in buckets:
        buckets["quotes"] = buckets.pop("index_daily")
    if not buckets["quotes"]:
        raise ValueError(f"目录内仅发现辅助表，未发现主行情 Parquet/CSV 文件：{target}")

    # 主行情按后缀统一取数量最多的一类（优先 Parquet）
    pq_quotes = [p for p in buckets["quotes"] if p.suffix.lower() in (".parquet", ".parq")]
    if pq_quotes:
        buckets["quotes"] = pq_quotes
    return buckets


def _auto_map(columns: list[str], has_adj_table: bool) -> dict[str, str]:
    lower_map = {c.lower(): c for c in columns}
    out: dict[str, str] = {}
    for canonical, _, _, aliases in FIELD_SPECS:
        hit = next((lower_map[a.lower()] for a in aliases if a.lower() in lower_map), "")
        out[canonical] = hit
    if not out["adj_factor"] and has_adj_table:
        out["adj_factor"] = "__EXTERNAL_ADJ_TABLE__"
    return out


def build_demo_ods_dir(base_dir: Path) -> Path:
    """优先直接返回仓库/安装包内置的合规迷你 ODS Parquet 数据源（<200 KB，含独立 adj_factor.parquet）；若缺失则在本地动态生成。"""
    bundled = Path(__file__).resolve().parent / "demo" / "ods_parquet"
    if (bundled / "ods_stock_daily.parquet").exists() and (bundled / "adj_factor.parquet").exists():
        return bundled
    ods_dir = base_dir / "ods_parquet_demo"
    if (ods_dir / "ods_stock_daily.parquet").exists() and (ods_dir / "adj_factor.parquet").exists():
        return ods_dir
    ods_dir.mkdir(parents=True, exist_ok=True)
    cal = sample.calendar()
    daily_rows, adj_rows, susp_rows = [], [], []
    for k, code in enumerate(("600519.SH", "300750.SZ", "688981.SH")):
        d, a, s = sample._stock_rows(code, 21 + k, cal, 35.0 + 18.0 * k)
        daily_rows.extend(d)
        adj_rows.extend(a)
        susp_rows.extend(s)

    con = duckdb.connect()
    try:
        con.execute(f"CREATE TABLE t_daily ({sample.DAILY_COLS})")
        con.executemany("INSERT INTO t_daily VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", daily_rows)
        # 模拟真实底层 ODS：原始日线不含后复权价，复权因子拆在独立 adj_factor.parquet
        con.execute(
            f"COPY (SELECT ts_code, trade_date, open, high, low, close, pre_close, vol, amount FROM t_daily) "
            f"TO '{ods_dir / 'ods_stock_daily.parquet'}' (FORMAT PARQUET)"
        )
        con.execute(f"CREATE TABLE t_adj ({sample.ADJ_COLS})")
        con.executemany("INSERT INTO t_adj VALUES (?, ?, ?)", adj_rows)
        con.execute(f"COPY t_adj TO '{ods_dir / 'adj_factor.parquet'}' (FORMAT PARQUET)")

        if susp_rows:
            con.execute(f"CREATE TABLE t_susp ({sample.SUSP_COLS})")
            con.executemany("INSERT INTO t_susp VALUES (?, ?, ?, ?)", susp_rows)
            con.execute(f"COPY t_susp TO '{ods_dir / 'ods_suspend.parquet'}' (FORMAT PARQUET)")

        con.execute("CREATE TABLE t_cal (trade_date DATE)")
        con.executemany("INSERT INTO t_cal VALUES (?)", [(d,) for d in cal])
        con.execute(f"COPY t_cal TO '{ods_dir / 'ods_trade_calendar.parquet'}' (FORMAT PARQUET)")

        # 沪深300 基准指数
        rng = sample.random.Random(77)
        cl = sample._walk(rng, len(cal), 3800.0, 0.011)
        idx_rows, pre = [], None
        for d, c in zip(cal, cl):
            o = c * (1 + rng.gauss(0, 0.0025))
            pc = pre or c
            idx_rows.append(("000300.SH", d, sample._r(o), sample._r(max(o, c) * 1.004), sample._r(min(o, c) * 0.996),
                             sample._r(c), sample._r(pc), 1e6, 1e8))
            pre = c
        con.execute("CREATE TABLE t_idx (ts_code VARCHAR, trade_date DATE, open DOUBLE, high DOUBLE, low DOUBLE, close DOUBLE, pre_close DOUBLE, vol DOUBLE, amount DOUBLE)")
        con.executemany("INSERT INTO t_idx VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", idx_rows)
        con.execute(f"COPY t_idx TO '{ods_dir / 'index_daily_000300.parquet'}' (FORMAT PARQUET)")

        con.execute("CREATE TABLE t_basic (ts_code VARCHAR, name VARCHAR, list_date DATE)")
        con.executemany("INSERT INTO t_basic VALUES (?, ?, ?)", [
            ("600519.SH", "示例龙头600519", date(2018, 1, 2)),
            ("300750.SZ", "示例成长300750", date(2018, 6, 11)),
            ("688981.SH", "示例科创688981", date(2020, 7, 16)),
        ])
        con.execute(f"COPY t_basic TO '{ods_dir / 'ods_stock_basic.parquet'}' (FORMAT PARQUET)")

        con.execute("CREATE TABLE t_ibasic (ts_code VARCHAR, name VARCHAR)")
        con.executemany("INSERT INTO t_ibasic VALUES (?, ?)", [("000300.SH", "沪深300基准")])
        con.execute(f"COPY t_ibasic TO '{ods_dir / 'ods_index_basic.parquet'}' (FORMAT PARQUET)")
    finally:
        con.close()
    return ods_dir


def inspect_source(path: str | Path) -> dict:
    """扫描本地 ODS Parquet 目录或文件，返回字段结构、自动映射与预览。"""
    target = Path(path).expanduser().resolve()
    buckets = _classify_files(target)
    quotes = buckets["quotes"]
    rel = _read_sql(quotes)
    con = duckdb.connect()
    try:
        schema = con.execute(f"DESCRIBE SELECT * FROM {rel}").fetchall()
        columns = [r[0] for r in schema]
        col_types = {r[0]: r[1] for r in schema}
        sample_rows = con.execute(f"SELECT * FROM {rel} LIMIT 5").fetchall()
    finally:
        con.close()

    has_adj_table = bool(buckets.get("adj_factor"))
    mapping = _auto_map(columns, has_adj_table)
    tcol = mapping.get("trade_date") or ""
    ttype = col_types.get(tcol, "").upper()
    frequency = "1m" if ("TIMESTAMP" in ttype or "bar_time" in tcol.lower() or "trade_time" in tcol.lower()) else "1d"

    return {
        "path": str(target),
        "is_dir": target.is_dir(),
        "files_count": len(buckets["all"]),
        "quote_files": [p.name for p in quotes[:20]],
        "aux_tables": sorted(k for k in buckets if k not in ("quotes", "all")),
        "has_adj_table": has_adj_table,
        "total_bytes": sum(p.stat().st_size for p in buckets["all"]),
        "columns": columns,
        "column_types": col_types,
        "mapping": mapping,
        "field_specs": [{"key": k, "label": lbl, "required": req} for k, lbl, req, _ in FIELD_SPECS],
        "frequency": frequency,
        "preview": [[None if v is None else str(v) for v in row[:10]] for row in sample_rows],
        "preview_columns": columns[:10],
    }


def _resolve_mapping(columns: list[str], has_adj_table: bool, given: dict | None) -> tuple[dict[str, str], list[str]]:
    base = _auto_map(columns, has_adj_table)
    if isinstance(given, dict):
        for k, v in given.items():
            if k in base and isinstance(v, str):
                base[k] = v.strip()
    col_set = set(columns)
    errors: list[str] = []
    for key, label, required, _ in FIELD_SPECS:
        mapped = base.get(key, "")
        if key == "adj_factor" and mapped == "__EXTERNAL_ADJ_TABLE__":
            if not has_adj_table:
                errors.append("未找到独立 adj_factor Parquet 表，请选择列或置空")
            continue
        if key == "ts_code" and not mapped:
            # 单标的宽表允许自动赋予文件名代码
            continue
        if required and not mapped:
            errors.append(f"必选核心字段「{label}（{key}）」尚未映射")
        elif mapped and mapped not in col_set:
            errors.append(f"字段「{label}（{key}）」映射的源列 `{mapped}` 不存在")
    return base, errors


def _adj_join_sql(buckets: dict[str, list[Path]], mapping: dict[str, str]) -> tuple[str, str, bool]:
    """返回（附加 CTE SQL, adj_factor 表达式, 是否有真实复权因子源）。"""
    adj_col = mapping.get("adj_factor", "")
    if adj_col and adj_col != "__EXTERNAL_ADJ_TABLE__":
        return "", f"TRY_CAST(src.{_q(adj_col)} AS DOUBLE)", True
    if buckets.get("adj_factor"):
        adj_rel = _read_sql(buckets["adj_factor"])
        con = duckdb.connect()
        try:
            acols = {r[0].lower(): r[0] for r in con.execute(f"DESCRIBE SELECT * FROM {adj_rel}").fetchall()}
        finally:
            con.close()
        acode = acols.get("ts_code") or acols.get("symbol") or acols.get("code")
        adate = acols.get("trade_date") or acols.get("date") or acols.get("dt")
        afac = acols.get("adj_factor") or acols.get("hfq_factor") or acols.get("factor")
        if acode and adate and afac:
            cte = f""", _ext_adj AS (
                SELECT CAST({_q(acode)} AS VARCHAR) AS ts_code,
                       TRY_CAST({_q(adate)} AS DATE) AS trade_date,
                        max(TRY_CAST({_q(afac)} AS DOUBLE)) AS adj_factor
                FROM {adj_rel}
                GROUP BY 1, 2
            )"""
            return cte, "ea.adj_factor", True
    return "", "NULL::DOUBLE", False


def validate_source(path: str | Path, mapping: dict | None = None) -> dict:
    """对本地 ODS 数据源执行字段映射校验、缺失值审计、连续性与复权因子完整性检验。"""
    target = Path(path).expanduser().resolve()
    buckets = _classify_files(target)
    quotes = buckets["quotes"]
    rel = _read_sql(quotes)

    con = duckdb.connect()
    try:
        columns = [r[0] for r in con.execute(f"DESCRIBE SELECT * FROM {rel}").fetchall()]
        resolved, schema_errors = _resolve_mapping(columns, bool(buckets.get("adj_factor")), mapping)
        if schema_errors:
            return {
                "passed": False,
                "path": str(target),
                "mapping": resolved,
                "rows_total": 0,
                "symbol_count": 0,
                "min_date": None,
                "max_date": None,
                "missing_ohlc": 0,
                "adj_factor_coverage": 0.0,
                "ex_rights_events": 0,
                "checks": [
                    {"key": "schema", "label": "核心字段契约映射", "status": "fail", "detail": "；".join(schema_errors)},
                ],
            }

        fallback_code = re.sub(r"[^A-Za-z0-9._-]", "", quotes[0].stem).upper() or "CUSTOM.SH"
        code_expr = f"CAST(src.{_q(resolved['ts_code'])} AS VARCHAR)" if resolved["ts_code"] else f"'{fallback_code}'"
        t_col = _q(resolved["trade_date"])
        o_col, h_col, l_col, c_col = (_q(resolved[k]) for k in ("open", "high", "low", "close"))
        adj_cte, adj_expr, has_adj_src = _adj_join_sql(buckets, resolved)
        adj_join = "LEFT JOIN _ext_adj ea ON ea.ts_code = b.ts_code AND ea.trade_date = b.trade_date" if adj_cte else ""

        sql = f"""
        WITH _raw AS (
            SELECT {code_expr} AS ts_code,
                   TRY_CAST(src.{t_col} AS DATE) AS trade_date,
                   TRY_CAST(src.{o_col} AS DOUBLE) AS o,
                   TRY_CAST(src.{h_col} AS DOUBLE) AS h,
                   TRY_CAST(src.{l_col} AS DOUBLE) AS l,
                   TRY_CAST(src.{c_col} AS DOUBLE) AS c
                   {',' + adj_expr + ' AS inline_adj' if not adj_cte else ''}
            FROM {rel} src
        ){adj_cte},
        _joined AS (
            SELECT b.ts_code, b.trade_date, b.o, b.h, b.l, b.c,
                   {'ea.adj_factor' if adj_cte else 'b.inline_adj'} AS adj
            FROM _raw b {adj_join}
        ),
        _ordered AS (
            SELECT *,
                   LAG(adj) OVER (PARTITION BY ts_code ORDER BY trade_date) AS prev_adj,
                   LAG(trade_date) OVER (PARTITION BY ts_code ORDER BY trade_date) AS prev_date,
                   ROW_NUMBER() OVER (PARTITION BY ts_code, trade_date ORDER BY trade_date) AS rn
            FROM _joined
        )
        SELECT
            count(*) AS total_rows,
            count(*) FILTER (WHERE ts_code IS NOT NULL AND trade_date IS NOT NULL AND o > 0 AND h > 0 AND l > 0 AND c > 0) AS valid_rows,
            count(DISTINCT ts_code) FILTER (WHERE ts_code IS NOT NULL) AS symbol_count,
            min(trade_date) AS min_date,
            max(trade_date) AS max_date,
            count(*) FILTER (WHERE trade_date IS NULL OR o IS NULL OR h IS NULL OR l IS NULL OR c IS NULL OR o <= 0 OR h <= 0 OR l <= 0 OR c <= 0) AS missing_ohlc,
            count(*) FILTER (WHERE h < l - 1e-6) AS invalid_hl,
            count(*) FILTER (WHERE rn > 1) AS dup_keys,
            count(*) FILTER (WHERE adj IS NOT NULL AND adj > 0) AS adj_valid,
            count(*) FILTER (WHERE prev_adj IS NOT NULL AND adj IS NOT NULL AND abs(adj - prev_adj) > 1e-6) AS ex_events,
            count(*) FILTER (WHERE prev_date IS NOT NULL AND (trade_date - prev_date) > 15) AS long_gaps
        FROM _ordered
        """
        (
            total_rows, valid_rows, symbol_count, min_date, max_date,
            missing_ohlc, invalid_hl, dup_keys, adj_valid, ex_events, long_gaps
        ) = con.execute(sql).fetchone()

        symbols_preview = [
            r[0] for r in con.execute(
                f"SELECT DISTINCT {code_expr} AS c FROM {rel} src WHERE {code_expr} IS NOT NULL ORDER BY 1 LIMIT 12"
            ).fetchall()
        ]
    finally:
        con.close()

    cov = (adj_valid / total_rows) if total_rows > 0 else 0.0
    checks = [
        {
            "key": "schema",
            "label": "ODS 核心字段契约",
            "status": "pass",
            "detail": f"已对齐 ts_code / trade_date / OHLCV 等核心列（{len(quotes)} 个源分片）",
        },
        {
            "key": "missing",
            "label": "缺失值与高低价合法性",
            "status": "fail" if valid_rows == 0 else ("warn" if (missing_ohlc or invalid_hl) else "pass"),
            "detail": (
                f"有效记录 {valid_rows:,} 行，零空值、零高低倒挂"
                if not (missing_ohlc or invalid_hl)
                else f"有效 {valid_rows:,} 行；异常/空值 {missing_ohlc} 行，高低倒挂 {invalid_hl} 行（入库自动剔除）"
            ),
        },
        {
            "key": "uniqueness",
            "label": "主键唯一性 (ts_code, trade_date)",
            "status": "warn" if dup_keys > 0 else "pass",
            "detail": "零重复主键" if dup_keys == 0 else f"检测到 {dup_keys} 条重复主键，管道将自动按最新记录去重",
        },
        {
            "key": "continuity",
            "label": "时间序列区间与连续性",
            "status": "fail" if valid_rows == 0 else ("warn" if long_gaps > 0 else "pass"),
            "detail": f"{min_date} ~ {max_date}（覆盖 {symbol_count} 只标的{f'，含 {long_gaps} 处超 15 日长停牌/休市跨度' if long_gaps else '，连续性正常'}）",
        },
        {
            "key": "adj_factor",
            "label": "复权因子 (adj_factor) 完整性",
            "status": "pass" if (has_adj_src and cov >= 0.999) else "warn",
            "detail": (
                f"覆盖率 {cov * 100:.2f}%，识别到 {ex_events} 次除权除息因子跳变"
                if has_adj_src
                else "源表未附带独立 adj_factor，管道按 1.0000 基准因子连续化"
            ),
        },
        {
            "key": "hfq_derive",
            "label": "HFQ 后复权与 A 股交易状态派生",
            "status": "pass" if valid_rows > 0 else "fail",
            "detail": "就绪：自动计算 hfq_open/high/low/close + 分板块涨跌停价（10%/20%/30%）+ 停牌与 T+1 标记",
        },
    ]

    return {
        "passed": bool(valid_rows > 0),
        "path": str(target),
        "mapping": resolved,
        "rows_total": int(valid_rows),
        "rows_raw": int(total_rows),
        "symbol_count": int(symbol_count),
        "symbols_preview": symbols_preview,
        "min_date": str(min_date) if min_date else None,
        "max_date": str(max_date) if max_date else None,
        "missing_ohlc": int(missing_ohlc),
        "invalid_hl": int(invalid_hl),
        "duplicate_keys": int(dup_keys),
        "adj_factor_coverage": round(float(cov), 6),
        "has_adj_source": has_adj_src,
        "ex_rights_events": int(ex_events),
        "checks": checks,
    }


def materialize_source(con: duckdb.DuckDBPyConnection, path: str | Path, mapping: dict | None = None) -> dict:
    """运行本地 DuckDB ODS -> HFQ 数据加工管道，将原始表、后复权宽表与日历/因子表落入本地引擎库。"""
    val = validate_source(path, mapping)
    if not val["passed"]:
        reasons = "；".join(c["detail"] for c in val["checks"] if c["status"] == "fail") or "无有效行情行"
        raise ValueError(f"ODS 数据源校验未通过：{reasons}")

    target = Path(path).expanduser().resolve()
    buckets = _classify_files(target)
    quotes = buckets["quotes"]
    rel = _read_sql(quotes)
    resolved = val["mapping"]

    fallback_code = re.sub(r"[^A-Za-z0-9._-]", "", quotes[0].stem).upper() or "CUSTOM.SH"
    code_expr = f"CAST(src.{_q(resolved['ts_code'])} AS VARCHAR)" if resolved["ts_code"] else f"'{fallback_code}'"
    t_col = _q(resolved["trade_date"])
    o_col, h_col, l_col, c_col = (_q(resolved[k]) for k in ("open", "high", "low", "close"))
    vol_expr = f"COALESCE(TRY_CAST(src.{_q(resolved['vol'])} AS DOUBLE), 100000.0)" if resolved.get("vol") else "100000.0::DOUBLE"
    amt_expr = f"COALESCE(TRY_CAST(src.{_q(resolved['amount'])} AS DOUBLE), TRY_CAST(src.{c_col} AS DOUBLE) * {vol_expr})" if resolved.get("amount") else f"(TRY_CAST(src.{c_col} AS DOUBLE) * {vol_expr})"
    pre_expr = f"TRY_CAST(src.{_q(resolved['pre_close'])} AS DOUBLE)" if resolved.get("pre_close") else "NULL::DOUBLE"
    up_expr = f"TRY_CAST(src.{_q(resolved['up_limit'])} AS DOUBLE)" if resolved.get("up_limit") else "NULL::DOUBLE"
    dn_expr = f"TRY_CAST(src.{_q(resolved['down_limit'])} AS DOUBLE)" if resolved.get("down_limit") else "NULL::DOUBLE"

    adj_cte, adj_expr, _ = _adj_join_sql(buckets, resolved)
    adj_join = "LEFT JOIN _ext_adj ea ON ea.ts_code = b.ts_code AND ea.trade_date = b.trade_date" if adj_cte else ""

    pipeline_sql = f"""
    CREATE OR REPLACE TEMP TABLE _ods_stage AS
    WITH _raw AS (
        SELECT trim({code_expr}) AS ts_code,
               TRY_CAST(src.{t_col} AS DATE) AS trade_date,
               TRY_CAST(src.{o_col} AS DOUBLE) AS open,
               TRY_CAST(src.{h_col} AS DOUBLE) AS high,
               TRY_CAST(src.{l_col} AS DOUBLE) AS low,
               TRY_CAST(src.{c_col} AS DOUBLE) AS close,
               {vol_expr} AS vol,
               {amt_expr} AS amount,
               {pre_expr} AS raw_pre_close,
               {up_expr} AS raw_up_limit,
               {dn_expr} AS raw_down_limit
               {',' + adj_expr + ' AS inline_adj' if not adj_cte else ''}
        FROM {rel} src
    ){adj_cte},
    _dedup AS (
        SELECT b.ts_code, b.trade_date, b.open, b.high, b.low, b.close, b.vol, b.amount,
               b.raw_pre_close, b.raw_up_limit, b.raw_down_limit,
               {'ea.adj_factor' if adj_cte else 'b.inline_adj'} AS raw_adj
        FROM _raw b {adj_join}
        WHERE b.ts_code IS NOT NULL AND b.ts_code <> ''
          AND b.trade_date IS NOT NULL
          AND b.open > 0 AND b.high > 0 AND b.low > 0 AND b.close > 0
          AND b.high >= b.low - 1e-6
        QUALIFY ROW_NUMBER() OVER (PARTITION BY b.ts_code, b.trade_date ORDER BY b.trade_date DESC) = 1
    ),
    _ffill_adj AS (
        SELECT *,
               COALESCE(
                   CASE WHEN raw_adj > 0 THEN raw_adj ELSE NULL END,
                   LAST_VALUE(CASE WHEN raw_adj > 0 THEN raw_adj ELSE NULL END IGNORE NULLS)
                       OVER (PARTITION BY ts_code ORDER BY trade_date ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW),
                   1.0::DOUBLE
               ) AS adj_factor
        FROM _dedup
    ),
    _derived AS (
        SELECT ts_code,
               trade_date,
               open,
               high,
               low,
               close,
               COALESCE(
                   raw_pre_close,
                   ROUND(
                       LAG(close * adj_factor) OVER (PARTITION BY ts_code ORDER BY trade_date) / NULLIF(adj_factor, 0),
                       4
                   ),
                   open
               ) AS pre_close,
               vol,
               amount,
               adj_factor,
               raw_up_limit,
               raw_down_limit,
               CASE
                   WHEN ts_code LIKE '%.BJ' THEN 0.30
                   WHEN ts_code LIKE '688%.SH' OR ts_code LIKE '689%.SH' OR ts_code LIKE '300%.SZ' OR ts_code LIKE '301%.SZ' THEN 0.20
                   ELSE 0.10
               END AS limit_pct
        FROM _ffill_adj
    )
    SELECT
        ts_code,
        trade_date,
        open,
        high,
        low,
        close,
        ROUND(pre_close, 4) AS pre_close,
        ROUND(close - pre_close, 4) AS change,
        ROUND((close / NULLIF(pre_close, 0) - 1.0) * 100.0, 4) AS pct_chg,
        vol,
        amount,
        COALESCE(raw_up_limit, ROUND(pre_close * (1.0 + limit_pct), 2)) AS up_limit,
        COALESCE(raw_down_limit, ROUND(pre_close * (1.0 - limit_pct), 2)) AS down_limit,
        adj_factor,
        ROUND(open * adj_factor, 6) AS hfq_open,
        ROUND(high * adj_factor, 6) AS hfq_high,
        ROUND(low * adj_factor, 6) AS hfq_low,
        ROUND(close * adj_factor, 6) AS hfq_close,
        (open >= COALESCE(raw_up_limit, ROUND(pre_close * (1.0 + limit_pct), 2)) - 1e-6) AS is_limit_up_open,
        (open <= COALESCE(raw_down_limit, ROUND(pre_close * (1.0 - limit_pct), 2)) + 1e-6) AS is_limit_down_open,
        (vol <= 0) AS is_suspended,
        1::INTEGER AS t_plus,
        'ods_pipeline'::VARCHAR AS _ver
    FROM _derived
    ORDER BY ts_code, trade_date
    """
    con.execute(pipeline_sql)
    rows_n = con.execute("SELECT count(*) FROM _ods_stage").fetchone()[0]

    # 1. Materialize / upsert into `daily`
    daily_cols = "ts_code, trade_date, open, high, low, close, pre_close, change, pct_chg, vol, amount, up_limit, down_limit, adj_factor, _ver"
    if not importer._exists(con, "daily"):
        con.execute(f"CREATE TABLE daily AS SELECT {daily_cols} FROM _ods_stage")
    else:
        existing_cols = {c for c, _ in importer._columns(con, '"daily"')}
        stage_schema = importer._columns(con, "_ods_stage")
        for col, typ in stage_schema:
            if col in daily_cols.split(", ") and col not in existing_cols:
                con.execute(f'ALTER TABLE "daily" ADD COLUMN {_q(col)} {typ}')
        con.execute("""
            DELETE FROM "daily" d
            USING _ods_stage s
            WHERE d.ts_code = s.ts_code AND d.trade_date = s.trade_date
        """)
        con.execute(f'INSERT INTO "daily" BY NAME SELECT {daily_cols} FROM _ods_stage')

    # 2. Materialize / upsert into `daily_hfq` (derived HFQ wide table)
    if not importer._exists(con, "daily_hfq"):
        con.execute("CREATE TABLE daily_hfq AS SELECT * FROM _ods_stage")
    else:
        existing_hfq_cols = {c for c, _ in importer._columns(con, '"daily_hfq"')}
        for col, typ in importer._columns(con, "_ods_stage"):
            if col not in existing_hfq_cols:
                con.execute(f'ALTER TABLE "daily_hfq" ADD COLUMN {_q(col)} {typ}')
        con.execute("""
            DELETE FROM "daily_hfq" d
            USING _ods_stage s
            WHERE d.ts_code = s.ts_code AND d.trade_date = s.trade_date
        """)
        con.execute('INSERT INTO "daily_hfq" BY NAME SELECT * FROM _ods_stage')

    # 3. Materialize / upsert into `adj_factor`
    if not importer._exists(con, "adj_factor"):
        con.execute("CREATE TABLE adj_factor AS SELECT ts_code, trade_date, adj_factor, _ver FROM _ods_stage")
    else:
        con.execute("""
            DELETE FROM "adj_factor" a
            USING _ods_stage s
            WHERE a.ts_code = s.ts_code AND a.trade_date = s.trade_date
        """)
        con.execute('INSERT INTO "adj_factor" BY NAME SELECT ts_code, trade_date, adj_factor, _ver FROM _ods_stage')

    # 4. Materialize / union `trade_calendar` (essential for multi-asset Python script Panel)
    if not importer._exists(con, "trade_calendar"):
        con.execute("CREATE TABLE trade_calendar (trade_date DATE, _ver VARCHAR)")
    if buckets.get("trade_calendar"):
        cal_rel = _read_sql(buckets["trade_calendar"])
        cal_cols = {c.lower(): c for c, _ in importer._columns(con, f"({f'SELECT * FROM {cal_rel} LIMIT 0'})")}
        c_col = cal_cols.get("trade_date") or cal_cols.get("cal_date") or cal_cols.get("date")
        if c_col:
            con.execute(f"""
                INSERT INTO trade_calendar BY NAME
                SELECT DISTINCT TRY_CAST({_q(c_col)} AS DATE) AS trade_date, 'ods_pipeline' AS _ver
                FROM {cal_rel}
                WHERE TRY_CAST({_q(c_col)} AS DATE) IS NOT NULL
                  AND TRY_CAST({_q(c_col)} AS DATE) NOT IN (SELECT trade_date FROM trade_calendar)
            """)
    con.execute("""
        INSERT INTO trade_calendar BY NAME
        SELECT DISTINCT trade_date, 'ods_pipeline' AS _ver
        FROM _ods_stage
        WHERE trade_date NOT IN (SELECT trade_date FROM trade_calendar)
        ORDER BY 1
    """)

    materialized_tables = ["daily", "daily_hfq", "adj_factor", "trade_calendar"]

    # 5. Load optional auxiliary tables if present in directory (suspend, index_daily, stock_basic)
    if buckets.get("suspend"):
        susp_rel = _read_sql(buckets["suspend"])
        if not importer._exists(con, "suspend"):
            con.execute(f"CREATE TABLE suspend AS SELECT *, 'ods_pipeline'::VARCHAR AS _ver FROM {susp_rel}")
        materialized_tables.append("suspend")

    if buckets.get("index_daily"):
        idx_rel = _read_sql(buckets["index_daily"])
        if not importer._exists(con, "index_daily"):
            con.execute(f"CREATE TABLE index_daily AS SELECT *, 'ods_pipeline'::VARCHAR AS _ver FROM {idx_rel}")
        else:
            con.execute(f"""
                INSERT INTO index_daily BY NAME
                SELECT n.*, 'ods_pipeline'::VARCHAR AS _ver FROM {idx_rel} n
                WHERE NOT EXISTS (
                    SELECT 1 FROM index_daily o WHERE o.ts_code = n.ts_code AND o.trade_date = n.trade_date
                )
            """)
        materialized_tables.append("index_daily")

    for aux_tbl in ("stock_basic", "fund_basic", "index_basic"):
        if buckets.get(aux_tbl):
            aux_rel = _read_sql(buckets[aux_tbl])
            con.execute(f"CREATE OR REPLACE TABLE {aux_tbl} AS SELECT *, 'ods_pipeline'::VARCHAR AS _ver FROM {aux_rel}")
            materialized_tables.append(aux_tbl)

    # Record pipeline binding metadata
    con.execute("""
        CREATE TABLE IF NOT EXISTS _pipeline_sources (
            source_path VARCHAR PRIMARY KEY,
            rows_materialized BIGINT,
            symbol_count BIGINT,
            min_date VARCHAR,
            max_date VARCHAR,
            adj_coverage DOUBLE,
            mapping_json VARCHAR,
            updated_at TIMESTAMP
        )
    """)
    import json
    from datetime import datetime as _dt
    con.execute("DELETE FROM _pipeline_sources WHERE source_path = ?", [str(target)])
    con.execute(
        "INSERT INTO _pipeline_sources VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        [
            str(target),
            int(rows_n),
            int(val["symbol_count"]),
            val["min_date"],
            val["max_date"],
            float(val["adj_factor_coverage"]),
            json.dumps(resolved, ensure_ascii=False),
            _dt.now(),
        ],
    )
    con.execute("DROP TABLE IF EXISTS _ods_stage")
    con.execute("CHECKPOINT")

    return {
        "path": str(target),
        "rows_materialized": int(rows_n),
        "symbol_count": val["symbol_count"],
        "symbols_preview": val["symbols_preview"],
        "min_date": val["min_date"],
        "max_date": val["max_date"],
        "adj_factor_coverage": val["adj_factor_coverage"],
        "ex_rights_events": val["ex_rights_events"],
        "tables": materialized_tables,
        "checks": val["checks"],
    }
