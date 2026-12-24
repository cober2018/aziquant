import json
import zipfile
from datetime import date

from zsbt import importer, sample


def _manifest_rows(zpath):
    with zipfile.ZipFile(zpath) as z:
        m = json.loads(z.read(next(n for n in z.namelist() if n.endswith("manifest.json"))))
    out = {}
    for f in m["files"]:
        t = importer.table_name(f["path"])
        out[t] = out.get(t, 0) + f["rows"]
    return out


def test_table_name():
    assert importer.table_name("data/daily_2025.parquet") == "daily"
    assert importer.table_name("data/daily_hfq_20261223.parquet") == "daily_hfq"
    assert importer.table_name("data/minute_1m_202607.parquet") == "minute_1m"
    assert importer.table_name("data/main_continuous_1m_IF.parquet") == "main_continuous_1m"
    assert importer.table_name("data/index_minute_1m_000300.SH.parquet") == "index_minute_1m"
    assert importer.table_name("data/minute_1m_600519.SH_cold.parquet") == "minute_1m"
    assert importer.table_name("data/fut_basic.parquet") == "fut_basic"


def test_version_key():
    assert importer.version_key("v20261224_r2") > importer.version_key("v20261224")
    assert importer.version_key("v20261225") > importer.version_key("v20261224_r9")
    assert importer.version_key("") < importer.version_key("v20000101")


def test_rows_match_manifest_and_reimport_adds_nothing(tmp_path, packs):
    con = importer.connect(tmp_path / "db.duckdb")
    zpath = packs[0]
    rep = importer.import_zip(con, zpath)
    for table, n in _manifest_rows(zpath).items():
        assert rep.tables[table].rows_total == n
    again = importer.import_zip(con, zpath)
    assert again.tables == {}
    assert all("以前导过" in s for s in again.skipped)


def test_corrupt_file_is_not_imported(tmp_path, packs):
    src = packs[1]
    bad = tmp_path / "bad.zip"
    with zipfile.ZipFile(src) as zi, zipfile.ZipFile(bad, "w") as zo:
        for n in zi.namelist():
            data = zi.read(n)
            if n.endswith("index_daily.parquet"):
                data = data[:100] + bytes([data[100] ^ 0xFF]) + data[101:]
            zo.writestr(n, data)
    con = importer.connect(tmp_path / "db.duckdb")
    rep = importer.import_zip(con, bad)
    assert "index_daily" not in rep.tables
    assert any("校验对不上" in s for s in rep.skipped)


def test_no_manifest_is_refused(tmp_path):
    z = tmp_path / "x.zip"
    with zipfile.ZipFile(z, "w") as zo:
        zo.writestr("x/data/daily_2025.parquet", b"")
    assert "manifest" in importer.import_zip(importer.connect(tmp_path / "db.duckdb"), z).error


def test_increment_joins_full_and_reports_gaps(tmp_path):
    cal = sample.calendar()
    full = sample.stock_pack(tmp_path / "a", days=cal[:-10], package="全量")
    inc_ok = sample.stock_pack(tmp_path / "b", days=cal[-10:-9], package="增量1", version="v20260102")
    inc_gap = sample.stock_pack(tmp_path / "c", days=cal[-6:], package="增量2", version="v20260103")
    con = importer.connect(tmp_path / "db.duckdb")
    importer.import_zip(con, full)
    r1 = importer.import_zip(con, inc_ok)
    assert r1.tables["daily"].gaps == []
    assert r1.tables["daily"].last == str(cal[-10])
    r2 = importer.import_zip(con, inc_gap)
    assert r2.tables["daily"].gaps == [str(d) for d in cal[-9:-6]]
    assert r2.tables["daily"].last == str(cal[-1])


def test_conflict_newer_version_wins(tmp_path):
    con = importer.connect(tmp_path / "db.duckdb")
    old = sample.stock_pack(tmp_path / "a", version="v20260101")
    importer.import_zip(con, old)
    # 同一天的数据，新版本改了收盘价
    con.execute("CREATE TABLE edit AS SELECT * EXCLUDE (_ver) FROM daily WHERE trade_date = DATE '2025-06-03'")
    con.execute("UPDATE edit SET close = close + 0.01")
    _repack(con, tmp_path / "new.zip", "v20260105_r1")
    rep = importer.import_zip(con, tmp_path / "new.zip")
    assert rep.tables["daily"].conflicts == 2 and rep.tables["daily"].rows_added == 0
    assert con.execute("SELECT count(*) FROM daily WHERE trade_date = DATE '2025-06-03' AND _ver = '20260105.001'").fetchone()[0] == 2
    con.execute("UPDATE edit SET close = close + 1")
    _repack(con, tmp_path / "older.zip", "v20251201")
    rep = importer.import_zip(con, tmp_path / "older.zip")
    assert rep.tables["daily"].conflicts == 2
    # 旧版本的值不会盖掉新版本
    assert con.execute("SELECT count(*) FROM daily WHERE _ver = '20251201.000'").fetchone()[0] == 0
    assert con.execute("SELECT count(*) FROM _conflicts").fetchone()[0] == 4


def _repack(con, zpath, version):
    import hashlib
    import tempfile
    from pathlib import Path
    d = Path(tempfile.mkdtemp())
    p = d / "daily_2025.parquet"
    con.execute(f"COPY edit TO '{p}' (FORMAT parquet)")
    data = p.read_bytes()
    n = con.execute("SELECT count(*) FROM edit").fetchone()[0]
    man = {"package": "改过的包", "version": version,
           "files": [{"path": "data/daily_2025.parquet", "rows": n, "sha256": hashlib.sha256(data).hexdigest()}]}
    with zipfile.ZipFile(zpath, "w") as z:
        z.writestr("改过的包/manifest.json", json.dumps(man, ensure_ascii=False))
        z.writestr("改过的包/data/daily_2025.parquet", data)


def test_all_sample_kinds_load(con):
    from zsbt import market
    for code, kind in [("DEMOA", "stock"), ("DEMOETF", "etf"), ("DEMOCB", "cb"), ("DEMOF", "future"), ("DEMOIDX", "index")]:
        assert market.kind_of(con, code) == kind
        m = market.load(con, code)
        assert m.times[0] == date(2021, 1, 4)
