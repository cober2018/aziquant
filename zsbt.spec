# Mac 和 Windows 共用的打包配置：pyinstaller --noconfirm zsbt.spec，结果在 dist/（不进 git）。说明见 packaging/README.md
import os
import re
import sys

VERSION = re.search(r'__version__ = "(.+)"', open("zsbt/__init__.py", encoding="utf-8").read())[1]
WIN = sys.platform == "win32"
# 用户的脚本可能用到任何标准库，所以全带上；界面库、测试和安装工具用不到
SKIP = {"tkinter", "turtle", "turtledemo", "idlelib", "test", "lib2to3", "ensurepip", "venv", "distutils", "antigravity", "this", "pydoc_data"}
std = [m for m in sys.stdlib_module_names if m not in SKIP and not m.startswith("_")]

a = Analysis(["zsbt/app.py"], pathex=["."], datas=[("zsbt/ui", "zsbt/ui"), ("zsbt/examples", "zsbt/examples"), ("zsbt/demo", "zsbt/demo"), ("LICENSE", "."), ("NOTICE", ".")],
             hiddenimports=std,
             excludes=["tkinter", "PyQt5", "PyQt6", "PySide2", "PySide6", "matplotlib", "IPython", "pytest", "setuptools", "pip"])
pyz = PYZ(a.pure)
icon = "packaging/icon.ico" if WIN else "packaging/icon.icns"
exes = [EXE(pyz, a.scripts, exclude_binaries=True, name="zhishu-backtest", console=False, icon=icon,
            codesign_identity=os.environ.get("ZSBT_SIGN_ID"), entitlements_file="packaging/mac.entitlements" if not WIN else None)]
if WIN:  # 跑脚本的那个进程：带窗口的程序收不到管道里的内容，所以另做一个
    exes.append(EXE(pyz, a.scripts, exclude_binaries=True, name="zhishu-runner", console=True, icon=icon))
files = COLLECT(*exes, a.binaries, a.datas, name="zhishu-backtest")
if sys.platform == "darwin":
    app = BUNDLE(files, name="知数回测.app", icon=icon, bundle_identifier="local.zhishu.backtest",
                 info_plist={"CFBundleDisplayName": "知数回测", "CFBundleShortVersionString": VERSION, "CFBundleVersion": VERSION,
                             "NSHighResolutionCapable": True, "CFBundleDevelopmentRegion": "zh_CN", "CFBundleLocalizations": ["zh_CN"],
                             "LSMinimumSystemVersion": "12.0"})
