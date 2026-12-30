"""运行前检查脚本：把用不了的函数、时间、写法按行号一次列全。只读语法树，不运行代码。"""
from __future__ import annotations

import ast
import builtins
import dis
import importlib.util
import re
from dataclasses import asdict, dataclass

NO_DATA = {
    "get_index_stocks": "指数成分股", "get_index_weights": "指数成分股权重", "get_concept_stocks": "概念股名单",
    "get_concepts": "概念列表", "get_concept": "概念列表", "get_factor_values": "因子数据", "get_all_factors": "因子数据",
    "get_factor_kanban_values": "因子数据", "get_history_fundamentals": "财务报表",
    "get_fundamentals_continuously": "财务报表", "get_ticks": "逐笔数据", "get_current_tick": "逐笔数据",
    "get_call_auction": "集合竞价数据", "run_query": "财务和宏观数据库",
}
NOT_YET = {
    "get_money_flow": "资金流", "get_mtss": "两融", "get_margincash_stocks": "两融", "get_marginsec_stocks": "两融",
    "get_billboard_list": "龙虎榜", "get_industry_stocks": "行业", "get_industry": "行业", "get_industries": "行业",
    "LimitOrderStyle": "限价单", "StopMarketOrderStyle": "停止单", "cancel_order": "撤单",
    "set_subportfolios": "多个账户", "transfer_cash": "多个账户", "inout_cash": "中途存取钱",
    "margincash_open": "融资融券", "margincash_close": "融资融券", "marginsec_open": "融资融券", "marginsec_close": "融资融券",
    "get_dominant_future": "期货", "get_future_contracts": "期货", "futures_margin_rate": "期货", "StepRelatedSlippage": "期货",
    "portfolio_optimizer": "组合优化", "subscribe": "逐笔行情", "send_message": "发消息", "write_file": "读写平台文件",
    "read_file": "读写平台文件", "neutralize": "因子处理", "winsorize": "因子处理", "winsorize_med": "因子处理",
    "standardlize": "因子处理",
}
NO_TABLE = {"income": "利润表", "balance": "资产负债表", "cash_flow": "现金流量表", "indicator": "财务指标"}
NO_MODULE = {"jqfactor": "因子库", "jqlib": "指标库"}
# 脚本里直接能用的名字，和 script.Runner._names 一致（有测试守着）
API = set("""g log pd np print run_daily run_weekly run_monthly unschedule_all order order_target order_value
order_target_value get_open_orders get_orders get_trades attribute_history history get_price get_bars get_current_data
get_all_securities get_security_info get_extras get_trade_days get_all_trade_days get_valuation get_fundamentals query
valuation or_ and_ normalize_code set_benchmark set_order_cost set_slippage set_option set_universe record set_commission
OrderCost PriceRelatedSlippage FixedSlippage MarketOrderStyle PerTrade datetime timedelta math isnan mean enable_profile""".split())
ENTRY = {"initialize", "on_bar", "handle_data", "before_trading_start", "after_trading_end", "on_strategy_end"}
OLD_PANDAS = {"ix": ".ix 请改成 .loc 或 .iloc", "Panel": "Panel 已经取消，请用 DataFrame"}
OURS = {"jqdata", "kuanke", "kuanke.user_space_api"}  # 运行时由 script.Runner.run 提供
TIMERS = {"run_daily": 1, "run_weekly": 2, "run_monthly": 2}  # 时间是第几个位置参数


@dataclass
class Issue:
    line: int
    text: str  # 不含行号
    time: str = ""  # 盘中时间，界面据此给「改成 09:30 再跑」
    warn: bool = False  # 查不准的只提醒，不拦着运行


def no_data(name: str) -> str:
    return f"用了 {name}（{NO_DATA[name]}）。软件里没有这项数据，不能运行"


def not_yet(name: str) -> str:
    return f"用了 {name}（{NOT_YET[name]}）。这一版还不支持"


def phase_of(time: str) -> str | None:
    """'before' 开盘前 / 'open' 开盘 / 'after' 收盘后；盘中时间返回 None。"""
    t = str(time).strip()
    if t in ("open", "every_bar", ""):
        return "open"
    if t in ("before_open", "after_close"):
        return "before" if t == "before_open" else "after"
    if t.startswith("open-"):
        return "before"
    h, _, m = t.partition(":")
    if not (h.isdigit() and m[:2].isdigit()):
        return None
    at = int(h) * 60 + int(m[:2])
    return "before" if at < 570 else "open" if at == 570 else "after" if at >= 900 else None


def need_minutes(time: str) -> str:
    return f"要在 {time} 运行，日线里没有这个时间的价格"


