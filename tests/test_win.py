"""Windows 才走到的几处。在别的系统上用假的注册表、环境变量来试；真的那部分由云端的 Windows 机器跑。"""
import os
import sys
from contextlib import contextmanager
from pathlib import Path

import pytest

from zsbt import runner, server, win


class FakeReg:
    HKEY_LOCAL_MACHINE, HKEY_CURRENT_USER = "LM", "CU"

    def __init__(self, values):
        self.values = values

    @contextmanager
    def OpenKey(self, root, path):
        if not any(k[:2] == (root, path) for k in self.values):
            raise FileNotFoundError(path)
        yield root, path

    def QueryValueEx(self, key, name):
        if (*key, name) not in self.values:
            raise FileNotFoundError(name)
        return self.values[(*key, name)], 1


EDGE = rf"Microsoft\EdgeUpdate\Clients\{win.WEBVIEW2}"


@pytest.mark.parametrize("values,want", [
    ({}, False), ({("LM", rf"SOFTWARE\WOW6432Node\{EDGE}", "pv"): "0.0.0.0"}, False),
    ({("LM", rf"SOFTWARE\WOW6432Node\{EDGE}", "pv"): "140.0.1"}, True), ({("CU", rf"Software\{EDGE}", "pv"): "140.0.1"}, True)])
def test_webview2_is_looked_up(values, want):
    assert win.has_webview2(FakeReg(values)) is want


def test_folders(monkeypatch):
    key = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
    monkeypatch.setenv("ZS_HOME", "D:/我的 文件")
    assert win.downloads(FakeReg({("CU", key, win.DOWNLOADS): "$ZS_HOME/下载"})) == Path("D:/我的 文件/下载")
    assert win.downloads(FakeReg({})) == Path.home() / "Downloads"
    assert win.data_dir({"LOCALAPPDATA": "C:/Users/张三/AppData/Local", "APPDATA": "C:/漫游"}) == Path("C:/Users/张三/AppData/Local")
    assert win.show_in_folder(Path("a b/表 1.csv")) == f'explorer /select,"{Path("a b/表 1.csv")}"'


def test_packed_windows_uses_the_windowless_program(monkeypatch, tmp_path):
    """打包后跑脚本：Windows 用旁边那个不带窗口的程序，Mac 再开一份自己。"""
    seen = []
    monkeypatch.setattr(runner.subprocess, "Popen", lambda cmd, **kw: seen.append((cmd, kw)) or type("P", (), {"stdin": open(tmp_path / "x", "w")})())
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "zhishu-backtest.exe"))
    for name, want in (("win32", "zhishu-runner.exe"), ("darwin", "zhishu-backtest.exe")):
        monkeypatch.setattr(runner.sys, "platform", name)
        runner.start({"src": "中文"})
        assert Path(seen[-1][0][0]).name == want and seen[-1][0][1:] == ["--child"] and seen[-1][1]["encoding"] == "utf-8"


def test_port_in_use_moves_to_another(tmp_path):
    app = server.App(tmp_path / "home")
    a = server.make_server(app)
    try:
        with pytest.raises(OSError):
            server.make_server(app, a.server_port)
    finally:
        a.server_close()


def test_home_with_spaces_chinese_and_quote(tmp_path):
    """用户名是中文、带空格或单引号时，建库、跑脚本都要正常。"""
    from zsbt import sample
    home = tmp_path / "张 三's 电脑"
    app = server.App(home, downloads=home / "下载")
    app.ready_sample()
    p = runner.start({"db": str(app.sample_path), "src": "def initialize(context):\n    log.info('中文')\n    run_daily(f)\n\ndef f(context):\n    order('DEMOA', 100)\n",
                      "start": "2021-01-04", "end": "2021-02-01", "cash": 1e5})
    out = p.stdout.read()
    assert '"text": "中文"' in out and '"type": "done"' in out


@pytest.mark.skipif(sys.platform != "win32", reason="只在 Windows 上跑")
def test_real_windows_calls():
    assert win.peak_memory() > 1e6 and runner.free_memory() > 1e6
    assert win.downloads().name and win.data_dir().exists()
    assert isinstance(win.has_webview2(), bool)
