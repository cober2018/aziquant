# 打包成 Mac 软件：.venv/bin/pyinstaller --noconfirm zsbt.spec，结果在 dist/（不进 git）
import sys

# 用户的脚本可能用到任何标准库，所以全带上；界面库、测试和安装工具用不到
SKIP = {"tkinter", "turtle", "turtledemo", "idlelib", "test", "lib2to3", "ensurepip", "venv", "distutils", "antigravity", "this", "pydoc_data"}
std = [m for m in sys.stdlib_module_names if m not in SKIP and not m.startswith("_")]

a = Analysis(["zsbt/app.py"], pathex=["."], datas=[("zsbt/ui", "zsbt/ui"), ("zsbt/examples", "zsbt/examples")], hiddenimports=std,
             excludes=["tkinter", "PyQt5", "PyQt6", "PySide2", "PySide6", "matplotlib", "IPython", "pytest", "setuptools", "pip"])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, exclude_binaries=True, name="zhishu-backtest", console=False)
app = BUNDLE(COLLECT(exe, a.binaries, a.datas, name="zhishu-backtest"), name="知数回测.app", bundle_identifier="local.zhishu.backtest",
             info_plist={"CFBundleDisplayName": "知数回测", "CFBundleShortVersionString": "0.1.0", "NSHighResolutionCapable": True,
                         "CFBundleDevelopmentRegion": "zh_CN", "CFBundleLocalizations": ["zh_CN"], "LSMinimumSystemVersion": "12.0"})