SYNTAX = (("expected ':'", "末尾少了一个冒号「:」"), ("was never closed", "有括号没有配对"), ("unterminated string", "引号没有配对"),
          ("expected an indented block", "这里要往右缩进"), ("unindent does not match", "缩进没有对齐"),
          ("unexpected indent", "缩进多了"), ("inconsistent use of tabs", "空格和 Tab 混用了"),
          ("Missing parentheses in call to 'print'", "print 要写成 print(…)，这是 Python 3 的写法"),
          ("invalid character", "有中文标点，请换成英文标点"))


def undefined(src: str, tree: ast.AST) -> list[Issue]:
    """没有定义过的名字。看编译后的指令：哪些名字要到全局里找，而全局里从来没有放过。"""
    codes, used, made = [compile(src, "<script>", "exec")], [], set()
    for c in codes:  # 边走边加，里层的函数也看到
        codes += [k for k in c.co_consts if hasattr(k, "co_code")]
        for x in dis.get_instructions(c):
            if x.opname in ("LOAD_GLOBAL", "LOAD_NAME"):
                used.append((x.argval, x.positions.lineno, c.co_name))
            elif x.opname in ("STORE_GLOBAL", "STORE_NAME"):
                made.add(x.argval)
    known = made | API | set(NO_DATA) | set(NOT_YET) | set(NO_TABLE) | set(dir(builtins)) | {"finance", "macro", "__file__", "__annotations__"}
    names = {n for n, _, _ in used}
    # 下面几种情况查不准：名字可能是运行时才放进去的，或者那一段根本不会运行
    loose = bool(names & {"exec", "eval", "globals", "vars", "setattr"}) or any(
        isinstance(n, ast.ImportFrom) and n.module not in OURS and n.names[0].name == "*" for n in ast.walk(tree))
    tried = {ln for n in ast.walk(tree) if isinstance(n, ast.Try) for b in n.body for ln in range(b.lineno, b.end_lineno + 1)}
    idle = {n.name for n in tree.body if isinstance(n, ast.FunctionDef)} - names - ENTRY
    return [Issue(ln, f"{n} 这个名字没有定义过", warn=loose or ln in tried or where in idle)
            for n, ln, where in used if n not in known]


PER_STOCK = {"attribute_history", "get_price", "get_bars", "history", "get_valuation"}
LOOPS = (ast.For, ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)


def one_by_one(tree: ast.AST) -> list[Issue]:
    """从全市场里选、又在循环里一只一只取数的地方。能跑，只是慢。"""
    if not {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} & {"get_all_securities", "get_fundamentals"}:
        return []
    out = []
    for loop in (n for n in ast.walk(tree) if isinstance(n, LOOPS)):
        targets = [loop.target] if isinstance(loop, ast.For) else [g.target for g in loop.generators]
        each = {n.id for t in targets for n in ast.walk(t) if isinstance(n, ast.Name)}
        for n in ast.walk(loop):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in PER_STOCK \
                    and any(isinstance(a, ast.Name) and a.id in each for a in n.args + [k.value for k in n.keywords]):
                out.append(Issue(n.lineno, "在循环里一只一只取数。用 history 一次取多只会快很多", warn=True))
    return out


def missing_libs(tree: ast.AST) -> list[Issue]:
    """引用了软件里没有的库。写在 try 或函数里的不一定会运行到，只提醒。"""
    sure = {id(n) for n in tree.body}
    out = []
    for n in ast.walk(tree):
        if not isinstance(n, (ast.Import, ast.ImportFrom)):
            continue
        for m in [n.module or ""] if isinstance(n, ast.ImportFrom) else [a.name for a in n.names]:
            root = m.split(".")[0]
            if m in OURS or root in NO_MODULE:
                continue
            if not root or root in ("jqdata", "kuanke") or importlib.util.find_spec(root) is None:
                out.append(Issue(n.lineno, f"用了 {m or '同一个文件夹里的其他文件'}。软件里没有这个库，运行到这里会停下", warn=id(n) not in sure))
    return out


def minute_data(tree: ast.AST) -> list[Issue]:
    """取数时周期写了分钟，比如 unit='1m'、frequency='minute'。"""
    out = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in PER_STOCK:
            for a in n.args + [k.value for k in n.keywords]:
                if isinstance(a, ast.Constant) and isinstance(a.value, str) and re.fullmatch(r"\d+m|minute", a.value):
                    out.append(Issue(a.lineno, f"{n.func.id} 要取 {a.value} 的数据，需要 1 分钟线，现在只有日线"))
    return out


