"""打包以后的自动检查：打开软件，像用户一样点一遍，每一步停下来等外面截图。平时不会运行。

由 packaging/check_app.py 用环境变量 ZSBT_SELFCHECK=结果文件夹 打开。用的是当场编出来的示例数据包。
"""
from __future__ import annotations

import base64
import json
import time
from pathlib import Path


def run(window, out: Path) -> None:
    report: dict = {"ok": False, "steps": []}
    began = time.monotonic()

    def js(code: str):
        got = window.run_js(f"JSON.stringify((() => {{ {code} }})() ?? null)")
        while isinstance(got, str):  # 有的系统会多包一层引号
            try:
                got = json.loads(got)
            except ValueError:
                break
        return got

    def wait(code: str, what: str, sec: float = 60) -> None:
        end = time.monotonic() + sec
        while time.monotonic() < end:
            if js(f"return !!({code})"):
                return
            time.sleep(0.2)
        raise TimeoutError(f"没等到：{what}。页面上写着：{js('return document.body.innerText.slice(0, 1500)')}")

    def click(text: str) -> None:
        find = f"[...document.querySelectorAll('button, a')].find((b) => b.offsetParent && !b.disabled && b.innerText.trim().startsWith({json.dumps(text)}))"
        wait(find, f"「{text}」按钮")
        js(f"{find}.click()")

    def shot(name: str) -> None:
        report["steps"].append({"name": name, "seconds": round(time.monotonic() - began, 1), "text": js("return document.querySelector('#main').innerText.slice(0, 600)")})
        (out / f"{name}.ready").touch()
        end = time.monotonic() + 90  # Windows 第一次截图很慢
        while not (out / f"{name}.done").exists() and time.monotonic() < end:
            time.sleep(0.1)

    has = lambda s: f"document.querySelector('#main').innerText.includes({json.dumps(s)})"
    try:
        window.events.loaded.wait(60)
        js("window.__bad = []; addEventListener('error', (e) => __bad.push(e.message)); addEventListener('unhandledrejection', (e) => __bad.push(String(e.reason)))")
        wait(has("选择文件"), "第一次打开的页面")
        shot("1-打开")
        from . import sample
        data = base64.b64encode(sample.stock_pack(out / "包").read_bytes()).decode()
        js(f"""const b = Uint8Array.from(atob("{data}"), (c) => c.charCodeAt(0)), d = new DataTransfer();
            d.items.add(new File([b], '示例_A股日线.zip'));
            document.querySelector('#drop').dispatchEvent(new DragEvent('drop', {{ dataTransfer: d, bubbles: true, cancelable: true }}))""")
        click("数据好了，去搭规则")
        shot("2-导入后搭规则")
        click("开始回测")
        wait("location.hash.startsWith('#/results') && " + has("总收益"), "填空的结果")
        shot("3-填空的结果")
        first = js("return document.querySelector('#main').innerText.match(/总收益\\s*([^\\s]+%)/)[1]")
        click("改规则")
        click("变成 Python 代码")
        wait("document.querySelector('#code')", "代码框")
        click("开始回测")  # 会另开一个进程
        wait("location.hash.startsWith('#/results') && " + has("写 Python"), "写 Python 的结果")
        wait(has("能检查的"), "写 Python 的体检", 180)
        shot("4-写Python的结果")
        second = js("return document.querySelector('#main').innerText.match(/总收益\\s*([^\\s]+%)/)[1]")
        report.update(fill=first, python=second, errors=js("return window.__bad"), version=js("return document.querySelector('#version').innerText"))
        report["ok"] = first == second and not report["errors"]
    except Exception as e:
        report["error"] = f"{type(e).__name__}: {e}"
        shot("出错")
    (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    window.destroy()
