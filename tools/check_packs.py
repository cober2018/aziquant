"""把一批数据包逐个导进新数据库，核对每张表的行数和 manifest 一致，再导一次确认不重复。

用法：python tools/check_packs.py 包1.zip 包2.zip ... [--db-dir 临时目录]
真实数据包只在本机跑，不放进仓库。
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
import zipfile
from pathlib import Path

from zsbt import importer


def manifest_rows(z: Path) -> dict[str, int]:
    with zipfile.ZipFile(z) as f:
        name = next(n for n in f.namelist() if n.endswith("manifest.json") and n.count("/") <= 1)
        m = json.loads(f.read(name).decode("utf-8-sig"))
    out: dict[str, int] = {}
    for x in m.get("files", []):
        path = x.get("path") or x.get("file")
        if path.endswith(".parquet"):
            t = x.get("dataset") or importer.table_name(path)
            out[t] = out.get(t, 0) + int(x.get("rows") or 0)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("zips", nargs="+")
    ap.add_argument("--db-dir", default=None)
    a = ap.parse_args()
    bad = 0
    for z in map(Path, a.zips):
        work = Path(tempfile.mkdtemp(prefix="zsbt_real_", dir=a.db_dir))
        con = importer.connect(work / "db.duckdb")
        t0 = time.time()
        rep = importer.import_zip(con, z)
        secs = time.time() - t0
        want = manifest_rows(z)
        print(f"== {z.name}  {secs:.0f} 秒  {rep.error or ''}")
        for s in rep.skipped:
            print("   跳过/提示：", s)
        for t, n in sorted(want.items()):
            got = rep.tables.get(t)
            added = got.rows_added if got else 0
            ok = "一致" if added == n else "不一致"
            bad += ok != "一致"
            extra = f"  {got.first} 到 {got.last}" if got and got.first else ""
            print(f"   {t}: manifest {n:,} 行，导入 {added:,} 行，{ok}{extra}")
        again = importer.import_zip(con, z)
        dup = sum(t.rows_added for t in again.tables.values())
        print(f"   再导一次新增 {dup} 行")
        bad += dup != 0
        size = sum(p.stat().st_size for p in work.glob("*")) / 1e6
        print(f"   数据库 {size:,.0f} MB")
        con.close()
        for p in work.glob("*"):
            p.unlink()
        work.rmdir()
    print("全部一致" if not bad else f"{bad} 处不一致")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
