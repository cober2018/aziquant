"""打包以后的自动检查：打开软件，像真实外部用户一样走完 Pro V2 全链路并截图核验。平时不会运行。

由 packaging/check_app.py 用环境变量 ZSBT_SELFCHECK=结果文件夹 打开。
验证项：
1. 开箱首屏自动完成 ODS -> HFQ 6 项绿灯校验与示范回测渲染（K 线 B/S + 买卖归因 + 交割单）；
2. 切换至数据管道页核验 6 项 ALL CHECKS GREEN 与 HFQ 宽表就绪；
3. 切换至策略工作台，将参数化模板一键转写为 Python 源码并双轨运行，核对净收益率严格一致且零前端报错。
"""
from __future__ import annotations

import json
import time
from pathlib import Path


def run(window, out: Path) -> None:
    report: dict = {"ok": False, "steps": []}
    began = time.monotonic()

    def js(code: str):
        got = window.run_js(f"JSON.stringify((() => {{ {code} }})() ?? null)")
        while isinstance(got, str):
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
        find = f"[...document.querySelectorAll('button, a')].find((b) => b.offsetParent && !b.disabled && b.innerText.trim().includes({json.dumps(text)}))"
        wait(find, f"「{text}」按钮")
        js(f"{find}.click()")

    def shot(name: str) -> None:
        report["steps"].append({"name": name, "seconds": round(time.monotonic() - began, 1), "text": js("return document.querySelector('#main').innerText.slice(0, 600)")})
        (out / f"{name}.ready").touch()
        end = time.monotonic() + 90
        while not (out / f"{name}.done").exists() and time.monotonic() < end:
            time.sleep(0.1)

    has = lambda s: f"document.querySelector('#main').innerText.includes({json.dumps(s)})"
    try:
        window.events.loaded.wait(60)
        js("window.__bad = []; addEventListener('error', (e) => __bad.push(e.message)); addEventListener('unhandledrejection', (e) => __bad.push(String(e.reason)))")
        wait("location.hash.startsWith('#/results') && " + has("NET RETURN") + " && " + has("买入信号归因"), "开箱全景回测工作台")
        shot("1-开箱全景工作台")

        js("location.hash = '#/data'")
        wait("location.hash.startsWith('#/data') && " + has("ALL CHECKS GREEN") + " && " + has("daily_hfq"), "ODS至HFQ数据管道全绿")
        shot("2-ODS数据管道全绿")

        js("location.hash = '#/rules'")
        wait("location.hash.startsWith('#/rules') && " + has("策略研发与回测主控工作台"), "策略工作台")
        click("参数化因子模板")
        wait(has("转写为 Python 源码"), "参数化模板面板")
        click("运行回测")
        wait("location.hash.startsWith('#/results') && " + has("双均线交叉"), "模板回测结果")
        shot("3-模板回测结果")
        first = js("return document.querySelector('.qm-val').innerText.trim()")

        click("编辑策略")
        wait("location.hash.startsWith('#/rules') && " + has("转写为 Python 源码"), "返回模板页")
        click("转写为 Python 源码")
        wait("!!document.querySelector('#code')", "Python 代码编辑器")
        click("运行回测")
        wait("location.hash.startsWith('#/results') && " + has("双均线交叉") + " && document.querySelectorAll('.bs-pin').length > 0", "Python 回测结果", 120)
        shot("4-Python双轨结果")
        second = js("return document.querySelector('.qm-val').innerText.trim()")

        report.update(fill=first, python=second, errors=js("return window.__bad"), version=js("return document.querySelector('#version').innerText"))
        report["ok"] = bool(first and first == second and not report["errors"])
    except Exception as e:
        report["error"] = f"{type(e).__name__}: {e}"
        shot("出错")
    (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    window.destroy()
