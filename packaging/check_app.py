"""把打包好的软件真的打开，走一遍，每一步截图：python packaging/check_app.py 软件的路径 结果文件夹

软件里走的步骤在 zsbt/selfcheck.py。这里负责打开、截图、看结果，并确认退出以后没有留下进程。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

WIN = sys.platform == "win32"
NAMES = ("zhishu-backtest.exe", "zhishu-runner.exe") if WIN else ("zhishu-backtest",)


def screenshot(path: Path) -> None:
    if WIN:
        code = ("Add-Type -AssemblyName System.Windows.Forms,System.Drawing; $b=[Windows.Forms.SystemInformation]::VirtualScreen; "
                "$i=New-Object Drawing.Bitmap $b.Width,$b.Height; [Drawing.Graphics]::FromImage($i).CopyFromScreen($b.Location,[Drawing.Point]::Empty,$b.Size); "
                f"$i.Save('{path}')")
        subprocess.run(["powershell", "-NoProfile", "-Command", code], timeout=60)
    else:
        subprocess.run(["screencapture", "-x", str(path)], timeout=30)


def left() -> list[str]:
    if WIN:
        out = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True, errors="replace").stdout
        return [x for x in out.splitlines() if any(n in x for n in NAMES)]
    return subprocess.run(["pgrep", "-x", NAMES[0]], capture_output=True, text=True).stdout.split()


def main() -> int:
    exe, out = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
    out.mkdir(parents=True, exist_ok=True)
    before = left()
    if before:
        print("已经有一份软件开着，先关掉再检查：", before)
        return 1
    env = {**os.environ, "ZSBT_SELFCHECK": str(out)}
    env.setdefault("ZSBT_DATA_DIR", str(out / "数据"))
    p = subprocess.Popen([str(exe)], env=env)
    end = time.monotonic() + 420
    while p.poll() is None and time.monotonic() < end:
        for f in sorted(out.glob("*.ready")):
            time.sleep(1)  # 等页面画完
            screenshot(f.with_suffix(".png"))
            f.rename(f.with_suffix(".done"))
        time.sleep(0.1)
    stuck = p.poll() is None
    if stuck:
        screenshot(out / "卡住.png")
        p.kill()
    for f in out.glob("*.done"):
        f.unlink()
    time.sleep(3)
    rep = out / "report.json"
    r = json.loads(rep.read_text(encoding="utf-8")) if rep.exists() else {"ok": False, "error": "软件没有写出结果"}
    print(json.dumps(r, ensure_ascii=False, indent=1))
    rest = left()
    if stuck:
        print("软件一直没有退出")
    if rest:
        print("退出以后还留着进程：", rest)
    return 0 if r["ok"] and not stuck and not rest and p.returncode == 0 else 1


if __name__ == "__main__":
    for f in (sys.stdout, sys.stderr):
        f.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
