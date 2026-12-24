"""把数据包（zip）导入本机 DuckDB 数据库。

约定：
- 一个数据包是一个 zip，里面一个顶层文件夹，含 manifest.json 和 data/*.parquet。
  manifest 写包名、版本、每个文件的行数和 sha256。没有 manifest 的 zip 不导。
- manifest 里写了 dataset 就用它当表名；没写就用文件名去掉结尾的日期、年月、代码，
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
TIME_COLS = ("bar_time", "trade_date", "cal_date", "end_date", "ann_date", "month")
_SUFFIX = re.compile(r"_(\d{4,8}|[0-9A-Z]+(\.[A-Z]{2})?|cold|hot)$")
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


def _load_file(con, table: str, path: Path, ver: str) -> tuple[int, int, int]:
    """把一个 parquet 并进表里。返回（文件行数，新增行数，冲突行数）。"""
    con.execute(f"CREATE OR REPLACE TEMP TABLE _new AS SELECT *, ? AS _ver FROM read_parquet(?)",
                [ver, str(path)])
    n_in = con.execute("SELECT count(*) FROM _new").fetchone()[0]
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


def import_zip(con, zip_path: str | Path) -> PackReport:
    zip_path = Path(zip_path)
    rep = PackReport(file=zip_path.name)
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
                out = tmp / Path(rel).name
                with zf.open(name) as src, open(out, "wb") as dst:
                    shutil.copyfileobj(src, dst)
                sha = _sha256(out)
                if info.get("sha256") and sha != info["sha256"]:
                    rep.skipped.append(f"{rel}：校验对不上，文件可能损坏，不导")
                    out.unlink()
                    continue
                if con.execute("SELECT 1 FROM _imports WHERE sha256 = ?", [sha]).fetchone():
                    rep.skipped.append(f"{rel}：以前导过，跳过")
                    out.unlink()
                    continue
                table = info.get("dataset") or table_name(rel)
                prev_last = None
                if _exists(con, table) and "trade_date" in [c for c, _ in _columns(con, _q(table))]:
                    prev_last = con.execute(f"SELECT max(trade_date) FROM {_q(table)}").fetchone()[0]
                n_in, added, clash = _load_file(con, table, out, ver)
                if info.get("rows") is not None and int(info["rows"]) != n_in:
                    rep.skipped.append(f"{rel}：行数 {n_in} 和 manifest 写的 {info['rows']} 不一样")
                t = rep.tables.setdefault(table, TableReport(table))
                t.rows_added += added
                t.conflicts += clash
                t.gaps += [g for g in _gaps(con, table, prev_last) if g not in t.gaps]
                con.execute("INSERT INTO _imports VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                            [sha, rep.package, rep.version, rel, table, n_in, added, datetime.now()])
                out.unlink()
            for table, t in rep.tables.items():
                _summary(con, table, t)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    return rep


def import_folder(con, folder: str | Path) -> list[PackReport]:
    return [import_zip(con, p) for p in sorted(Path(folder).glob("*.zip"))]
