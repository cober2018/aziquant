"""只有 Windows 才用到的几件事。别的系统不会调用，测试里用假的注册表和环境变量试。"""
from __future__ import annotations

import os
import webbrowser
from pathlib import Path

WEBVIEW2 = "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"  # 微软文档里 WebView2 运行时的编号
WEBVIEW2_URL = "https://go.microsoft.com/fwlink/p/?LinkId=2124703"  # 微软的在线安装程序
DOWNLOADS = "{374DE290-123F-4565-9164-39C4925E467B}"  # 「下载」文件夹在注册表里的编号
MUTEX = "zhishu-backtest-running"  # 安装和卸载程序也认这个名字，见 packaging/windows.iss


def data_dir(env=os.environ) -> Path:
    """放在本机文件夹里。APPDATA 会跟着公司账号同步到别的电脑，几 GB 的行情不能放那里。"""
    return Path(env.get("LOCALAPPDATA") or Path.home() / "AppData/Local")


def _reg(root: str, path: str, name: str, reg=None) -> str | None:
    if reg is None:
        import winreg as reg
    try:
        with reg.OpenKey(getattr(reg, root), path) as k:
            return str(reg.QueryValueEx(k, name)[0])
    except OSError:
        return None


def downloads(reg=None) -> Path:
    """「下载」文件夹可以被用户挪到别的盘，所以问系统。"""
    got = _reg("HKEY_CURRENT_USER", r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders", DOWNLOADS, reg)
    return Path(os.path.expandvars(got)) if got else Path.home() / "Downloads"


def has_webview2(reg=None) -> bool:
    tail = rf"Microsoft\EdgeUpdate\Clients\{WEBVIEW2}"
    places = (("HKEY_LOCAL_MACHINE", rf"SOFTWARE\WOW6432Node\{tail}"), ("HKEY_LOCAL_MACHINE", rf"SOFTWARE\{tail}"),
              ("HKEY_CURRENT_USER", rf"Software\{tail}"))
    return any(_reg(root, path, "pv", reg) not in (None, "", "0.0.0.0") for root, path in places)


def show_in_folder(path: Path) -> str:
    """explorer 要求引号只包住路径；写成列表的话，路径有空格时整段都会被包住，打开的是别的文件夹。"""
    return f'explorer /select,"{path}"'


def _box(text: str, flags: int) -> int:
    import ctypes
    return ctypes.windll.user32.MessageBoxW(None, text, "知数回测", flags)


def ready_to_open() -> bool:
    """开窗口以前：已经开着一份就不再开（两份会抢同一个数据库）；缺 WebView2 就说明怎么装。"""
    import ctypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateMutexW.restype = ctypes.c_void_p
    ready_to_open.mutex = k.CreateMutexW(None, False, MUTEX)  # 留着不关，软件退出时系统会收走
    if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        _box("软件已经打开了，请在任务栏里找到它。", 0x40)
        return False
    if not has_webview2():
        if _box("这台电脑缺少微软的 WebView2，软件的窗口显示不出来。\n\n点「确定」会打开微软的下载链接。装好以后，再打开这个软件。", 0x31) == 1:
            webbrowser.open(WEBVIEW2_URL)
        return False
    return True


def peak_memory() -> int | None:
    """这个进程内存最多用到多少字节。"""
    import ctypes
    from ctypes import wintypes

    class Counters(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("faults", wintypes.DWORD)] + [
            (k, ctypes.c_size_t) for k in ("peak", "now", "a", "b", "c", "d", "e", "f")]
    k = ctypes.WinDLL("kernel32")
    k.GetCurrentProcess.restype = wintypes.HANDLE
    k.K32GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
    c = Counters(cb=ctypes.sizeof(Counters))
    return c.peak if k.K32GetProcessMemoryInfo(k.GetCurrentProcess(), ctypes.byref(c), c.cb) else None