def by_name(tree: ast.AST) -> list[Issue]:
    """用到股票名称的地方。只拿来判断 ST、退市的不提醒，那两样是按当天给的。"""
    fine = {id(x) for n in ast.walk(tree) if isinstance(n, ast.Compare) and isinstance(n.left, ast.Constant)
            and n.left.value in ("ST", "*ST", "*", "退", "退市") for x in ast.walk(n)}
    return [Issue(n.lineno, "数据里没有以前的名称，这里拿到的是代码，前面标着当天是不是 ST、退市。按名称里的字选不出股票", warn=True)
            for n in ast.walk(tree) if id(n) not in fine and isinstance(n, ast.Attribute)
            and (n.attr == "display_name" or n.attr == "name" and isinstance(n.value, ast.Subscript))]


def check(src: str) -> list[Issue]:
    try:
        tree = ast.parse(src)
    except SyntaxError as e:
        msg = next((zh for en, zh in SYNTAX if en in (e.msg or "")), f"写法不对，Python 看不懂（{e.msg}）")
        return [Issue(e.lineno or 1, msg)]
    own = {n.name for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.ClassDef))}
    own |= {n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
    out: list[Issue] = []
    for n in ast.walk(tree):
        name = n.id if isinstance(n, ast.Name) else n.attr if isinstance(n, ast.Attribute) else None
        if isinstance(n, (ast.Import, ast.ImportFrom)):
            mods = [n.module or ""] if isinstance(n, ast.ImportFrom) else [a.name for a in n.names]
            for m in mods:
                if m.split(".")[0] in NO_MODULE:
                    out.append(Issue(n.lineno, f"用了 {m}（{NO_MODULE[m.split('.')[0]]}）。这一版还不支持"))
        elif isinstance(n, ast.Name) and name not in own:
            if name in NO_DATA:
                out.append(Issue(n.lineno, no_data(name)))
            elif name in NOT_YET:
                out.append(Issue(n.lineno, not_yet(name)))
            elif name in NO_TABLE:
                out.append(Issue(n.lineno, f"用了 {name}（{NO_TABLE[name]}）。软件里没有这项数据，不能运行"))
        elif isinstance(n, ast.Attribute) and name == "run_query":
            out.append(Issue(n.lineno, no_data(name)))
        elif isinstance(n, ast.Attribute) and name in OLD_PANDAS:
            out.append(Issue(n.lineno, f"用了旧版 pandas 的写法。{OLD_PANDAS[name]}"))
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in TIMERS:
            at = next((k.value for k in n.keywords if k.arg == "time"), None)
            i = TIMERS[n.func.id]
            at = at or (n.args[i] if len(n.args) > i else None)
            if isinstance(at, ast.Constant) and isinstance(at.value, str) and phase_of(at.value) is None:
                out.append(Issue(at.lineno, need_minutes(at.value), time=at.value))
    out += undefined(src, tree) + one_by_one(tree) + by_name(tree) + missing_libs(tree) + minute_data(tree)
    if not own & {"initialize", "handle_data", "on_bar"}:
        out.append(Issue(1, "没找到 initialize、on_bar 或 handle_data，软件不知道从哪里开始运行"))
    seen, uniq = set(), []
    for x in sorted(out, key=lambda x: x.line):
        if (x.line, x.text) not in seen:
            seen.add((x.line, x.text))
            uniq.append(x)
    return uniq


def constants(src: str) -> dict[str, float]:
    """脚本开头写明的数字参数（大写名字 = 数字），体检「参数改一点点」用。"""
    out = {}
    for n in ast.parse(src).body:
        if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name) \
                and n.targets[0].id.isupper() and isinstance(n.value, ast.Constant) \
                and type(n.value.value) in (int, float):
            out[n.targets[0].id] = n.value.value
    return out


def literals(src: str) -> tuple[set[str], int]:
    """代码里写到的全部文字（用来提前读标的）和最大的整数（用来决定多读几天）。"""
    vals = [n.value for n in ast.walk(ast.parse(src)) if isinstance(n, ast.Constant)]
    return ({v for v in vals if isinstance(v, str)}, max([v for v in vals if type(v) is int and 0 < v <= 2500], default=0))


ORDER_FUNCS = {"order", "order_target", "order_value", "order_target_value"}


