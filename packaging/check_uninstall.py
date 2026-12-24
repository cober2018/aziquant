"""像用户一样卸载：真的弹出对话框，截图，再点按钮。只在云端的 Windows 上用。

python packaging/check_uninstall.py 卸载程序 截图文件夹
每个对话框都点一次；问要不要留数据时点「否」，也就是全部删掉。
"""
from __future__ import annotations

import ctypes
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from check_app import screenshot  # noqa: E402

YES, NO, OK, CANCEL, WM_COMMAND = 6, 7, 1, 2, 0x0111


def dialogs() -> list[tuple[int, str]]:
    """现在开着的系统对话框：窗口和上面的字。"""
    u, out = ctypes.windll.user32, []
    proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def text(h) -> str:
        b = ctypes.create_unicode_buffer(1000)
        u.GetWindowTextW(h, b, 1000)
        return b.value

    def top(h, _):
        name = ctypes.create_unicode_buffer(50)
        u.GetClassNameW(h, name, 50)
        if name.value == "#32770" and u.IsWindowVisible(h):
            words = [text(h)]
            u.EnumChildWindows(h, proc(lambda c, _: words.append(text(c)) or True), 0)
            if any("知数回测" in w or "要保留" in w for w in words):
                out.append((h, " / ".join(w for w in words if w)))
        return True
    u.EnumWindows(proc(top), 0)
    return out


def main() -> int:
    exe, shots = sys.argv[1], Path(sys.argv[2]).resolve()
    shots.mkdir(parents=True, exist_ok=True)
    u = ctypes.windll.user32
    u.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    u.GetDlgItem.argtypes, u.GetDlgItem.restype = [wintypes.HWND, ctypes.c_int], wintypes.HWND
    subprocess.Popen([exe])
    done, asked, end = set(), False, time.monotonic() + 150
    while time.monotonic() < end and len(done) < 3:
        for h, words in dialogs():
            if h in done:
                continue
            done.add(h)
            screenshot(shots / f"卸载-{len(done)}.png")
            keep = "要保留" in words
            asked |= keep
            button = NO if keep else next((b for b in (YES, OK, CANCEL) if u.GetDlgItem(h, b)), OK)
            print(f"第 {len(done)} 个对话框：{words} → 点了 {button}")
            u.PostMessageW(h, WM_COMMAND, button, 0)
        time.sleep(0.3)
    if not asked:
        print("没有看到问要不要留数据的对话框")
    return 0 if asked and len(done) == 3 else 1


if __name__ == "__main__":
    for f in (sys.stdout, sys.stderr):
        f.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
