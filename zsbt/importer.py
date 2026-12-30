"""把数据包（zip）导入本机 DuckDB 数据库。

约定：
- 一个数据包是一个 zip，里面一个顶层文件夹，含 manifest.json 和 data/*.parquet。
  manifest 写包名、版本、每个文件的行数和 sha256。没有 manifest 的 zip 不导。
- 表名取 manifest 里的 dataset，没写就取文件名，都去掉结尾的日期、年月、代码，
  例如 daily_2025.parquet → daily，main_continuous_1m_IF.parquet → main_continuous_1m。
- 数据原样入库，不改任何值。每张表多一列 _ver，记这一行来自哪个版本的包。
- 不重复导：导过的文件按 sha256 记在 _imports 表，再见到就跳过；每张表按主键去重。
- 同一主键新旧值不一样：以包里 manifest 的版本号为准，版本新的留下，并把冲突记进 _conflicts。
  不知道主键的表只去掉完全相同的行，不做替换。
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import tempfile
import zipfile
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

import duckdb

# 已知表的主键。不在这里的表只按整行去重。
KEYS: dict[str, tuple[str, ...]] = {
    "daily": ("ts_code", "trade_date"),
    "daily_hfq": ("ts_code", "trade_date"),
    "adj_factor": ("ts_code", "trade_date"),
    "suspend": ("ts_code", "trade_date"),
    "stock_basic": ("ts_code",),
    "name_history": ("ts_code", "start_date"),
    "code_change": ("old_code",),
    "trade_calendar": ("trade_date",),
    "minute_1m": ("ts_code", "bar_time"),
    "index_daily": ("ts_code", "trade_date"),
    "index_basic": ("ts_code",),
    "index_minute_1m": ("index_code", "bar_time"),
    "fund_daily": ("ts_code", "trade_date"),
    "fund_basic": ("ts_code",),
    "etf_minute_1m": ("ts_code", "bar_time"),
    "etf_share_size": ("ts_code", "trade_date"),
    "cb_daily": ("ts_code", "trade_date"),
    "cb_basic": ("ts_code",),
    "main_continuous_daily": ("ts_code", "trade_date"),
    "main_continuous_1m": ("ts_code", "bar_time"),
    "fut_basic": ("ts_code",),
}
# 分钟表很大，可以只导部分年份和代码
MINUTE_TABLES = {"minute_1m", "etf_minute_1m", "index_minute_1m", "main_continuous_1m"}
BYTES_PER_ROW = 23  # 分钟表入库后每行约占多少，用来估算空间（实测 1.49 亿行 3.3 GB）
TIME_COLS = ("bar_time", "trade_date", "cal_date", "end_date", "ann_date", "month")
_SUFFIX = re.compile(r"_(\d{4,8}(?:[上下]半年|[至-]\d{4,8})?|[0-9A-Z]+(\.[A-Z]{2})?|cold|hot)$")
_FILE_DATE = re.compile(r"_((?:19|20)\d{2})(?:\d{2}){0,2}\.parquet$")
_VER = re.compile(r"v?(\d{8})(?:_r(\d+))?")


class ImportError_(Exception):
    """导入失败，message 是给人看的中文说明。"""


@dataclass
class TableReport:
    table: str
    rows_added: int = 0
    rows_total: int = 0
    first: str | None = None
    last: str | None = None
    conflicts: int = 0
    gaps: list[str] = field(default_factory=list)


@dataclass
class PackReport:
    file: str
    package: str = ""
    version: str = ""
    tables: dict[str, TableReport] = field(default_factory=dict)
    skipped: list[str] = field(default_factory=list)  # 跳过的文件和原因
    error: str = ""
    partial: bool = False  # 只导了选中的年份或代码


@dataclass
class PackInfo:
    """导入前给人看的：包里分钟线有哪些年份、哪些代码，选了以后大约占多少。"""

    years: list[int]
    codes: list[str]  # 空的表示不拆开就不知道
    rows: int
    bytes: int


def table_name(filename: str) -> str:
    stem = Path(filename).name
    stem = stem[: -len(".parquet")] if stem.endswith(".parquet") else stem
    while True:
        new = _SUFFIX.sub("", stem)
        if new == stem or not new:
            return stem
        stem = new


def version_key(v: str) -> str:
    """把 v20261224_r2 变成可以直接比大小的 20261224.002。认不出的版本排最前面。"""
    m = _VER.search(v or "")
    if not m:
        return "00000000.000"
    return f"{m.group(1)}.{int(m.group(2) or 0):03d}"


def connect(path: str | Path) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect(str(path))
    con.execute("""CREATE TABLE IF NOT EXISTS _imports(
        sha256 VARCHAR PRIMARY KEY, package VARCHAR, version VARCHAR, file VARCHAR,
        table_name VARCHAR, rows_in BIGINT, rows_added BIGINT, imported_at TIMESTAMP)""")
    con.execute("""CREATE TABLE IF NOT EXISTS _conflicts(
        table_name VARCHAR, key_json VARCHAR, old_ver VARCHAR, new_ver VARCHAR, kept VARCHAR, logged_at TIMESTAMP)""")
    return con


def _q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _columns(con, rel: str) -> list[tuple[str, str]]:
    return [(r[0], r[1]) for r in con.execute(f"DESCRIBE SELECT * FROM {rel}").fetchall()]


def _exists(con, table: str) -> bool:
    return bool(con.execute("SELECT count(*) FROM information_schema.tables WHERE table_name = ?",
                            [table]).fetchone()[0])


def _time_col(cols: list[str]) -> str | None:
    return next((c for c in TIME_COLS if c in cols), None)


def _pick(con, path: Path, years: set[int] | None, codes: set[str] | None) -> tuple[str, list]:
    """只要选中的年份和代码时的 WHERE 条件和参数。"""
    cond, args = [], []
    if years is not None:
        cond.append("year(bar_time) IN (SELECT unnest(?))")
        args.append(sorted(years))
    if codes is not None:
        cols = [r[0] for r in con.execute("DESCRIBE SELECT * FROM read_parquet(?)", [str(path)]).fetchall()]
        cond.append(f"{'ts_code' if 'ts_code' in cols else 'index_code'} IN (SELECT unnest(?))")
        args.append(sorted(codes))
    return (" WHERE " + " AND ".join(cond) if cond else ""), args


def _load_file(con, table: str, path: Path, ver: str, years: set[int] | None = None,
               codes: set[str] | None = None) -> tuple[int, int, int]:
    """把一个 parquet 并进表里。返回（文件行数，新增行数，冲突行数）。"""
    where, args = _pick(con, path, years, codes)
    con.execute(f"CREATE OR REPLACE TEMP TABLE _new AS SELECT *, ? AS _ver FROM read_parquet(?){where}",
                [ver, str(path), *args])
    n_in = con.execute("SELECT count(*) FROM read_parquet(?)", [str(path)]).fetchone()[0]
    new_cols = _columns(con, "_new")
    if not _exists(con, table):
        con.execute(f"CREATE TABLE {_q(table)} AS SELECT * FROM _new LIMIT 0")
    old_cols = {c for c, _ in _columns(con, _q(table))}
    for c, typ in new_cols:  # 新版本多出来的列补上，旧行为空
        if c not in old_cols:
            con.execute(f"ALTER TABLE {_q(table)} ADD COLUMN {_q(c)} {typ}")
    names = [c for c, _ in new_cols]
    key = KEYS.get(table)
    if key and not all(k in names for k in key):
        key = None
    if key:
        dup = con.execute(f"SELECT count(*) FROM (SELECT 1 FROM _new GROUP BY {', '.join(map(_q, key))} HAVING count(*) > 1)").fetchone()[0]
        if dup:
            key = None  # 文件里主键本身就重复，退回整行去重，免得误删
    before = con.execute(f"SELECT count(*) FROM {_q(table)}").fetchone()[0]
    conflicts = 0
    if key:
        on = " AND ".join(f"o.{_q(k)} = n.{_q(k)}" for k in key)
        vals = [c for c in names if c not in key and c != "_ver"]
        differ = " OR ".join(f"o.{_q(c)} IS DISTINCT FROM n.{_q(c)}" for c in vals) or "FALSE"
        con.execute(f"""CREATE OR REPLACE TEMP TABLE _clash AS
            SELECT {', '.join('n.' + _q(k) for k in key)}, o._ver AS old_ver, n._ver AS new_ver
            FROM {_q(table)} o JOIN _new n ON {on} WHERE {differ}""")
        conflicts = con.execute("SELECT count(*) FROM _clash").fetchone()[0]
        if conflicts:
            con.execute(f"""INSERT INTO _conflicts SELECT ?, to_json(struct_pack({', '.join(f'{_q(k)} := {_q(k)}' for k in key)}))::VARCHAR,
                old_ver, new_ver, CASE WHEN new_ver > old_ver THEN new_ver ELSE old_ver END, now()::TIMESTAMP FROM _clash""", [table])
            on_c = " AND ".join(f"t.{_q(k)} = c.{_q(k)}" for k in key)
            con.execute(f"DELETE FROM {_q(table)} t USING _clash c WHERE {on_c} AND c.new_ver > c.old_ver")
        con.execute(f"""INSERT INTO {_q(table)} BY NAME SELECT n.* FROM _new n
            WHERE NOT EXISTS (SELECT 1 FROM {_q(table)} o WHERE {on})""")
    else:
        cols = [c for c in names if c != "_ver"]
        same = " AND ".join(f"o.{_q(c)} IS NOT DISTINCT FROM n.{_q(c)}" for c in cols)
        con.execute(f"""INSERT INTO {_q(table)} BY NAME SELECT n.* FROM (SELECT DISTINCT * FROM _new) n
            WHERE NOT EXISTS (SELECT 1 FROM {_q(table)} o WHERE {same})""")
    after = con.execute(f"SELECT count(*) FROM {_q(table)}").fetchone()[0]
    con.execute("DROP TABLE IF EXISTS _new")
    con.execute("DROP TABLE IF EXISTS _clash")
    return n_in, after - before, conflicts


def _summary(con, table: str, rep: TableReport) -> None:
    cols = [c for c, _ in _columns(con, _q(table))]
    rep.rows_total = con.execute(f"SELECT count(*) FROM {_q(table)}").fetchone()[0]
    tc = _time_col(cols)
    if tc:
        lo, hi = con.execute(f"SELECT min({_q(tc)}), max({_q(tc)}) FROM {_q(table)}").fetchone()
        rep.first, rep.last = (str(lo) if lo is not None else None), (str(hi) if hi is not None else None)


def _gaps(con, table: str, prev_last: date | None) -> list[str]:
    """增量接不上的交易日：上次最后一天之后、这次最早一天之前，交易日历里有但表里没有的日子。"""
    if prev_last is None or not _exists(con, "trade_calendar") or table == "trade_calendar":
        return []
    cols = [c for c, _ in _columns(con, _q(table))]
    if "trade_date" not in cols:
        return []
    rows = con.execute(f"""SELECT c.trade_date FROM trade_calendar c
        WHERE c.trade_date > ? AND c.trade_date < (SELECT min(trade_date) FROM {_q(table)} WHERE trade_date > ?)
        AND c.trade_date NOT IN (SELECT DISTINCT trade_date FROM {_q(table)})
        ORDER BY 1""", [prev_last, prev_last]).fetchall()
    return [str(r[0]) for r in rows]


def inspect_zip(zip_path: str | Path, years: set[int] | None = None, codes: set[str] | None = None) -> PackInfo:
    """不导入，只看分钟包里有什么、选中的部分大约多少行、占多少空间。

    只读 manifest 和很小的 adj_factor 文件：每只股票有几天因子，就有几天分钟线（停牌日会略微高估）。
    包里没有 adj_factor 时，按文件名里的年份算，分不出代码。
    """
    with zipfile.ZipFile(zip_path) as zf:
        name = next(n for n in zf.namelist() if n.endswith("manifest.json") and n.count("/") <= 1)
        root = name[: -len("manifest.json")]
        files = json.loads(zf.read(name).decode("utf-8-sig")).get("files", [])
        by_year: dict[int | None, int] = {}
        adj = []
        for f in files:
            rel = f.get("path") or f.get("file")
            if not rel.endswith(".parquet"):
                continue
            table = table_name(f.get("dataset") or rel)
            if table in MINUTE_TABLES:
                m = _FILE_DATE.search(rel)
                y = int(m.group(1)) if m else None
                by_year[y] = by_year.get(y, 0) + int(f.get("rows") or 0)
            elif table == "adj_factor":
                adj.append(root + rel)
        total = sum(by_year.values())
        if not adj or not total:
            rows = sum(n for y, n in by_year.items() if years is None or y is None or y in years)
            return PackInfo(sorted(y for y in by_year if y), [], rows, rows * BYTES_PER_ROW)
        with tempfile.TemporaryDirectory(prefix="zsbt_") as tmp:
            for i, n in enumerate(adj):
                (Path(tmp) / f"{i}.parquet").write_bytes(zf.read(n))
            days = duckdb.connect().execute(
                "SELECT ts_code, year(trade_date), count(*) FROM read_parquet(?) GROUP BY ALL", [f"{tmp}/*.parquet"]).fetchall()
    per_day = total / sum(n for _, _, n in days)
    rows = round(per_day * sum(n for c, y, n in days if (years is None or y in years) and (codes is None or c in codes)))
    return PackInfo(sorted({y for _, y, _ in days}), sorted({c for c, _, _ in days}), rows, rows * BYTES_PER_ROW)


def _drop(path: Path) -> None:
    """删掉用完的临时文件，省得一个大包解开后占两份地方。Windows 上刚读完的文件可能还占着，删不掉就留给最后一起删。"""
    try:
        path.unlink()
    except PermissionError:
        pass


def import_zip(con, zip_path: str | Path, years: set[int] | None = None, codes: set[str] | None = None) -> PackReport:
    """导入一个包。years、codes 只筛分钟表，别的表照常全导；没选的以后还能再导。"""
    zip_path = Path(zip_path)
    rep = PackReport(file=zip_path.name, partial=years is not None or codes is not None)
    try:
        zf = zipfile.ZipFile(zip_path)
    except zipfile.BadZipFile:
        rep.error = "这个文件不是完整的 zip，可能没下载完"
        return rep
    with zf:
        mf = [n for n in zf.namelist() if n.endswith("manifest.json") and n.count("/") <= 1]
        if not mf:
            rep.error = "认不出这个包：里面没有 manifest.json"
            return rep
        root = mf[0].rsplit("/", 1)[0] + "/" if "/" in mf[0] else ""
        manifest = json.loads(zf.read(mf[0]).decode("utf-8-sig"))
        rep.package = manifest.get("package") or root.rstrip("/") or zip_path.stem
        rep.version = manifest.get("version", "")
        # 版本以 manifest 为准；manifest 没写时才看包名、文件名里的 v日期_r几
        ver = version_key(rep.version or rep.package)
        if ver == version_key(""):
            ver = version_key(zip_path.stem)
        listed = {(f.get("path") or f.get("file")): f for f in manifest.get("files", [])}
        members = [n for n in zf.namelist() if n.startswith(root + "data/") and n.endswith(".parquet")]
        # 交易日历先导，后面才能判断增量接不接得上。
        members.sort(key=lambda n: (table_name(n) != "trade_calendar", n))
        tmp = Path(tempfile.mkdtemp(prefix="zsbt_"))
        try:
            for name in members:
                rel = name[len(root):]
                info = listed.get(rel)
                if info is None:
                    rep.skipped.append(f"{rel}：manifest 里没有这个文件，不导")
                    continue
                table = table_name(info.get("dataset") or rel)
                pick = rep.partial and table in MINUTE_TABLES
                fy = _FILE_DATE.search(rel)
                if pick and years is not None and fy and int(fy.group(1)) not in years:
                    continue  # 整个文件都不在选中的年份里，不用解开
                out = tmp / Path(rel).name
                with zf.open(name) as src, open(out, "wb") as dst:
                    shutil.copyfileobj(src, dst)
                sha = _sha256(out)
                if info.get("sha256") and sha != info["sha256"]:
                    rep.skipped.append(f"{rel}：校验对不上，文件可能损坏，不导")
                    _drop(out)
                    continue
                if con.execute("SELECT 1 FROM _imports WHERE sha256 = ?", [sha]).fetchone():
                    rep.skipped.append(f"{rel}：以前导过，跳过")
                    _drop(out)
                    continue
                prev_last = None
                if _exists(con, table) and "trade_date" in [c for c, _ in _columns(con, _q(table))]:
                    prev_last = con.execute(f"SELECT max(trade_date) FROM {_q(table)}").fetchone()[0]
                n_in, added, clash = _load_file(con, table, out, ver, *((years, codes) if pick else (None, None)))
                if info.get("rows") is not None and int(info["rows"]) != n_in:
                    rep.skipped.append(f"{rel}：行数 {n_in} 和 manifest 写的 {info['rows']} 不一样")
                t = rep.tables.setdefault(table, TableReport(table))
                t.rows_added += added
                t.conflicts += clash
                t.gaps += [g for g in _gaps(con, table, prev_last) if g not in t.gaps]
                if not pick:  # 只导了一部分的文件不记，以后还能再导别的年份和代码
                    con.execute("INSERT INTO _imports VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                                [sha, rep.package, rep.version, rel, table, n_in, added, datetime.now()])
                _drop(out)
            for table, t in rep.tables.items():
                _summary(con, table, t)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    return rep


def import_folder(con, folder: str | Path) -> list[PackReport]:
    return [import_zip(con, p) for p in sorted(Path(folder).glob("*.zip"))]


_DATE_ALIASES = ("trade_date", "date", "datetime", "dt", "day", "交易日期", "日期")
_CODE_ALIASES = ("ts_code", "code", "symbol", "ticker", "stock_code", "代码", "标的代码")
_VOL_ALIASES = ("vol", "volume", "成交量")


def _read_expr(path: Path) -> str:
    return "read_parquet(?)" if path.suffix.lower() in (".parquet", ".parq") else "read_csv_auto(?, header=true, ignore_errors=false)"


def _infer_flat_table(path: Path, cols_lower: dict[str, str]) -> str:
    base = table_name(path.stem)
    if base in KEYS:
        return base
    low = path.stem.lower()
    if "etf" in low or "fund" in low:
        return "fund_daily"
    if "cb" in low or "bond" in low:
        return "cb_daily"
    if "index" in low or "idx" in low:
        return "index_daily"
    if "fut" in low:
        return "main_continuous_daily"
    return "daily"


def inspect_data_file(path: str | Path) -> PackInfo:
    """校验单个标准 Parquet / CSV 行情文件（兼容知数 D1/D3/D4 标准表与通用 OHLCV）。"""
    p = Path(path)
    con = duckdb.connect()
    try:
        cols = [r[0] for r in con.execute(f"DESCRIBE SELECT * FROM {_read_expr(p)}", [str(p)]).fetchall()]
    except duckdb.Error as e:
        raise ImportError_(f"这个文件读不懂，格式还不支持：{e}") from None
    finally:
        con.close()
    cols_lower = {c.lower(): c for c in cols}
    base = table_name(p.stem)
    if base in KEYS and all(k in cols for k in KEYS[base]):
        return PackInfo([], [], 0, 0)
    has_date = any(a in cols_lower for a in _DATE_ALIASES)
    has_close = "close" in cols_lower or "收盘" in cols_lower or "收盘价" in cols_lower
    if not (has_date and has_close):
        raise ImportError_("这个文件缺少必需的行情列（日期、收盘价），格式还不支持")
    return PackInfo([], [], 0, 0)


def import_data_file(con, file_path: str | Path) -> PackReport:
    """直接导入单个标准 Parquet / CSV 文件到本地 DuckDB。"""
    p = Path(file_path)
    rep = PackReport(file=p.name, package=p.stem, version="local")
    sha = _sha256(p)
    if con.execute("SELECT 1 FROM _imports WHERE sha256 = ?", [sha]).fetchone():
        rep.skipped.append(f"{p.name}：以前导过，跳过")
        return rep
    try:
        inspect_data_file(p)
    except ImportError_ as e:
        rep.error = str(e)
        return rep

    ver = version_key(p.stem)
    tmp = Path(tempfile.mkdtemp(prefix="zsbt_flat_"))
    try:
        probe = duckdb.connect()
        try:
            col_types = probe.execute(f"DESCRIBE SELECT * FROM {_read_expr(p)}", [str(p)]).fetchall()
            cols = [r[0] for r in col_types]
            cols_lower = {c.lower(): c for c in cols}
            table = _infer_flat_table(p, cols_lower)
            has_decimal = any("DECIMAL" in r[1].upper() for r in col_types)
            if p.suffix.lower() in (".parquet", ".parq") and table in KEYS and all(k in cols for k in KEYS[table]) and not has_decimal:
                pq_out = p
            elif p.suffix.lower() in (".parquet", ".parq") and table in KEYS and all(k in cols for k in KEYS[table]) and has_decimal:
                sel = ", ".join(f"CAST({_q(r[0])} AS DOUBLE) AS {_q(r[0])}" if "DECIMAL" in r[1].upper() else _q(r[0]) for r in col_types)
                pq_out = tmp / f"{table}.parquet"
                target = str(pq_out).replace("'", "''")
                probe.execute(f"COPY (SELECT {sel} FROM {_read_expr(p)}) TO '{target}' (FORMAT PARQUET)", [str(p)])
            else:
                date_col = next((cols_lower[a] for a in _DATE_ALIASES if a in cols_lower), None)
                code_col = next((cols_lower[a] for a in _CODE_ALIASES if a in cols_lower), None)
                close_col = next((cols_lower[a] for a in ("close", "收盘", "收盘价") if a in cols_lower), None)
                open_col = next((cols_lower[a] for a in ("open", "开盘", "开盘价") if a in cols_lower), close_col)
                high_col = next((cols_lower[a] for a in ("high", "最高", "最高价") if a in cols_lower), close_col)
                low_col = next((cols_lower[a] for a in ("low", "最低", "最低价") if a in cols_lower), close_col)
                vol_col = next((cols_lower[a] for a in _VOL_ALIASES if a in cols_lower), None)
                adj_col = cols_lower.get("adj_factor")
                fallback_code = re.sub(r"[^A-Za-z0-9._-]", "", p.stem).upper() or "CUSTOM"
                code_sql = f"CAST({_q(code_col)} AS VARCHAR)" if code_col else f"'{fallback_code}'"
                vol_sql = f"CAST({_q(vol_col)} AS DOUBLE)" if vol_col else "1000000.0"
                adj_sql = f", CAST({_q(adj_col)} AS DOUBLE) AS adj_factor" if adj_col else ""
                pq_out = tmp / f"{table}.parquet"
                target = str(pq_out).replace("'", "''")
                probe.execute(f"""COPY (
                    SELECT {code_sql} AS ts_code,
                           CAST({_q(date_col)} AS DATE) AS trade_date,
                           CAST({_q(open_col)} AS DOUBLE) AS open,
                           CAST({_q(high_col)} AS DOUBLE) AS high,
                           CAST({_q(low_col)} AS DOUBLE) AS low,
                           CAST({_q(close_col)} AS DOUBLE) AS close,
                           {vol_sql} AS vol{adj_sql}
                    FROM {_read_expr(p)}
                    WHERE {_q(date_col)} IS NOT NULL AND {_q(close_col)} IS NOT NULL
                ) TO '{target}' (FORMAT PARQUET)""", [str(p)])
        finally:
            probe.close()

        prev_last = None
        if _exists(con, table) and "trade_date" in [c for c, _ in _columns(con, _q(table))]:
            prev_last = con.execute(f"SELECT max(trade_date) FROM {_q(table)}").fetchone()[0]
        n_in, added, clash = _load_file(con, table, pq_out, ver)
        if table in ("daily", "fund_daily", "index_daily") and "trade_date" in [c for c, _ in _columns(con, _q(table))]:
            if not _exists(con, "trade_calendar"):
                con.execute("CREATE TABLE trade_calendar (trade_date DATE, _ver VARCHAR)")
            con.execute(f"""INSERT INTO trade_calendar BY NAME
                SELECT DISTINCT CAST(trade_date AS DATE) AS trade_date, ? AS _ver FROM {_q(table)}
                WHERE trade_date IS NOT NULL AND CAST(trade_date AS DATE) NOT IN (SELECT trade_date FROM trade_calendar)""", [ver])
        t = rep.tables.setdefault(table, TableReport(table))
        t.rows_added += added
        t.conflicts += clash
        t.gaps += [g for g in _gaps(con, table, prev_last) if g not in t.gaps]
        con.execute("INSERT INTO _imports VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    [sha, rep.package, rep.version, p.name, table, n_in, added, datetime.now()])
        _summary(con, table, t)
    except duckdb.Error as e:
        rep.error = f"导入失败，文件格式可能不兼容：{e}"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return rep