def validate_contract(src: str) -> dict:
    """校验自定义策略脚本是否满足《AziQuant 策略代码架构与必写模块规范》。"""
    base_issues = check(src)
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return {
            "ok": False,
            "hooks": {},
            "tagged_orders": 0,
            "untagged_orders": 0,
            "params": {},
            "issues": [asdict(x) for x in base_issues],
        }

    funcs = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}
    contract_issues: list[Issue] = []
    hooks: dict[str, dict] = {}

    # 1. 必写初始化模块：def initialize(context)
    init_fn = funcs.get("initialize")
    if init_fn is None:
        contract_issues.append(Issue(1, "缺少必写初始化模块：必须定义 def initialize(context):"))
        hooks["initialize"] = {"present": False, "valid": False}
    else:
        n_args = len(init_fn.args.args)
        n_req = n_args - len(init_fn.args.defaults)
        valid_sig = (n_req <= 1 <= n_args) or bool(init_fn.args.vararg)
        hooks["initialize"] = {"present": True, "valid": valid_sig, "line": init_fn.lineno}
        if not valid_sig:
            contract_issues.append(Issue(init_fn.lineno, "initialize 签名错误：应接收 1 个入参 def initialize(context):"))

    # 2. 必写交易执行模块：on_bar(context, data) / handle_data(context, data) / initialize 内注册 run_daily|weekly|monthly
    scheduled_callbacks: list[tuple[str, int]] = []
    if init_fn is not None:
        for node in ast.walk(init_fn):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in TIMERS:
                cb_name = node.args[0].id if node.args and isinstance(node.args[0], ast.Name) else ""
                scheduled_callbacks.append((cb_name, node.lineno))

    has_exec = False
    for bar_hook in ("on_bar", "handle_data"):
        fn = funcs.get(bar_hook)
        if fn is not None:
            has_exec = True
            n_args = len(fn.args.args)
            n_req = n_args - len(fn.args.defaults)
            valid_sig = (n_req <= 2 <= n_args) or bool(fn.args.vararg)
            hooks[bar_hook] = {"present": True, "valid": valid_sig, "line": fn.lineno}
            if not valid_sig:
                contract_issues.append(Issue(fn.lineno, f"{bar_hook} 签名错误：应接收 2 个入参 def {bar_hook}(context, data):"))

    if scheduled_callbacks:
        has_exec = True
        for cb_name, ln in scheduled_callbacks:
            cb_fn = funcs.get(cb_name)
            if cb_name and cb_fn is not None:
                n_args = len(cb_fn.args.args)
                n_req = n_args - len(cb_fn.args.defaults)
                valid_cb = (n_req <= 1 <= n_args) or bool(cb_fn.args.vararg)
                hooks[f"scheduled:{cb_name}"] = {"present": True, "valid": valid_cb, "line": cb_fn.lineno}
                if not valid_cb:
                    contract_issues.append(Issue(cb_fn.lineno, f"定时回调函数 {cb_name} 签名错误：应定义为 def {cb_name}(context):"))

    if not has_exec:
        ln = init_fn.lineno if init_fn is not None else 1
        contract_issues.append(
            Issue(ln, "缺少必写行情执行模块：请定义 def on_bar(context, data): 或在 initialize 中注册 run_daily/run_weekly/run_monthly")
        )

    # 3. 可选生命周期钩子签名校验
    for opt_hook in ("before_trading_start", "after_trading_end", "on_strategy_end"):
        fn = funcs.get(opt_hook)
        if fn is not None:
            n_args = len(fn.args.args)
            n_req = n_args - len(fn.args.defaults)
            valid_opt = (n_req <= 1 <= n_args) or bool(fn.args.vararg)
            hooks[opt_hook] = {"present": True, "valid": valid_opt, "line": fn.lineno}
            if not valid_opt:
                contract_issues.append(Issue(fn.lineno, f"{opt_hook} 签名错误：应定义为 def {opt_hook}(context):"))

    # 4. 下单指令买卖原因标签（tag / reason）契约检查
    tagged_orders = 0
    untagged_orders = 0
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ORDER_FUNCS:
            kw_names = {k.arg for k in node.keywords if k.arg}
            if kw_names & {"tag", "reason"}:
                tagged_orders += 1
            else:
                untagged_orders += 1
                contract_issues.append(
                    Issue(
                        node.lineno,
                        f"{node.func.id}(...) 未传入 tag / reason 买卖原因标签，归因面板将按代码行号兜底归类",
                        warn=True,
                    )
                )

    merged = base_issues + contract_issues
    seen, uniq = set(), []
    for x in sorted(merged, key=lambda item: (item.line, item.warn)):
        if (x.line, x.text) not in seen:
            seen.add((x.line, x.text))
            uniq.append(asdict(x))

    ok = not any(not item["warn"] for item in uniq)
    return {
        "ok": ok,
        "hooks": hooks,
        "tagged_orders": tagged_orders,
        "untagged_orders": untagged_orders,
        "params": constants(src),
        "issues": uniq,
    }
