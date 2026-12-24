"""双击打开的软件：一个窗口，里面是本机界面。界面和计算都在这台电脑上。"""
from __future__ import annotations

import os
import sys


def main() -> None:
    if "--child" in sys.argv:  # 跑脚本的那个进程，见 runner.start
        from zsbt import runner
        return runner.child()
    import threading

    import webview

    from zsbt import server

    app = server.App(os.environ.get("ZSBT_DATA_DIR") or server.default_dir())  # 试的时候可以换个文件夹
    try:
        srv = server.make_server(app, 8765)  # 端口固定，深色浅色这类设置下次打开才还在
    except OSError:
        srv = server.make_server(app)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    webview.settings["ALLOW_DOWNLOADS"] = True  # 「存成文件」
    webview.create_window("知数回测", server.url_of(app, srv), width=1360, height=880, min_size=(1100, 700), text_select=True)
    webview.start(private_mode=False, localization={
        "global.ok": "好", "global.cancel": "取消", "global.quit": "退出", "global.quitConfirmation": "要退出吗？", "global.saveFile": "存成文件",
        "cocoa.menu.about": "关于", "cocoa.menu.services": "服务", "cocoa.menu.view": "显示", "cocoa.menu.edit": "编辑",
        "cocoa.menu.hide": "隐藏", "cocoa.menu.hideOthers": "隐藏其他", "cocoa.menu.showAll": "全部显示", "cocoa.menu.quit": "退出",
        "cocoa.menu.fullscreen": "进入全屏", "cocoa.menu.cut": "剪切", "cocoa.menu.copy": "拷贝", "cocoa.menu.paste": "粘贴",
        "cocoa.menu.selectAll": "全选"})
    if app.py:
        app.py["proc"].kill()
    srv.shutdown()


if __name__ == "__main__":
    main()
