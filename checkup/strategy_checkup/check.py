#!/usr/bin/env python3
"""策略体检：只读你的策略代码，不运行、不联网，查三类会让回测虚高的问题。

用法：
    python3 check.py 我的策略.py        查一个文件（也支持 .ipynb）
    python3 check.py 策略文件夹          查整个文件夹
    python3 check.py                    查自带的示例

只用 Python 自带的库，需要 Python 3.8 或更高版本。
"""
import sys

if sys.version_info < (3, 8):
    sys.exit("需要 Python 3.8 或更高版本，你现在用的是 %d.%d。" % sys.version_info[:2])

import ast
import html
import json
import re
import warnings
from datetime import datetime
from pathlib import Path

VERSION = "1.0.1"
NOT_CHECKED = "没看到回测代码，没有检查"
MUST, ASK, TIP = "确定有问题", "需要人看", "提示"
LEVELS = (MUST, ASK, TIP)
FUTURE, COST, ALIVE = "偷看未来数据", "没算手续费", "只用现存股票"
GROUPS = (FUTURE, COST, ALIVE)

# 编号: (类别, 问题, 为什么会骗人, 怎么改)
RULES = {
    "F1": (FUTURE, "把后面几天的数据挪到了今天",
           "shift、diff、pct_change 里填负数，取到的是以后的数据。实盘时这些数还不存在。",
           "做买卖判断只用正数，例如 shift(1)。如果这一列只是用来统计事后涨跌，或当作模型的训练目标，可以保留，但不能参与买卖判断。"),
    "F2": (FUTURE, "滚动窗口居中，用到了后半段的数据",
           "center=True 会把今天放在窗口中间，窗口后半段是以后的日子。",
           "去掉 center=True。"),
    "F3": (FUTURE, "用后面的数据填前面的空格",
           "bfill 会拿以后的数填今天的缺口，例如新股上市前也有了价格。",
           "改用 ffill（用以前的数往后填），开头填不上的就留空。"),
    "F4": (FUTURE, "盘中取了当天收盘后才有的数据",
           "这段代码在收盘前运行，取的却是当天的日线（收盘价、最高最低价、成交量等），这些数收盘后才有。",
           "结束日期改成 context.previous_date；或者用 attribute_history / history，它们取日线时不含当天。"),
    "F5": (FUTURE, "没有打开平台的防未来开关",
           "这个开关默认是关的。打开后，策略取到未来数据时平台会直接报错，等于多一道保险。",
           '在 initialize 里加一行：set_option("avoid_future_data", True)'),
    "F6": (FUTURE, "财务数据按报告期取，没看公布日期",
           "一季报 3 月 31 日截止，通常 4 月才公布。按报告期取数，会提前用到还没公布的业绩。",
           "按公布日期取。聚宽用 date 参数，不用 statDate；Tushare 用 ann_date 判断当时能不能看到。"),
    "F7": (FUTURE, "判断条件里用到了下一根 K 线",
           "循环到第 i 根时，条件里读了第 i+1 根，也就是后面的数据。",
           "条件只用第 i 根和以前的数据；第 i+1 根只能用来算成交价。"),
    "F8": (FUTURE, "用当天收盘出的信号，赚了当天的涨幅",
           "信号要等收盘才算得出来，这时当天的涨幅已经结束了，买不到。这是自己写回测最常见的错。",
           "信号往后挪一天再乘，例如 signal.shift(1) * ret。"),
    "F9": (FUTURE, "先看完整段历史再做判断",
           "用全部历史的平均数、波动，或随机打乱的样本，等于提前知道了后面的行情。",
           "平均数和波动改用 rolling 或 expanding；切分训练和测试数据时按时间先后切，不要打乱。"),
    "F10": (FUTURE, "回测里用了电脑今天的日期",
            "取数截止到你运行程序的那天，回测走到几年前时也能看到最新的数据或名单。",
            "改用回测当时的日期，例如 context.previous_date。"),
    "C1": (COST, "手续费是 0",
           "每次买卖都要付佣金，卖股票还要付印花税。换手越多，不算费用时虚高得越厉害。",
           "按你的真实费率填。佣金常见是万分之几、每笔最低 5 元；股票卖出印花税 2023-08-28 起是 0.05%，之前是 0.1%。"),
    "C2": (COST, "整段回测没有算手续费",
           "代码里算了收益，但找不到佣金、印花税或滑点。",
           "每次调仓都扣掉费用。先按单边 0.1% 试，看结论还在不在。"),
    "C3": (COST, "股票的印花税填成了 0",
           "卖出股票要交印花税：2023-08-28 起 0.05%，之前 0.1%。买卖 ETF 不用交。",
           "如果买卖的是股票，close_tax 填实际税率；如果只买卖 ETF，可以不管这一条。"),
    "C4": (COST, "滑点是 0",
           "实际成交价总会比你看到的差一点。成交量小的股票差得更多。",
           "设一个合理的滑点，再把它翻倍跑一次，看结论还在不在。"),
    "C5": (COST, "写了费率，但没有用上",
           "代码里有费率这个变量，后面却没有用它扣钱，等于没算。",
           "在每次调仓时扣掉：换手 × 费率。"),
    "C6": (COST, "没有自己设手续费，用的是平台默认值",
           "聚宽的默认值不是 0，所以不算漏掉；但默认费率不一定和你的账户一样。",
           "用 set_order_cost 按自己的费率填一次。"),
    "S1": (ALIVE, "拿今天的名单去跑过去的行情",
           "今天的名单里只有活到现在的公司，退市的、被剔出指数的都不见了，等于提前避开了输家。",
           "用当时的名单：股票列表要包含已退市的，指数成分要按当时的日期取。"),
    "S2": (ALIVE, "取全部股票时没有写日期",
           "聚宽不写日期时，会返回所有年份的股票，包括当时还没上市和已经退市的。",
           "写上日期，例如 get_all_securities(['stock'], date=context.previous_date)。"),
    "S3": (ALIVE, "指数成分写死在某一天",
           "整段回测都用同一天的成分股。这一天之前，等于提前知道谁会进指数。",
           "把日期换成回测当时的日期。"),
    "S4": (ALIVE, "股票名单是手工写死的",
           "如果这些股票是看过后来的走势才挑的，回测一定好看。",
           "写清楚名单是哪天、按什么规则定的，回测从那天之后开始；或者改成按规则选。"),
    "S5": (ALIVE, "把中间有缺口的股票整只删掉了",
           "dropna(axis=1) 会删掉晚上市的和中途退市的股票，剩下的都是一直活着的。",
           "不要整列删。没有价格的日子当作不能买卖就行。"),
    "F11": (FUTURE, "周线、月线的日期标在了开头",
            "label='left' 会把这一周（月）最后一天的收盘价，记在上一周末或月初的日期上。再填回每天，就提前几天知道了。",
            "去掉 label='left'，让日期落在这一段的最后一天，再往后挪一天使用。"),
    "F12": (FUTURE, "截止日期算到了今天以后",
            "取数的截止日期是月底，或者今天再往后加几天，回测里会把还没发生的行情一起取出来。",
            "截止日期最多到前一个交易日，例如 context.previous_date。"),
    "F13": (FUTURE, "用到了回测结束日",
            "回测结束日是最后才知道的日子。拿它去取行情、算门槛，等于先看完全程再做决定。",
            "换成回测当天的前一个交易日。"),
    "F14": (FUTURE, "看当天收盘价决定，却按当天开盘价成交",
            "条件要等收盘才知道成不成立，那时开盘价早就过去了，买不到。",
            "今天收盘出信号，下一个交易日开盘再成交。"),
    "F15": (FUTURE, "把整周、整月、整年算出来的数填回了每一天",
            "transform 会把一段时间的最后值、最大值、平均值写到这段的每一天，月初就知道了月底的数。",
            "改用 expanding 或 rolling，只算到当天；或者用上一个月的结果。"),
    "F16": (FUTURE, "按当天最低价买，或按当天最高价卖",
            "收盘后才知道哪个价是最低、最高，盘中做不到刚好买在最低点。",
            "改用下一个交易日的开盘价；要模拟限价单，就先定好价格，再看当天有没有碰到。"),
    "F17": (FUTURE, "取数的截止日期写死成某一天",
            "如果这一天晚于回测开始，回测前面的日子就用到了后面的行情。",
            "换成回测当天的前一个交易日；如果是专门用回测开始以前的数据定门槛，可以不改。"),
    "F18": (FUTURE, "整个月（周）的信号填回了这个月的每一天",
            "月末才算得出的信号，按月份对回每一天，月初就用上了月底的结果；再往后挪一天也挡不住。",
            "先把月度信号往后挪一个月（shift(1)），再填回每天。"),
    "C10": (COST, "手续费像是多除了一次",
            "费率已经是小数（例如 0.0003），后面又除以 10000 或 100，等于几乎没扣。",
            "费率写成小数就直接乘；写成基点（bp）才除以 10000。"),
    "C7": (COST, "手续费的开关或费率默认是关的，没看到哪里打开",
           "函数里留了手续费的参数，默认值却是 0 或 False，调用的地方也没有传，等于没扣。",
           "调用时把费率传进去，或者把默认值改成真实费率。"),
    "C8": (COST, "算出了扣费后的收益，后面却没有用它",
           "扣完费的那一列没有再被用到，净值和统计用的可能是没扣费的。",
           "净值、年化、回撤都用扣费后的那一列来算。"),
    "C9": (COST, "换手是按总仓位的变化算的",
           "先把各只的仓位加起来再看变化：满仓换股时总仓位不变，换手算出来是 0，手续费就没扣到。",
           "先算每一只的仓位变化，取绝对值，再加起来：w.diff().abs().sum(axis=1)。"),
    "S6": (ALIVE, "只留下现在还在的",
           "用「没有退市日」「没有剔除日」「状态是上市」来筛，留下的都是活到今天的，后来退市、被调出的都不见了。",
           "按当时的日期判断：上市日（纳入日）早于当天，并且退市日（剔除日）为空或晚于当天。"),
    "S7": (ALIVE, "名单来自一个没有日期的文件",
           "看不出这份名单是哪天定的。如果是现在整理的，拿去跑过去的行情就漏掉了退市和被调出的。",
           "确认名单的日期；最好用带纳入日、剔除日的历史名单。"),
    "S8": (ALIVE, "用回测结束日的名单或状态选股",
           "回测中间的每一天都不可能知道结束那天的名单，也不知道谁会在那之前退市。",
           "改成用回测当天（或前一个交易日）的名单。"),
}

COST_WORD = re.compile(
    r"(?<![a-z])(fees?|commissions?|comm|slippage|slip|tax|(trade|trading|transaction|tx)_?costs?|costs?|cost_rate)(?![a-z])"
    r"|手续费|佣金|印花税|滑点|费率|交易成本", re.I)
NOT_COST = re.compile(r"cost_?price|avg_?cost|hold_?cost|成本价", re.I)
LABEL_WORD = re.compile(
    r"label|target|future|fwd|forward|next|tomorrow|after|predict|(^|_)y($|_)|未来|次日|明日|后续|预测|标签|目标", re.I)
PRICE_WORD = re.compile(r"close|open|high|low|price|ret$|return|pct|收盘|开盘|涨", re.I)
NOT_PRICE = re.compile(r"list|stock|code|date|name|day|代码|日期|股票", re.I)
SKIP_LIST = re.compile(r"black|exclude|ignore|ban|黑名单|剔除|排除", re.I)
ETF_OR_INDEX = {"000300", "000905", "000852", "000016", "000010", "000688", "000985"}
CODE = re.compile(r"^(sh|sz|bj)?\.?(\d{6})(\.(XSHG|XSHE|SH|SZ|SS|BJ))?$", re.I)
STOCK_PREFIX = re.compile(r"^(00[0-3]|30[01]|60[0135]|68[89]|4[38]|8[378]|92)")
DATE_CALLS = {"now", "today", "date", "strftime", "strptime", "str", "to_datetime", "Timestamp", "datetime"}
PLATFORM_CALLS = {"set_benchmark", "set_order_cost", "set_commission", "set_slippage", "run_daily", "run_weekly",
                  "run_monthly", "order_target", "order_target_value", "order_value", "attribute_history",
                  "get_index_stocks", "get_all_securities", "get_current_data"}
# 按股票选股的取数函数：用到了就说明买卖的是股票
STOCK_CALLS = {"get_index_stocks", "get_industry_stocks", "get_concept_stocks", "get_fundamentals"}
MEMBER_CALLS = {"get_index_stocks", "get_industry_stocks", "get_concept_stocks", "get_index_weights"}
# 当天收盘后才有的取数函数 -> 截止日期是第几个参数
EOD_CALLS = {"get_price": 2, "get_money_flow": 2, "get_billboard_list": 2, "get_mtss": 2, "get_valuation": 2}
SAFE_FIELDS = {"open", "high_limit", "low_limit", "paused", "pre_close", "factor"}  # 开盘后就知道的
TODAY_LIST_CALLS = {"stock_zh_a_spot_em", "stock_zh_a_spot", "stock_info_a_code_name", "index_stock_cons",
                    "index_stock_cons_csindex", "index_stock_cons_sina", "index_stock_cons_weight_csindex",
                    "stock_board_industry_cons_em", "stock_board_concept_cons_em", "get_stock_basics", "get_today_all"}
BAOSTOCK_INDEX = {"query_hs300_stocks", "query_zz500_stocks", "query_sz50_stocks"}
TUSHARE_FIN = {"income", "balancesheet", "cashflow", "fina_indicator", "income_vip", "balancesheet_vip",
               "cashflow_vip", "fina_indicator_vip"}


# ---------- 读代码的小工具 ----------
def call_name(node):
    f = node.func
    return f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else ""


def arg(node, name, pos=None):
    for k in node.keywords:
        if k.arg == name:
            return k.value
    return node.args[pos] if pos is not None and 0 <= pos < len(node.args) else None


def is_const(node, *values):
    return isinstance(node, ast.Constant) and any(node.value is v or (type(node.value) is type(v) and node.value == v)
                                                  for v in values)


def key_of(node):
    """变量、df['列']、df.列、df.loc[..., '列'] 统一成一个名字。"""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Subscript):
        s = node.slice
        s = getattr(s, "value", s) if type(s).__name__ == "Index" else s
        if isinstance(s, ast.Tuple) and s.elts:
            s = s.elts[-1]
        if isinstance(s, ast.Constant) and isinstance(s.value, str):
            return s.value
    return None


def words(node):
    """一段代码里出现的所有名字和短字符串。"""
    for n in ast.walk(node):
        if isinstance(n, ast.Name):
            yield n.id
        elif isinstance(n, ast.Attribute):
            yield n.attr
        elif isinstance(n, ast.arg):
            yield n.arg
        elif isinstance(n, ast.keyword) and n.arg:
            yield n.arg
        elif isinstance(n, ast.Constant) and isinstance(n.value, str) and len(n.value) < 30:
            yield n.value


def is_cost(word):
    return bool(COST_WORD.search(word)) and not NOT_COST.search(word)


class _Unwrap(ast.NodeTransformer):
    """Python 3.8 的下标多包了一层（Index、ExtSlice），拆成和新版本一样，规则才认得。"""

    def visit_Index(self, node):
        return self.visit(node.value)

    def visit_ExtSlice(self, node):
        return ast.Tuple([self.visit(x) for x in node.dims], ast.Load())


class Checkup:
    def __init__(self, source):
        self.lines = source.splitlines()
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            self.tree = ast.parse(source)
        if sys.version_info < (3, 9):
            self.tree = ast.fix_missing_locations(_Unwrap().visit(self.tree))
        self.found = {}
        self._small = None
        self.parent, self.nodes = {}, []
        for n in ast.walk(self.tree):
            self.nodes.append(n)
            for c in ast.iter_child_nodes(n):
                self.parent[c] = n
        self.calls = [n for n in self.nodes if isinstance(n, ast.Call)]
        self.names = {call_name(c) for c in self.calls}
        self.assigns = {}
        for n in self.nodes:
            if isinstance(n, ast.Assign):
                for t in n.targets:
                    if key_of(t):
                        self.assigns.setdefault(key_of(t), []).append(n)
        self.condition_keys = {key_of(n) for c in self.nodes if isinstance(c, ast.Compare) for n in ast.walk(c)}
        self.loose = None
        self.trades = None  # 「仓位 × 当天涨幅」出现的那一行：说明这份代码确实在算策略收益
        self.kind = self.detect_kind()

    def detect_kind(self):
        funcs = {n.name for n in self.nodes if isinstance(n, ast.FunctionDef)}
        if self.names & PLATFORM_CALLS and ("initialize" in funcs or len(self.names & PLATFORM_CALLS) >= 2):
            return "platform"
        mods = {(a.name if isinstance(n, ast.Import) else n.module or "").split(".")[0]
                for n in self.nodes if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names}
        for m in ("backtrader", "backtesting", "vectorbt"):
            if m in mods:
                return m
        return "script"

    def add(self, rule, level, node):
        line = getattr(node, "lineno", 0)
        old = self.found.get((rule, line))
        if old is None or LEVELS.index(level) < LEVELS.index(old):
            self.found[(rule, line)] = level

    def scope(self, node):
        while node in self.parent:
            node = self.parent[node]
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                return node
        return self.tree

    def statement(self, node):
        while not isinstance(node, ast.stmt) and node in self.parent:
            node = self.parent[node]
        return node

    def number(self, node, depth=0):
        """能确定的数字就返回，认不出返回 None。"""
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            return node.value
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            v = self.number(node.operand, depth)
            return -v if v is not None else None
        if isinstance(node, ast.BinOp) and depth < 5:  # 例如 3 // 10000，结果是 0
            a, b = self.number(node.left, depth + 1), self.number(node.right, depth + 1)
            if a is None or b is None:
                return None
            try:
                return {ast.Add: lambda: a + b, ast.Sub: lambda: a - b, ast.Mult: lambda: a * b, ast.Div: lambda: a / b,
                        ast.FloorDiv: lambda: a // b}.get(type(node.op), lambda: None)()
            except ZeroDivisionError:
                return None
        if isinstance(node, (ast.Name, ast.Attribute)) and depth < 5:
            made = self.assigns.get(key_of(node), [])
            if len(made) == 1 and isinstance(made[0].value, ast.BinOp):
                return self.number(made[0].value, depth + 1)
            vals = {a.value.value for a in self.assigns.get(key_of(node), []) if isinstance(a.value, ast.Constant)
                    and isinstance(a.value.value, (int, float))}
            if len(vals) == 1 and len(self.assigns[key_of(node)]) == 1:
                return vals.pop()
        return None

    def negative(self, node):
        if node is None:
            return False
        v = self.number(node)
        if v is not None:
            return v < 0
        return isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub)  # shift(-n)

    def day_of(self, node, depth=0):
        """日期参数指哪天：'today'=回测当天，'now'=电脑今天，'fixed'=写死的日期，None=别的。"""
        if node is None or depth > 4:
            return None
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return "fixed" if re.match(r"\d{4}-?\d\d?-?\d\d?", node.value) else None
        if isinstance(node, ast.Subscript) and key_of(node) and not isinstance(node.value, ast.Call):
            made = [v for n in self.nodes if isinstance(n, ast.Dict) for k, v in zip(n.keys, n.values) if is_const(k, key_of(node))]
            made += [k.value for c in self.calls if call_name(c) == "dict" for k in c.keywords if k.arg == key_of(node)]
            days = {self.day_of(v, depth + 1) for v in made}
            return days.pop() if len(days) == 1 else None
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id in ("g", "self", "cfg", "config"):
            days = {self.day_of(a.value, depth + 1) for a in self.assigns.get(node.attr, [])}
            return days.pop() if len(days) == 1 else None
        text = ast.dump(node)
        if "timedelta" in text or "previous_date" in text or any(
                isinstance(n, (ast.BinOp, ast.Subscript)) or (isinstance(n, ast.Call) and call_name(n) not in DATE_CALLS)
                for n in ast.walk(node)):
            return None
        if "current_dt" in text:
            return "today"
        for c in ast.walk(node):
            if isinstance(c, ast.Call) and call_name(c) in ("now", "today") and isinstance(c.func, ast.Attribute):
                return "now"
        names = [n for n in ast.walk(node) if isinstance(n, ast.Name)]
        for n in names:
            here = [a for a in self.assigns.get(n.id, []) if self.scope(a) is self.scope(node)] \
                or [a for a in self.assigns.get(n.id, []) if self.scope(a) is self.tree]
            days = {self.day_of(a.value, depth + 1) for a in here} or self.passed_in(n, depth)
            if len(days) == 1 and None not in days:
                return days.pop()
        return None

    def passed_in(self, name, depth):
        """日期是从函数参数传进来的：去看每个调用的地方传了什么。"""
        f = self.scope(name)
        if f is self.tree:
            return set()
        params = [a.arg for a in f.args.args]
        if name.id not in params:
            return set()
        i = params.index(name.id)
        sent = [arg(c, name.id, i - 1 if params[0] == "self" else i) for c in self.calls if call_name(c) == f.name]
        return {self.day_of(v, depth + 1) for v in sent}

    # ---------- 三类检查 ----------
    def run(self):
        self.check_shift()
        self.check_loop_peek()
        self.check_periods()
        self.check_survivors()
        if self.kind == "platform":
            self.check_platform()
        else:
            self.check_same_day()
            self.check_close_then_open()
            self.check_best_price()
            self.check_report_date()
            self.check_whole_sample()
            self.check_script_cost()
        self.check_lists()
        return sorted(((r, lv, ln) for (r, ln), lv in self.found.items()),
                      key=lambda x: (LEVELS.index(x[1]), GROUPS.index(RULES[x[0]][0]), x[2]))

    def check_shift(self):
        for c in self.calls:
            name = call_name(c)
            if name in ("shift", "diff", "pct_change") and isinstance(c.func, ast.Attribute):
                if self.negative(arg(c, "periods", 0)):
                    st = self.statement(c)
                    names = [key_of(t) or "" for t in st.targets] if isinstance(st, ast.Assign) else []
                    if isinstance(st, ast.Return):
                        names = [getattr(self.scope(c), "name", "")]
                    label = names and all(LABEL_WORD.search(n) for n in names)
                    decides = self.in_condition(c) or (
                        any(n in self.condition_keys for n in names) and any(PRICE_WORD.search(w) for w in words(c.func)))
                    self.add("F1", MUST if decides and not label else ASK, c)
            elif name == "rolling" and is_const(arg(c, "center"), True):
                self.add("F2", MUST, c)
            elif name in ("bfill", "backfill") and isinstance(c.func, ast.Attribute):
                self.add("F3", ASK, c)
            elif name in ("fillna", "reindex") and is_const(arg(c, "method"), "bfill", "backfill", "nearest"):
                self.add("F3", ASK, c)
            elif name == "interpolate" and isinstance(c.func, ast.Attribute) and key_of(c.func.value) not in ("np", "numpy", "interpolate"):
                self.add("F3", ASK, c)
            elif name == "merge_asof" and is_const(arg(c, "direction"), "forward", "nearest"):
                self.add("F3", ASK, c)
            elif name in ("savgol_filter", "filtfilt", "sosfiltfilt", "hpfilter", "seasonal_decompose", "argrelextrema",
                          "argrelmax", "argrelmin", "find_peaks", "gaussian_filter1d", "irfft", "ifft", "wavedec", "lowess", "gradient") \
                    or name == "convolve" and is_const(arg(c, "mode", 2), "same"):
                self.add("F2", ASK, c)  # 这些算法判断今天时，用到了今天以后的点

    def in_condition(self, node):
        """这一小段是不是在比大小、做判断。"""
        while node in self.parent and not isinstance(node, ast.stmt):
            up = self.parent[node]
            if isinstance(up, ast.Compare) or (isinstance(up, (ast.If, ast.IfExp, ast.While)) and node is up.test):
                return True
            node = up
        return False

    def check_loop_peek(self):
        if self.kind == "platform":  # 平台代码循环的多是已经过去的窗口
            return
        for loop in self.nodes:
            if not (isinstance(loop, ast.For) and isinstance(loop.target, ast.Name) and isinstance(loop.iter, ast.Call)
                    and call_name(loop.iter) == "range"):
                continue
            i = loop.target.id
            for test in (n.test for n in ast.walk(loop) if isinstance(n, (ast.If, ast.IfExp))):
                for s in ast.walk(test):
                    if isinstance(s, ast.Subscript) and not any(NOT_PRICE.search(w) for w in words(s.value)):
                        for b in ast.walk(s.slice):
                            if isinstance(b, ast.BinOp) and isinstance(b.op, ast.Add) and isinstance(b.left, ast.Name) \
                                    and b.left.id == i and (self.number(b.right) or 0) > 0:
                                self.add("F7", ASK, s)

    # 聚宽这类平台
    def run_times(self):
        """每个函数在几点运行：'pre'=收盘前，'post'=收盘后。沿调用关系往下传。"""
        when = {}
        funcs = {n.name: n for n in self.nodes if isinstance(n, ast.FunctionDef)}

        def mark(name, t):
            if name not in funcs or t in when.setdefault(name, set()):
                return
            when[name].add(t)
            for c in ast.walk(funcs[name]):
                if isinstance(c, ast.Call):
                    mark(call_name(c), t)
        for name in ("handle_data", "before_trading_start"):
            mark(name, "pre")
        mark("after_trading_end", "post")
        for c in self.calls:
            if call_name(c) in ("run_daily", "run_weekly", "run_monthly") and c.args:
                t = arg(c, "time", 1 if call_name(c) == "run_daily" else 2)
                t = t.value if isinstance(t, ast.Constant) else "open" if t is None else ""
                m = re.match(r"(\d{1,2}):(\d\d)", str(t))
                post = t == "after_close" or (m and int(m.group(1)) >= 15)
                if t:
                    mark(key_of(c.args[0]) or "", "post" if post else "pre")
        return when

    def check_platform(self):
        guard = any(call_name(c) == "set_option" and len(c.args) > 1 and is_const(c.args[0], "avoid_future_data")
                    and is_const(c.args[1], True) for c in self.calls)
        when = self.run_times()
        if not guard:
            self.add("F5", TIP, next((c for c in self.calls if call_name(c) == "set_option"), self.tree))
        for c in self.calls:
            name = call_name(c)
            if name in EOD_CALLS:
                end = arg(c, "end_date", EOD_CALLS[name])
                day = self.day_of(end)
                if self.after_today(end) and not guard:
                    self.add("F12", ASK, c)
                if day == "now":
                    self.add("F10", MUST if when else ASK, c)
                elif day == "fixed" and when and not guard and arg(c, "start_date", 1 if name == "get_price" else None) is not None:
                    self.add("F17", ASK, c)
                elif day == "today" and not guard and self.reads_close(c, name):
                    t = when.get(getattr(self.scope(c), "name", ""), set())
                    if "pre" in t:
                        self.add("F4", MUST, c)
                    elif not t:
                        self.add("F4", ASK, c)
            elif name == "get_fundamentals" and when and self.day_of(arg(c, "date", 1)) in ("fixed", "now"):
                self.add("S3", ASK, c)
            elif name == "get_fundamentals" and not guard and arg(c, "statDate") is not None:
                self.add("F6", ASK, c)
            elif name in MEMBER_CALLS | {"get_all_securities"}:
                d = arg(c, "date", 1)
                day = self.day_of(d)
                if day == "now":
                    self.add("S1", MUST if when else ASK, c)
                elif name == "get_all_securities":
                    if (d is None or is_const(d, None)) and self.about_stocks(c):
                        self.add("S2", TIP, c)
                    elif day == "fixed" and when and self.about_stocks(c):
                        self.add("S3", ASK, c)
                elif day == "fixed":
                    self.add("S3", ASK, c)
        self.platform_cost()

    def reads_close(self, c, name):
        if name != "get_price":
            return True
        freq = arg(c, "frequency", 3)
        if freq is not None and not is_const(freq, "daily", "1d", "d", "day"):
            return False
        f = arg(c, "fields", 4)
        if f is None or is_const(f, None):
            return True
        got = {n.value for n in ast.walk(f) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
        return not got or not got <= SAFE_FIELDS

    @staticmethod
    def about_stocks(c):
        t = arg(c, "types", 0)
        got = {n.value for n in ast.walk(t) if isinstance(n, ast.Constant)} if t is not None else set()
        return not got or "stock" in got

    def platform_cost(self):
        stocks = bool(self.names & STOCK_CALLS) or any(call_name(c) == "get_all_securities" and self.about_stocks(c)
                                                       for c in self.calls)
        has = False
        for c in self.calls:
            name = call_name(c)
            if name == "OrderCost":
                has = True
                fee = [self.number(arg(c, k)) for k in ("open_commission", "close_commission")]
                tax = max(self.number(arg(c, k)) or 0 for k in ("open_tax", "close_tax"))
                outer = self.parent.get(c)
                typ = arg(outer, "type", 1) if isinstance(outer, ast.Call) else None
                # 有人把佣金并进税率里填；货币基金本来就没有佣金
                if fee == [0, 0] and tax <= 0.001 and not is_const(typ, "mmf", "money_market_fund"):
                    self.add("C1", MUST, c)
                if stocks and self.number(arg(c, "close_tax")) == 0 and is_const(typ, "stock"):
                    self.add("C3", ASK, c)
            elif name in ("set_commission", "set_order_cost"):
                has = True
                for t in ast.walk(c):
                    if isinstance(t, ast.Call) and call_name(t) in ("PerTrade", "PerShare"):
                        rate = [self.number(v) for v in t.args[:2] + [k.value for k in t.keywords if k.arg != "min_cost"]]
                        if rate and all(v == 0 for v in rate):
                            self.add("C1", ASK, c)
            elif name in ("FixedSlippage", "PriceRelatedSlippage") and c.args and self.number(c.args[0]) == 0:
                self.add("C4", ASK, c)
        if not has:
            self.add("C6", TIP, self.tree)

    # 自己写的回测和常见回测库
    def check_script_cost(self):
        if self.kind == "backtrader":
            sets = [c for c in self.calls if call_name(c) in ("setcommission", "addcommissioninfo")]
            if not sets and any(call_name(c) == "Cerebro" for c in self.calls):
                self.add("C2", MUST, next(c for c in self.calls if call_name(c) == "Cerebro"))
            for c in sets:
                if self.number(arg(c, "commission", 0)) == 0:
                    self.add("C1", MUST, c)
            return
        entry = {"backtesting": (("Backtest",), "commission"),
                 "vectorbt": (("from_signals", "from_orders"), "fees")}.get(self.kind)
        if entry:
            for c in self.calls:
                if call_name(c) in entry[0] and not any(k.arg is None for k in c.keywords):
                    v = arg(c, entry[1])
                    if v is None:
                        self.add("C2", MUST, c)
                    elif self.number(v) == 0:
                        self.add("C1", MUST, c)
            return
        first = self.backtest_line()
        if first is None:
            return
        self.check_cost_flow()
        if any(r in ("C1", "C5", "C7", "C8", "C9") for r, _ in self.found):
            return
        defs, used = [], False
        for n in self.nodes:
            if isinstance(n, ast.Assign) and any(self.is_fee(key_of(t)) for t in n.targets) \
                    and self.number(n.value) is not None:
                defs.append(n)
            elif isinstance(n, (ast.Name, ast.Attribute, ast.Subscript)) and isinstance(n.ctx, ast.Load) \
                    and self.is_fee(key_of(n)) and not self.only_printed(n):
                used = True
            elif isinstance(n, ast.arg) and self.is_fee(n.arg):
                used = True
        if defs and all(self.number(d.value) == 0 for d in defs):
            self.add("C1", MUST, defs[0])
        elif defs and not used:
            self.add("C5", MUST if not self.small_rate() and len(self.small_numbers()) <= len({key_of(t) for d in defs for t in d.targets}) else ASK, defs[0])
        elif not used and not any(self.is_fee(w) for w in words(self.tree)) and not self.small_rate():
            sure = self.trades and self.trades is not self.loose and not self.tiny_anywhere()
            self.add("C2", MUST if sure else ASK, self.trades or first)

    def is_fee(self, word):
        """是不是手续费一类的名字。只叫 cost 的，可能是「买股票花了多少钱」，要看它怎么来的。"""
        if not word or not is_cost(word):
            return False
        if not re.fullmatch(r"(total_|buy_|sell_)?costs?", word, re.I) or word not in self.assigns:
            return True
        return any(re.search(r"fee|commission|comm|slip|tax|rate|佣金|税|费", w, re.I) or (n and 0 < n < 0.02)
                   for a in self.assigns[word] for x in ast.walk(a.value) for w, n in [(key_of(x) or "", self.number(x))])

    def only_printed(self, node):
        while node in self.parent and not isinstance(node, ast.stmt):
            node = self.parent[node]
            if isinstance(node, ast.Call) and call_name(node) in ("print", "info", "debug", "warning", "log"):
                return True
        return False

    def small_numbers(self):
        """名字 -> 像费率的小数。类的默认值、a, b = 1, 2、字典、函数默认值和调用参数都算。"""
        if self._small is None:
            pairs = []
            for n in self.nodes:
                if isinstance(n, ast.Assign):
                    for t in n.targets:
                        if isinstance(t, ast.Tuple) and isinstance(n.value, ast.Tuple) and len(t.elts) == len(n.value.elts):
                            pairs += zip(map(key_of, t.elts), n.value.elts)
                        else:
                            pairs.append((key_of(t), n.value))
                elif isinstance(n, ast.AnnAssign) and n.value is not None:
                    pairs.append((key_of(n.target), n.value))
                elif isinstance(n, ast.FunctionDef):
                    names = [x.arg for x in n.args.args]
                    pairs += zip(names[len(names) - len(n.args.defaults):], n.args.defaults)
                    pairs += [(x.arg, d) for x, d in zip(n.args.kwonlyargs, n.args.kw_defaults) if d is not None]
                elif isinstance(n, ast.keyword) and n.arg:
                    pairs.append((n.arg, n.value))
                elif isinstance(n, ast.Dict):
                    pairs += [(k.value, v) for k, v in zip(n.keys, n.values) if isinstance(k, ast.Constant)]
            self._small = {k: v for k, v in ((k, self.number(v)) for k, v in pairs if k) if v is not None and 0 < v < 0.01}
        return self._small

    def small_rate(self):
        """有没有拿一个很小的比例去乘：多半是手续费，只是名字认不出。"""
        small = self.small_numbers()
        for n in self.nodes:
            if isinstance(n, (ast.BinOp, ast.AugAssign)) and isinstance(n.op, ast.Mult):
                for x in (n.left, n.right) if isinstance(n, ast.BinOp) else (n.value,):
                    v = self.number(x)
                    if v is not None and (0 < v < 0.01 or 0.99 < v < 1 or 1 < v < 1.01) or any(
                            key_of(y) in small for y in ast.walk(x)):
                        return True
        return False

    def tiny_anywhere(self):
        """代码里有没有像费率的小数。有的话，就不敢说「确定没扣」。"""
        made_up = {id(x) for c in self.calls if call_name(c) in ("normal", "uniform", "lognormal", "standard_t", "gauss") for x in ast.walk(c)}
        return bool(self.small_numbers()) or any(
            id(n) not in made_up and isinstance(n, ast.Constant) and isinstance(n.value, float) and (0 < n.value < 0.01 or 0.99 < n.value < 1 or 1 < n.value < 1.01)
            for n in self.nodes) or any(re.search(r"bp|万分|千分|费率", w, re.I) for w in words(self.tree))

    def check_cost_flow(self):
        """手续费写了，但没有真正生效的几种写法。"""
        loads = {}
        for n in self.nodes:
            if isinstance(n, (ast.Name, ast.Attribute, ast.Subscript)) and isinstance(n.ctx, ast.Load) and key_of(n):
                loads.setdefault(key_of(n), []).append(n)
            elif isinstance(n, ast.Constant) and isinstance(n.value, str) and not isinstance(self.parent.get(n), ast.Subscript):
                loads.setdefault(n.value, []).append(n)
        for f in self.nodes:
            if not isinstance(f, ast.FunctionDef):
                continue
            owner = self.parent.get(f)
            called = owner.name if f.name == "__init__" and isinstance(owner, ast.ClassDef) else f.name
            sent = [c for c in self.calls if call_name(c) == called]
            names = [a.arg for a in f.args.args]
            skip = 1 if names[:1] in (["self"], ["cls"]) else 0
            pairs = list(zip(names[len(names) - len(f.args.defaults):], f.args.defaults)) if f.args.defaults else []
            pairs += [(a.arg, d) for a, d in zip(f.args.kwonlyargs, f.args.kw_defaults) if d is not None]
            for name, default in pairs:
                off = is_const(default, False, 0, 0.0) or self.number(default) == 0
                if off and is_cost(name) and sent and not any(
                        any(k.arg in (name, None) for k in c.keywords) or any(isinstance(x, ast.Starred) for x in c.args)
                        or (name in names and len(c.args) > names.index(name) - skip) for c in sent):
                    self.add("C7", ASK, f)
            if is_cost(f.name) and not sent and f.name not in loads:
                self.add("C5", ASK, f)
        for name, made in self.assigns.items():
            if not self.is_fee(name) or not any(self.number(a.value) is None and isinstance(a.value, (ast.BinOp, ast.Call)) for a in made):
                continue

            def idle(n):
                st = self.statement(n)
                if self.only_printed(n) or (isinstance(st, ast.AugAssign) and is_cost(key_of(st.target) or "")):
                    return True
                up = n
                while up is not st:  # 记下来的是「收益 - 手续费」，就算用到了
                    up = self.parent[up]
                    if isinstance(up, ast.BinOp):
                        return False
                return isinstance(st, ast.Expr) and isinstance(st.value, ast.Call) and call_name(st.value) in ("append", "print")
            uses = loads.get(name, [])
            if all(isinstance(t, ast.Name) for a in made for t in a.targets):
                uses = [n for n in uses if not isinstance(n, ast.Constant)]  # 表头里写个 'fee' 不算用到
            if all(idle(n) for n in uses):
                self.add("C5", ASK, made[0])
        for c in self.calls:
            for k in c.keywords:
                if k.arg and is_cost(k.arg) and (is_const(k.value, 0, 0.0, False)) and call_name(c) not in ("dict", "OrderCost"):
                    self.add("C7", ASK, c)
            if call_name(c) == "diff" and isinstance(c.func, ast.Attribute):
                base = c.func.value
                made = [base] + [a.value for a in self.assigns.get(key_of(base), []) if key_of(base)]
                if any(isinstance(b, ast.Call) and call_name(b) == "sum" and is_const(arg(b, "axis", 0), 1, "columns") for b in made):
                    self.add("C9", ASK, c)
        for n in self.nodes:
            if isinstance(n, ast.Assign) and isinstance(n.value, ast.BinOp) and isinstance(n.value.op, ast.Sub) \
                    and any(self.is_fee(w) for w in words(n.value.right)):
                k = key_of(n.targets[0])
                if k and all(self.only_printed(x) and not any(isinstance(y, ast.Call) and call_name(y) in ("cumprod", "cumsum", "prod", "sum")
                                                              for y in ast.walk(self.statement(x))) for x in loads.get(k, [])):
                    self.add("C8", ASK, n)
        # 配置里写了费率，除了打印没有地方读它
        rates = [(k, k.value) for n in self.nodes if isinstance(n, ast.Dict) for k, v in zip(n.keys, n.values)
                 if isinstance(k, ast.Constant) and isinstance(k.value, str) and self.number(v) is not None]
        rates += [(k, k.arg) for c in self.calls if call_name(c) == "dict" for k in c.keywords if k.arg and self.number(k.value) is not None]
        rates = [(k, w) for k, w in rates if is_cost(w) and re.search(r"fee|comm|slip|tax|rate|佣金|税|费", w, re.I)]
        if rates and not any(k.arg is None for c in self.calls for k in c.keywords):
            keys = {id(k) for k, _ in rates}
            used = any((isinstance(n, (ast.Name, ast.Attribute, ast.Subscript)) and isinstance(n.ctx, ast.Load) and is_cost(key_of(n) or "")
                        or isinstance(n, ast.Constant) and isinstance(n.value, str) and is_cost(n.value) and id(n) not in keys
                        and not isinstance(self.parent.get(n), ast.Subscript) and len(n.value) < 30)
                       and not self.only_printed(n) for n in self.nodes)
            if not used and not self.small_rate():
                self.add("C5", ASK, rates[0][0] if hasattr(rates[0][0], "lineno") else rates[0][0].value)
        funcs = {n.name: n for n in self.nodes if isinstance(n, ast.FunctionDef)}
        for st in self.nodes:  # 扣费的函数把结果返回了，调用的地方没有接
            f = funcs.get(call_name(st.value)) if isinstance(st, ast.Expr) and isinstance(st.value, ast.Call) else None
            if f and any(self.is_fee(w) for w in words(f)) and any(isinstance(x, ast.Return) and x.value is not None
                                                                   and not is_const(x.value, None, True, False) for x in ast.walk(f)):
                mine = {a.arg for a in f.args.args}
                copied = {key_of(t) for x in ast.walk(f) if isinstance(x, ast.Assign) for t in x.targets if isinstance(t, ast.Name)}
                keeps = any(isinstance(x, (ast.Subscript, ast.Attribute)) and isinstance(x.ctx, ast.Store) and any(
                    isinstance(y, ast.Name) and y.id in mine - copied for y in ast.walk(x)) for x in ast.walk(f))
                acts = {call_name(x) for x in ast.walk(f) if isinstance(x, ast.Call)}
                if not keeps and not any(isinstance(x, (ast.Global, ast.Nonlocal)) for x in ast.walk(f)) \
                        and not acts & {"append", "extend", "update", "print", "to_csv", "savefig", "plot", "show", "info"}:
                    self.add("C8", ASK, st)
        for c in self.calls:  # 先横着加起来再取绝对值：一买一卖抵消了
            if call_name(c) in ("abs", "absolute", "fabs"):
                inner = c.args[0] if c.args else getattr(c.func, "value", None)
                if isinstance(inner, ast.Call) and call_name(inner) == "sum" and any(
                        isinstance(x, ast.Call) and call_name(x) in ("diff", "sub", "subtract") for x in ast.walk(inner)):
                    self.add("C9", ASK, c)
        small = self.small_numbers()
        for n in self.nodes:  # 已经是小数，又除以一万
            if not (isinstance(n, ast.BinOp) and (isinstance(n.op, ast.Div) and self.number(n.right) in (100, 1000, 10000)
                                                  or isinstance(n.op, ast.Mult) and self.number(n.right) in (0.0001, 0.001, 0.01))):
                continue
            if self.number(n.right) == 100 and call_name(self.parent[n]) in ("int", "floor", "round") if isinstance(self.parent[n], ast.Call) else False:
                continue  # 按手取整
            parts, todo = [], [n.left]
            while todo:  # 只看连着乘的那几项；(1 + 费率) 这种不算
                x = todo.pop()
                if isinstance(x, ast.BinOp) and isinstance(x.op, ast.Mult):
                    todo += [x.left, x.right]
                elif isinstance(x, ast.BinOp) and isinstance(x.op, ast.Add) and all(is_cost(key_of(y) or "") for y in (x.left, x.right)):
                    todo += [x.left, x.right]
                else:
                    parts.append(x)
            for x in parts:
                k = key_of(x)
                if not k or not (is_cost(k) or re.search(r"rate|bp|费", k, re.I)):
                    continue
                f, sent = self.scope(x), []
                if isinstance(x, ast.Name) and isinstance(f, ast.FunctionDef) and k in [a.arg for a in f.args.args]:
                    sent = self.sent_to(f, k)
                    for _ in range(3):  # 参数一层层传进来
                        sent += [y for v in list(sent) if isinstance(v, ast.Name) and isinstance(self.scope(v), ast.FunctionDef)
                                 for y in self.sent_to(self.scope(v), v.id) if y not in sent]
                if (k in small and not sent) or any(is_cost(key_of(y) or "") and key_of(y) in small or 0 < (self.number(y) or 0) < 0.01
                                                    for v in sent for y in ast.walk(v)):
                    self.add("C10", ASK, n)

    def sent_to(self, f, name):
        """函数的这个参数，调用的地方都传了什么。"""
        names = [a.arg for a in f.args.args]
        if name not in names:
            return []
        i = names.index(name) - (names[:1] in (["self"], ["cls"]))
        return [v for v in (arg(c, name, i) for c in self.calls if call_name(c) == f.name) if v is not None]

    def is_backtest(self):
        return self.kind != "script" or self.trades is not None or self.backtest_line() is not None

    def backtest_line(self):
        """这份代码有没有在算策略收益；返回那一行。"""
        for c in self.calls:
            if call_name(c) in ("cumprod", "cumsum", "prod") and any(
                    re.search(r"ret|pnl|profit|收益|盈亏|nav|equity|^net$|(^|_)port(_|$)|strategy", w, re.I) for w in words(self.statement(c))):
                return c
        self.loose = None
        for n in self.nodes:  # 一根一根循环，边走边加减现金
            if isinstance(n, (ast.For, ast.While)):
                for m in ast.walk(n):
                    t = m.targets[0] if isinstance(m, ast.Assign) else m.target if isinstance(m, ast.AugAssign) else None
                    if t is not None and re.search(r"^(cash|capital|balance|资金|现金)$", key_of(t) or "", re.I):
                        self.trades = self.trades or m
                        return m
        plus, minus = {}, {}
        for m in self.nodes:  # 名字认不出，但同一个数又加又减「价格 × 数量」，就是现金
            if isinstance(m, ast.Assign) and isinstance(m.value, ast.BinOp) and key_of(m.targets[0]) == key_of(m.value.left):
                op, right, t = m.value.op, m.value.right, m.targets[0]
            elif isinstance(m, ast.AugAssign):
                op, right, t = m.op, m.value, m.target
            else:
                continue
            if re.fullmatch(r"cash|money|balance|资金|现金", key_of(t) or "", re.I) and isinstance(op, (ast.Add, ast.Sub)):
                (plus if isinstance(op, ast.Add) else minus)[key_of(t)] = m
            elif key_of(t) and any(isinstance(x, ast.BinOp) and isinstance(x.op, ast.Mult) for x in ast.walk(right)) and any(
                    PRICE_WORD.search(w) for w in words(right)):
                (plus if isinstance(op, ast.Add) else minus if isinstance(op, ast.Sub) else {})[key_of(t)] = m
        for m in self.nodes:  # nav *= 1 + r，nav.append(nav[-1] * (1 + r))
            if isinstance(m, ast.BinOp) and isinstance(m.op, ast.Mult) or isinstance(m, ast.AugAssign) and isinstance(m.op, ast.Mult):
                a, b = (m.left, m.right) if isinstance(m, ast.BinOp) else (m.target, m.value)
                a = a.value if isinstance(a, ast.Subscript) and self.number(a.slice) == -1 else a
                if re.search(r"^(nav|equity|value|net|capital|净值|资金)", key_of(a) or "", re.I) and isinstance(b, ast.BinOp) \
                        and isinstance(b.op, ast.Add) and is_const(b.left, 1, 1.0):
                    self.trades = self.trades or m
                    self.loose = m
                    return m
        both = [minus[k] for k in minus if k in plus]
        if both:
            self.trades = self.trades or both[0]
            self.loose = both[0]
            return both[0]
        return None

    def check_same_day(self):
        """顺着代码往下走，记住哪些是当天涨幅、哪些是当天才算得出的信号；跨函数时跟着参数和返回值走。"""
        params, returns = {}, {}
        for last in (False, False, True):
            params, returns = self.walk_same_day(params, returns, last)

    def walk_same_day(self, params, returns, report):
        NO = (False, False, False)  # (是当天涨幅, 是没挪过的信号, 隔着函数得来的)
        state, moved, derived = {}, set(), set()
        for k, (got, mv) in params.items():
            state[k] = got
            if mv:
                moved.add(k)
        funcs = {n.name: n for n in self.nodes if isinstance(n, ast.FunctionDef)}
        sent, back = {}, {}

        def where(node):
            """变量分函数记，表格的列不分。"""
            k = key_of(node)
            if k is None or not isinstance(node, ast.Name):
                return k if k is None else ("列", k)
            here = (self.scope(node), k)
            return here if here in state or here in derived or self.scope(node) is self.tree or self.is_local(node) else (self.tree, k)

        def lagged(node):
            return isinstance(node, ast.Call) and call_name(node) == "shift"

        def look(node):
            if lagged(node):
                return NO
            k = where(node)
            if k in state:
                return state[k]
            if isinstance(node, ast.Call):
                n = call_name(node)
                base = node.func.value if isinstance(node.func, ast.Attribute) else None
                if n in returns and n in funcs:
                    return returns[n][0]
                if n == "pct_change":
                    p = arg(node, "periods", 0)
                    return (p is None or self.number(p) == 1, False, False)
                if n == "log" and node.args and daily_ratio(node.args[0]):
                    return True, False, False
                if n in ("where", "sign", "select"):
                    b = look(base) if base is not None else NO
                    return False, any(fresh(a) for a in node.args) or b[1], b[2]
                if n in ("fillna", "dropna", "copy", "astype", "ffill", "replace", "Series", "clip", "map", "div", "reindex", "loc"):
                    got = [look(x) for x in ([base] if base is not None else []) + node.args[:1]]
                    return any(g[0] for g in got), any(g[1] for g in got), any(g[2] for g in got)
                return NO
            if isinstance(node, ast.Compare):
                return False, fresh(node), False
            if isinstance(node, ast.BinOp):
                if isinstance(node.op, ast.Sub) and is_const(node.right, 1, 1.0) and daily_ratio(node.left):
                    return True, False, False
                a, b = look(node.left), look(node.right)
                return False, a[1] or b[1], a[2] or b[2]
            if isinstance(node, ast.UnaryOp):
                return look(node.operand)
            if isinstance(node, ast.Subscript):
                return look(node.value)
            return NO

        def daily_ratio(node):
            return isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div) and lagged(node.right) \
                and not self.negative(arg(node.right, "periods", 0)) and self.number(
                    arg(node.right, "periods", 0) or ast.Constant(value=1)) == 1

        def fresh(node):
            """里面有没有用到没挪过的当天数据。"""
            if lagged(node):
                return False
            if isinstance(node, ast.Call):
                n = call_name(node)
                if n in returns and n in funcs:
                    return returns[n][0][1] and not returns[n][1]
                if n.startswith("read_") or n in ("len", "range", "isin"):
                    return False
                base = [node.func.value] if isinstance(node.func, ast.Attribute) else []
                return any(fresh(x) for x in base + node.args)
            k = where(node)
            if k is not None:
                if k in state:
                    return state[k][:2] != (False, False) or k not in moved
                name = k[1]
                if re.search(r"prev|last|yest|lag|昨|前一", name, re.I):
                    return False
                return bool(re.search(r"close|high|low|vol|price|ma\d*$|rsi|macd|收盘|最高|最低|均线|成交", name, re.I)) \
                    or k in derived
            return any(fresh(c) for c in ast.iter_child_nodes(node))

        def shifted(node):
            return self.only_shifted(node) or where(node) in moved or (
                isinstance(node, ast.Call) and call_name(node) in returns and returns[call_name(node)][1])

        stmts = sorted((n for n in self.nodes if isinstance(n, (ast.Assign, ast.AugAssign, ast.Expr, ast.Return))),
                       key=lambda n: (n.lineno, n.col_offset))
        for st in stmts:
            value = st.value
            if value is None:
                continue
            for m in ast.walk(value):
                pair = None
                if isinstance(m, ast.BinOp) and isinstance(m.op, ast.Mult):
                    pair = look(m.left), look(m.right)
                elif isinstance(m, ast.Call) and call_name(m) in ("mul", "multiply") and m.args:
                    other = m.func.value if len(m.args) == 1 and isinstance(m.func, ast.Attribute) else m.args[-1]
                    pair = look(m.args[0]), look(other)
                if isinstance(m, ast.Call) and call_name(m) in funcs:
                    names = [a.arg for a in funcs[call_name(m)].args.args]
                    names = names[1:] if names[:1] in (["self"], ["cls"]) else names
                    for name, v in list(zip(names, m.args)) + [(k.arg, k.value) for k in m.keywords if k.arg]:
                        g = look(v)
                        sent.setdefault((funcs[call_name(m)], name), []).append(((g[0], g[1], True), shifted(v)))
                if not report or not pair:
                    continue
                if self.trades is None and pair[0][0] != pair[1][0] and not any(
                        isinstance(x, ast.Constant) for x in ast.iter_child_nodes(m)):
                    self.trades = m
                if (pair[0][0] and pair[1][1]) or (pair[1][0] and pair[0][1]):
                    sure = not (pair[0][2] or pair[1][2])
                    self.add("F8", MUST if sure else ASK, m)
            if isinstance(st, ast.Return):
                f = self.scope(st)
                if isinstance(f, ast.FunctionDef):
                    g = look(value)
                    back.setdefault(f.name, []).append(((g[0], g[1], True), shifted(value)))
            if isinstance(st, ast.Assign):
                for t in st.targets:
                    k = key_of(t)
                    if not k:
                        continue
                    k = (self.scope(t), k) if isinstance(t, ast.Name) else ("列", k)
                    got, mv, new = look(value), shifted(value), fresh(value)
                    if isinstance(t, ast.Subscript) and isinstance(t.value, ast.Attribute) and t.value.attr == "loc":
                        old = state.get(k, NO)   # df.loc[条件, '列'] = 1
                        got = (old[0], old[1] or fresh(t.slice), old[2])
                    (moved.add if mv else moved.discard)(k)
                    if mv:
                        got = NO
                    if got[:2] == (False, False) and not mv and new:
                        derived.add(k)
                    if got[:2] != (False, False) or mv:
                        state[k] = got
                    else:
                        state.pop(k, None)

        def agree(rows):  # 每个调用的地方都一样才算数；有一处挪过就当挪过
            mv = any(r[1] for r in rows)
            same = all(r[0] == rows[0][0] for r in rows)
            return (NO if mv or not same else rows[0][0]), mv
        return ({k: agree(v) for k, v in sent.items() if any(r[1] or r[0][:2] != (False, False) for r in v)},
                {k: agree(v) for k, v in back.items()})

    def is_local(self, node):
        f = self.scope(node)
        return isinstance(f, ast.FunctionDef) and (node.id in {a.arg for a in f.args.args} or any(
            self.scope(a) is f for a in self.assigns.get(node.id, [])))

    @staticmethod
    def only_shifted(node):
        while isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if node.func.attr == "shift":
                return True
            node = node.func.value
        return False

    def after_today(self, node, depth=0):
        """截止日期是不是算到了今天以后：今天加几天，或者当月月底。"""
        if node is None or depth > 3:
            return False
        for n in ast.walk(node):
            if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add) and "current_dt" in ast.dump(n.left) and any(
                    call_name(x) == "timedelta" and not any(self.negative(v) for v in x.args + [k.value for k in x.keywords])
                    for x in ast.walk(n.right) if isinstance(x, ast.Call)):
                return True
            if isinstance(n, ast.Call) and call_name(n) in ("monthrange", "MonthEnd", "BMonthEnd", "YearEnd"):
                return True
            if isinstance(n, ast.Name):
                for a in self.assigns.get(n.id, []):
                    if self.scope(a) is self.scope(node) and self.after_today(a.value, depth + 1):
                        return True
                for a in self.nodes:  # begin, end = 某函数(...)
                    if isinstance(a, ast.Assign) and isinstance(a.targets[0], ast.Tuple) and self.scope(a) is self.scope(node) \
                            and n.id in {key_of(t) for t in a.targets[0].elts} and isinstance(a.value, ast.Call):
                        f = next((x for x in self.nodes if isinstance(x, ast.FunctionDef) and x.name == call_name(a.value)), None)
                        if f and any(isinstance(x, ast.Call) and call_name(x) in ("monthrange", "MonthEnd", "BMonthEnd")
                                     for x in ast.walk(f)):
                            return True
        return False

    def check_periods(self):
        """周线月线标错日期、整段的数填回每天、用了回测结束日。"""
        for c in self.calls:
            name = call_name(c)
            if name == "resample" and is_const(arg(c, "label"), "left") and re.match(
                    r"\d*(W|M|Q|A|Y|BM|ME|QE|YE)", str(getattr(arg(c, "rule", 0), "value", ""))):
                self.add("F11", ASK, c)
            elif name == "transform" and isinstance(c.func, ast.Attribute) and isinstance(c.func.value, (ast.Call, ast.Subscript)):
                by = " ".join(words(c.func.value))
                how = arg(c, "func", 0)
                if "groupby" in by and re.search(r"year|month|week|quarter|to_period|年|月|周", by) \
                        and is_const(how, "last", "max", "min", "mean", "std", "sum", "median"):
                    self.add("F15", ASK, c)
            elif name == "resample" and re.match(r"\d*(MS|BMS|QS|BQS|AS|YS)$", str(getattr(arg(c, "rule", 0), "value", ""))) \
                    and call_name(self.parent.get(self.parent.get(c), c) if isinstance(self.parent.get(self.parent.get(c)), ast.Call) else c) in ("last", "max", "min", "mean", "ohlc", "agg"):
                if not self.only_printed(c) and not re.search(r"nav|equity|net|ret|净值|收益", key_of(c.func.value) or "", re.I):
                    self.add("F11", ASK, c)
            elif name in ("map", "merge") and self.kind != "platform" and c.args:
                by = " ".join(w for x in ([c.func.value] if name == "map" and isinstance(c.func, ast.Attribute) else [k.value for k in c.keywords if k.arg in ("on", "left_on", "right_on")])
                              for y in [x] + [a.value for z in ast.walk(x) for a in self.assigns.get(key_of(z), []) if isinstance(z, (ast.Name, ast.Subscript))]
                              for w in words(y))
                table = c.args[0] if name == "map" else c.args[-1]
                if re.search(r"to_period|month|week|quarter|\bym\b|年月|月份|%Y-?%m\b", by, re.I) and not isinstance(table, (ast.Lambda, ast.Dict)):
                    src = self.origins(table)
                    late = any(isinstance(x, ast.Call) and call_name(x) in ("last", "max", "min", "mean", "agg", "tail", "sum") for y in src for x in ast.walk(y)) \
                        and any(isinstance(x, ast.Call) and call_name(x) in ("groupby", "resample") for y in src for x in ast.walk(y))
                    if late and not any(self.clean_shift(x) for y in src for x in ast.walk(y)):
                        self.add("F18", ASK, c)
        ends = [n for n in self.nodes if isinstance(n, ast.Attribute) and n.attr == "end_date"
                and isinstance(n.value, (ast.Attribute, ast.Name))
                and (key_of(n.value) == "run_params" or any("run_params" in ast.dump(a.value) for a in self.assigns.get(key_of(n.value), [])))]
        alive = self.names & MEMBER_CALLS or "get_security_info" in self.names
        for n in ends:
            if self.only_printed(n) or any(isinstance(x, ast.Call) and call_name(x) in ("get_trade_days", "get_all_trade_days")
                                           for x in ast.walk(self.statement(n))):  # 交易日历早就公布了
                continue
            st, passes = self.statement(n), False
            name = key_of(st.targets[0]) if isinstance(st, ast.Assign) else None
            around = [st] + ([self.statement(x) for x in self.nodes if name and key_of(x) == name
                              and isinstance(getattr(x, "ctx", None), ast.Load)])
            passes = any(call_name(x) in MEMBER_CALLS | {"get_security_info", "get_all_securities"}
                         for a in around for x in ast.walk(a) if isinstance(x, ast.Call))
            self.add("S8" if alive and passes else "F13", ASK, n)

    def origins(self, node, depth=0):
        """这个变量是哪几句算出来的，跨函数往回找。"""
        out = [node]
        if depth > 4:
            return out
        for x in ast.walk(node):
            if isinstance(x, ast.Name) and isinstance(x.ctx, ast.Load):
                f = self.scope(x)
                for a in self.assigns.get(x.id, []):
                    if self.scope(a) is f and x not in ast.walk(a):
                        out += self.origins(a.value, depth + 1)
                if isinstance(f, ast.FunctionDef) and x.id in {a.arg for a in f.args.args}:
                    for v in self.sent_to(f, x.id):
                        out += self.origins(v, depth + 1)
            elif isinstance(x, ast.Call):
                out += [n for n in self.nodes if isinstance(n, ast.FunctionDef) and n.name == call_name(x)]
        return out

    def clean_shift(self, node):
        """整列往后挪；m / m.shift(3) 这种算涨幅的不算。"""
        if not (isinstance(node, ast.Call) and call_name(node) == "shift" and not self.negative(arg(node, "periods", 0))):
            return False
        while node in self.parent and not isinstance(node, ast.stmt):
            node = self.parent[node]
            if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Div, ast.Sub)):
                return False
        return True

    def path_words(self, node, depth=0):
        """文件名里的字，变量和参数一层层找回去。"""
        out = [x.value for x in ast.walk(node) if isinstance(x, ast.Constant) and isinstance(x.value, str)]
        if depth < 4:
            for x in ast.walk(node):
                if isinstance(x, (ast.Name, ast.Attribute)):
                    out += [w for a in self.assigns.get(key_of(x), []) if not isinstance(a.value, (ast.Dict, ast.List)) and x not in ast.walk(a)
                            for w in self.path_words(a.value, depth + 1)]
                    f = self.scope(x)
                    if isinstance(x, ast.Name) and isinstance(f, ast.FunctionDef):
                        out += [w for v in self.sent_to(f, x.id) for w in self.path_words(v, depth + 1)]
        return out

    def check_survivors(self):
        """只留现在还在的：没有退市日、没有剔除日、状态是上市、最后一天还有价格。"""
        gone = re.compile(r"delist|out_date|end_date|remove|exit_date|退市|剔除|调出|移除", re.I)
        for n in self.nodes:
            if isinstance(n, ast.Call) and call_name(n) in ("isna", "isnull") and isinstance(n.func, ast.Attribute) \
                    and gone.search(key_of(n.func.value) or ""):
                up, either = n, False
                while up in self.parent and not isinstance(up, ast.stmt):
                    up = self.parent[up]
                    either = either or (isinstance(up, ast.BinOp) and isinstance(up.op, ast.BitOr)) or (
                        isinstance(up, ast.UnaryOp)) or (isinstance(up, ast.Call) and call_name(up) in ("where", "sum", "any", "all"))
                st = self.statement(n)
                stored = isinstance(st, ast.Assign) and st.value is n
                if not either and not stored:
                    self.add("S6", ASK, n)
            elif isinstance(n, ast.Compare) and len(n.ops) == 1:
                sides = [n.left, n.comparators[0]]
                text = " ".join(w for x in sides for w in words(x))
                nums = {x.value for y in sides for x in ast.walk(y) if isinstance(x, ast.Constant)}
                empty = isinstance(n.ops[0], (ast.Eq, ast.Is)) and is_const(sides[1], "", None) and isinstance(sides[0], (ast.Subscript, ast.Attribute))
                late = isinstance(n.ops[0], (ast.Gt, ast.GtE)) and self.day_of(sides[1]) in ("fixed", "now") and re.search(r"delist|退市|out_date|end_date", key_of(sides[0]) or "")
                if gone.search(key_of(sides[0]) or "") and (empty or late) and not self.either_way(n):
                    self.add("S6" if empty else "S8", ASK, n)
                elif self.kind != "platform" and isinstance(n.ops[0], (ast.Eq, ast.GtE)) and any(
                        isinstance(x, ast.Call) and call_name(x) in ("size", "nunique", "value_counts") for x in ast.walk(n.left)) and any(
                        isinstance(x, ast.Call) and call_name(x) in ("max", "len", "nunique") for x in ast.walk(n.comparators[0])):
                    self.add("S5", ASK, n)
                elif gone.search(text) and isinstance(n.ops[0], (ast.Eq, ast.Gt, ast.GtE)) and (
                        2200 in nums or any(isinstance(v, str) and re.match(r"(2200|2099|2999|9999)", v) for v in nums)):
                    self.add("S6", ASK, n)
                elif isinstance(n.ops[0], ast.Eq) and re.search(r"list_status|status|上市状态|状态", text) and nums & {"L", "上市", "正常上市", "在市"}:
                    self.add("S6", ASK, n)
                elif self.kind != "platform" and isinstance(n.ops[0], (ast.Eq, ast.GtE)) and any(
                        isinstance(x, ast.Call) and call_name(x) in ("count", "sum") for x in ast.walk(n.left)) and any(
                        (isinstance(x, ast.Call) and call_name(x) == "len") or key_of(x) == "shape" for x in ast.walk(n.comparators[0])):
                    self.add("S5", ASK, n)
                elif self.kind != "platform" and self.covers_end(sides):
                    self.add("S5", ASK, n)
            if self.kind != "platform" and isinstance(n, ast.Call) and call_name(n) in ("notna", "notnull") \
                    and isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Subscript) \
                    and key_of(n.func.value.value) in ("iloc", "loc") and self.number(n.func.value.slice) == -1:
                self.add("S5", ASK, n)
            if isinstance(n, ast.Call) and call_name(n) in ("isna", "isnull") and n.args and gone.search(key_of(n.args[0]) or "") \
                    and not self.either_way(n):
                self.add("S6", ASK, n)
            if self.kind != "platform" and isinstance(n, ast.Call) and call_name(n) == "filter" and isinstance(n.func, ast.Attribute) \
                    and isinstance(n.func.value, ast.Call) and call_name(n.func.value) == "groupby" and n.args and isinstance(n.args[0], ast.Lambda) \
                    and isinstance(n.args[0].body, ast.Compare) and isinstance(n.args[0].body.ops[0], (ast.Eq, ast.GtE)) \
                    and any(isinstance(x, ast.Call) and call_name(x) == "len" for x in ast.walk(n.args[0].body.left)):
                self.add("S5", ASK, n)
            if self.kind != "platform" and isinstance(n, ast.Call) and call_name(n) == "all" and isinstance(n.func, ast.Attribute) \
                    and isinstance(n.func.value, ast.Call) and call_name(n.func.value) in ("notna", "notnull") \
                    and not is_const(arg(n, "axis", 0), 1, "columns"):
                self.add("S5", ASK, n)
            if self.kind != "platform" and isinstance(n, ast.Call) and (call_name(n) in ("open", "loadtxt", "load") or call_name(n).startswith("read_")) and n.args:
                path = " ".join(self.path_words(n.args[0]))
                if re.search(r"latest|current|today|_now|最新|当前|现在|目前", path, re.I) and self.is_pool_path(path):
                    self.add("S7", ASK, n)
                elif self.is_pool_path(path):
                    around = set(words(self.scope(n) if self.scope(n) is not self.tree else self.statement(n)))
                    if around & {"tolist", "to_list", "list", "splitlines", "readlines", "unique", "set"} and not any(
                            re.search(r"date|日期|day|纳入|剔除|month|year", w, re.I) for w in around):
                        self.add("S7", ASK, n)

    @staticmethod
    def is_pool_path(path):
        return bool(re.search(r"cons|member|成分|hs300|zz\d+|csi|sz50|pool|universe|stock_?list|codes|symbols|tickers|股票池|名单|自选", path, re.I))

    def either_way(self, node):
        """「没退市，或者退市日晚于当天」这种写法是对的。"""
        while node in self.parent and not isinstance(node, ast.stmt):
            node = self.parent[node]
            if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr) or isinstance(node, ast.BoolOp) and isinstance(node.op, ast.Or) \
                    or isinstance(node, ast.IfExp):
                return True
        return False

    def covers_end(self, sides):
        """把数据没到最后一天的股票整只跳过。"""
        def last_day(x):
            return any(isinstance(y, ast.Subscript) and self.number(y.slice) == -1 and key_of(y.value) in ("index", "date", "trade_date", "日期")
                       for y in ast.walk(x)) or (isinstance(x, ast.Call) and call_name(x) == "max" and isinstance(x.func, ast.Attribute)
                                                 and (key_of(x.func.value) or "") in ("index", "date", "trade_date", "日期"))
        for a, b in (sides, sides[::-1]):
            if last_day(a) and any(re.search(r"end|last|final|stop|结束|最后|calendar|days", w, re.I) or re.match(r"20\d\d", w) for w in words(b)):
                return True
        return False

    def check_close_then_open(self):
        """同一根 K 线：条件看收盘，成交按开盘。"""
        def refs(node):
            for x in ast.walk(node):
                if isinstance(x, ast.Subscript):
                    s = getattr(x.slice, "value", x.slice) if type(x.slice).__name__ == "Index" else x.slice
                    if isinstance(s, ast.Constant) and isinstance(s.value, str):
                        yield s.value, ast.dump(x.value)
                    elif isinstance(s, ast.Tuple) and s.elts and isinstance(s.elts[-1], ast.Constant):
                        yield str(s.elts[-1].value), ast.dump(x.value) + "".join(ast.dump(e) for e in s.elts[:-1])
                    elif isinstance(x.value, (ast.Name, ast.Attribute)):
                        yield key_of(x.value), ast.dump(s)
                elif isinstance(x, ast.Attribute) and isinstance(x.value, ast.Name):
                    yield x.attr, ast.dump(x.value)
        FIELD = lambda k, want: re.fullmatch(r"(adj_|hfq_)?(%s)" % want, k or "", re.I)
        LATE, OPEN = r"close|c|收盘价?|closes|high|highs|最高价?|low|lows|最低价?", r"open|o|openp?|opens|开盘价?"

        def seen(node):
            """这一小段用到了哪根 K 线的哪个价；变量是从哪来的也跟过去。"""
            yield from refs(node)
            for x in ast.walk(node):
                if isinstance(x, ast.Name) and isinstance(x.ctx, ast.Load):
                    made = [a for a in self.assigns.get(x.id, []) if self.scope(a) is self.scope(x) and isinstance(a.value, (ast.Subscript, ast.Attribute))]
                    if len(made) == 1:
                        yield from refs(made[0].value)
        for n in self.nodes:
            if not isinstance(n, ast.If):
                continue
            shut = set()
            for t in ast.walk(n.test):
                if isinstance(t, ast.Compare):
                    sides = [[(k, w) for k, w in seen(x) if FIELD(k, LATE + "|" + OPEN)] for x in [t.left] + t.comparators]
                    if not (all(sides) and len({w for z in sides for _, w in z}) == 1):  # 最高 == 最低 是在看一字板
                        shut |= {w for z in sides for k, w in z if FIELD(k, LATE)}
            for st in n.body:
                if isinstance(st, (ast.Assign, ast.AugAssign, ast.Expr)) and not self.only_printed(st) \
                        and not any(isinstance(x, ast.Call) and call_name(x) in ("max", "min") and any(FIELD(k, OPEN) for k, _ in seen(x)) for x in ast.walk(st)) \
                        and any(w in shut for k, w in seen(st) if FIELD(k, OPEN)):
                    self.add("F14", ASK, st)

    def in_loop(self, node):
        while node in self.parent:
            node = self.parent[node]
            if isinstance(node, (ast.For, ast.While)):
                return True
        return False

    def is_param(self, node):
        f = self.scope(node)
        return isinstance(node, ast.Name) and isinstance(f, ast.FunctionDef) and node.id in {a.arg for a in f.args.args}

    def check_best_price(self):
        """买在最低、卖在最高。"""
        for n in self.nodes:
            if not isinstance(n, ast.Assign) or isinstance(n.value, ast.Call):
                continue
            k = key_of(n.targets[0]) or ""
            keys = {key_of(x) for x in ast.walk(n.value)}
            for want, side in (("low", r"buy|entry|买"), ("high", r"sell|exit|卖")):
                if re.search(side, k, re.I) and re.search(r"px|price|价|cost", k, re.I) and want in keys \
                        and not keys & {"open", "close", "rolling", "shift", "min", "max"} \
                        and not any(isinstance(x, (ast.Compare, ast.IfExp)) for x in ast.walk(n.value)):
                    self.add("F16", ASK, n)

    def check_report_date(self):
        """财报按报告期对到交易日，全文没有出现公告日。"""
        all_words = [w for w in words(self.tree) if len(w) < 30]
        if any(re.search(r"ann|pub|disclos|release|notice|公告|披露|公布|发布", w, re.I) for w in all_words):
            return
        fin = any(re.search(r"roe|roa|eps|profit|revenue|income|asset|gross|净利|营收|财务|业绩|fina", w, re.I) for w in all_words)
        for n in self.nodes:
            if fin and isinstance(n, ast.Constant) and isinstance(n.value, str) and re.fullmatch(
                    r"report_?(date|period)|period|end_date|stat_?date|quarter|报告期|截止日期?|报告日期?", n.value, re.I):
                self.add("F6", ASK, n)
                return

    def check_whole_sample(self):
        for c in self.calls:
            name, base = call_name(c), c.func.value if isinstance(c.func, ast.Attribute) else None
            if name == "predict" and c.args and not re.search(r"train|训练", key_of(c.args[0]) or "", re.I):  # 拿训练过的同一批数据再去预测
                for f in self.calls:
                    if call_name(f) == "fit" and f.args and self.scope(f) is self.scope(c) and ast.dump(f.args[0]) == ast.dump(c.args[0]) \
                            and ast.dump(getattr(f.func, "value", f)) == ast.dump(base):
                        self.add("F9", ASK, c)
            if name in ("nlargest", "nsmallest", "sort_values", "argsort", "rank") and base is not None:
                src = [base] + [a.value for a in self.assigns.get(key_of(base), []) if isinstance(base, ast.Name) and self.scope(a) is self.scope(c)]
                for b in src:
                    if self.in_loop(c):
                        break
                    ends = [x for x in ast.walk(b) if isinstance(x, ast.Subscript) and key_of(x.value) == "iloc"
                            and self.number(x.slice) == -1 and not self.is_param(x.value.value)]
                    if ends and any(self.number(x.slice) == 0 and key_of(x.value) == "iloc" for x in ast.walk(b) if isinstance(x, ast.Subscript)):
                        self.add("F9", ASK, c)   # 按全程涨幅挑
                    elif ends and any(re.search(r"mv|cap|市值|amount|成交额", w, re.I) for w in words(b)):
                        self.add("S8", ASK, c)   # 按最后一天的市值挑
        for c in self.calls:
            if call_name(c) == "fit_transform" and c.args and not any(re.search(r"train|tr$|训练", w, re.I) for w in words(c)):
                self.add("F9", ASK, c)
            if call_name(c) in ("quantile", "percentile", "nanpercentile", "max", "min", "mean", "std", "median"):
                if not isinstance(c.func, ast.Attribute):
                    continue
                base = c.func.value if key_of(c.func.value) not in ("np", "numpy") else c.args[0] if c.args else None
                col = key_of(base) if isinstance(base, (ast.Subscript, ast.Attribute)) else None
                st = self.statement(c)
                if not col or col in ("index", "iloc", "loc") or re.search(r"date|day|time|日期", col, re.I) or is_const(arg(c, "axis"), 1) or not isinstance(st, ast.Assign):
                    continue
                k = key_of(st.targets[0])
                in_loop, up = False, st
                while up in self.parent:
                    up = self.parent[up]
                    in_loop = in_loop or isinstance(up, (ast.For, ast.While))
                if k and not in_loop and any(isinstance(x, ast.Compare) and {k, col} <= {key_of(y) for y in ast.walk(x)} for x in self.nodes):
                    self.add("F9", ASK, c)
        for c in self.calls:
            if call_name(c) == "train_test_split" and not is_const(arg(c, "shuffle"), False):
                self.add("F9", ASK, c)
        params = {a.arg for n in self.nodes if isinstance(n, (ast.FunctionDef, ast.Lambda))
                  for a in ast.walk(n.args) if isinstance(a, ast.arg)}
        for n in self.nodes:  # (x - x.mean()) / x.std()
            if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Div) and isinstance(n.left, ast.BinOp) \
                    and isinstance(n.left.op, ast.Sub):
                m, s = n.left.right, n.right
                if all(isinstance(x, ast.Call) and isinstance(x.func, ast.Attribute) and not x.args and not x.keywords
                       and key_of(x.func.value) and key_of(x.func.value) not in params for x in (m, s)) \
                        and call_name(m) == "mean" and call_name(s) == "std" and not self.in_loop(n):
                    self.add("F9", ASK, n)
                elif isinstance(m, ast.Name) and isinstance(s, ast.Name) and not self.in_loop(n) and all(
                        len(z) == 1 and isinstance(z[0].value, ast.Call) and call_name(z[0].value) == want and not z[0].value.args
                        and not z[0].value.keywords and isinstance(z[0].value.func, ast.Attribute) and not self.in_loop(z[0])
                        and isinstance(z[0].value.func.value, (ast.Name, ast.Subscript, ast.Attribute)) and key_of(z[0].value.func.value) not in params
                        for z, want in ((self.assigns.get(m.id, []), "mean"), (self.assigns.get(s.id, []), "std"))):
                    self.add("F9", ASK, n)

    def check_lists(self):
        level = MUST if self.is_backtest() else ASK
        all_words = set(words(self.tree))
        for c in self.calls:
            name = call_name(c)
            if name in TODAY_LIST_CALLS:
                self.add("S1", level, c)
            elif name in BAOSTOCK_INDEX and arg(c, "date", 0) is None:
                self.add("S1", level, c)
            elif name == "stock_basic" and not all_words & {"D", "L,D", "L,D,P", "D,P"}:
                self.add("S1", level, c)
            elif name in TUSHARE_FIN and isinstance(c.func, ast.Attribute) and self.kind != "platform" \
                    and not all_words & {"ann_date", "f_ann_date"} and not any("ann_date" in w for w in all_words):
                self.add("F6", ASK, c)
            elif name == "dropna" and is_const(arg(c, "axis", 0), 1, "columns") and self.kind != "platform" \
                    and not is_const(arg(c, "how"), "all"):
                self.add("S5", ASK, c)
            elif name in ("query_all_stock", "index_weight", "index_member", "daily_basic") and self.kind != "platform" \
                    and self.day_of(arg(c, "day") or arg(c, "trade_date") or arg(c, "date")) == "fixed":
                self.add("S3", ASK, c)
        for n in self.nodes:  # 写在一个长字符串里的名单
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and not isinstance(self.parent.get(n), ast.Expr) \
                    and sum(1 for w in re.split(r"[\s,;，、|]+", n.value) if CODE.match(w) and self.is_stock(CODE.match(w))) >= 5:
                self.add("S4", ASK, n)
        for n in self.nodes:
            if isinstance(n, (ast.List, ast.Tuple, ast.Set)):
                items = n.elts
            elif isinstance(n, ast.Dict):
                items = n.keys
            else:
                continue
            codes = [CODE.match(e.value) for e in items if isinstance(e, ast.Constant) and isinstance(e.value, str)]
            if sum(1 for m in codes if m and self.is_stock(m)) >= 5:
                st = self.statement(n)
                if not (isinstance(st, ast.Assign) and any(SKIP_LIST.search(key_of(t) or "") for t in st.targets)):
                    self.add("S4", ASK, n)

    @staticmethod
    def is_stock(m):
        num = m.group(2)
        shanghai = (m.group(1) or "").lower() == "sh" or (m.group(4) or "").upper() in ("XSHG", "SH", "SS")
        if num in ETF_OR_INDEX or (shanghai and num.startswith("000")):
            return False
        return bool(STOCK_PREFIX.match(num))


# ---------- 读文件 ----------
def read_source(path):
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "gb18030"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            text = None
    if text is None:
        raise ValueError("文件编码认不出来，请用编辑器另存为 UTF-8 再试。")
    if path.suffix == ".ipynb":
        cells = [c for c in json.loads(text).get("cells", []) if c.get("cell_type") == "code"]
        text = "\n".join("".join(c["source"]) for c in cells)
        text = "\n".join(re.sub(r"^(\s*)[%!].*", r"\1pass", ln) for ln in text.split("\n"))
    return text


def check_file(path):
    out = {"path": path, "error": None, "found": [], "lines": [], "skipped": False}
    try:
        source = read_source(path)
        c = Checkup(source)
        out["found"], out["lines"] = c.run(), c.lines
        out["skipped"] = not out["found"] and not c.is_backtest()
    except SyntaxError as e:
        out["error"] = "第 %s 行读不懂。可能是 Python 2 的旧代码，或者文件本身有语法错误。" % e.lineno
    except (ValueError, OSError, RecursionError) as e:
        out["error"] = "打不开：%s" % e
    return out


def grouped(res):
    """同一个问题的多处合在一起。"""
    g = {}
    for rule, level, line in res["found"]:
        g.setdefault((rule, level), []).append(line)
    return g


def summary(res):
    if res["error"]:
        return "没查成"
    if res["skipped"]:
        return NOT_CHECKED
    g = grouped(res)
    n = [sum(1 for _, lv in g if lv == want) for want in LEVELS]
    if not n[0] and not n[1]:
        return "没发现问题"
    return "、".join("%s %d 项" % (lv, k) for lv, k in zip(LEVELS[:2], n) if k)


SKIP_WHY = "文件是空的，或者里面找不到算收益、下单这类代码。如果它确实是回测，说明写法比较特别，这个工具认不出来。"
LIMITS = ("「没发现」不等于「没问题」。这个工具只看代码，看不到你的数据，也不会运行策略。"
          "数据本身有没有错、参数是不是反复试出来的、资金大了能不能成交，它都判断不了。"
          "它也不评价策略好坏，不构成投资建议。")


def print_result(res):
    print("\n" + "=" * 56)
    print("文件：%s" % res["path"].name)
    print("结果：%s" % summary(res))
    if res["error"]:
        print("  " + res["error"])
        return
    if res["skipped"]:
        print("  " + SKIP_WHY)
        return
    for (rule, level), at in grouped(res).items():
        group, title, why, fix = RULES[rule]
        print("\n[%s] %s：%s" % (level, group, title))
        for ln in [x for x in at if x][:3]:
            print("    第 %d 行  %s" % (ln, res["lines"][ln - 1].strip()[:90]))
        if len(at) > 3:
            print("    还有 %d 处，见报告" % (len(at) - 3))
        print("    为什么：%s" % why)
        print("    怎么改：%s" % fix)


CSS = """body{margin:0;background:#f6f7f8;color:#1c2024;font:16px/1.7 -apple-system,"PingFang SC","Microsoft YaHei",sans-serif}
main{max-width:820px;margin:0 auto;padding:32px 20px 64px}h1{font-size:26px;margin:0 0 4px}h2{font-size:20px;margin:40px 0 4px;word-break:break-all}
.sub{color:#5b636b;margin:0 0 16px}.card{background:#fff;border:1px solid #dfe3e6;border-radius:8px;padding:16px 20px;margin:12px 0}
.card h3{font-size:17px;margin:0 0 8px}.tag{font-size:13px;font-weight:600;border-radius:4px;padding:2px 8px;margin-right:8px;white-space:nowrap}
.t0{background:#fde7e5;color:#a3211a}.t1{background:#fdf0d5;color:#7a4b00}.t2{background:#e7ecf0;color:#3f4a54}
pre{background:#f1f3f4;border-radius:6px;padding:8px 12px;overflow-x:auto;font:13px/1.6 Menlo,Consolas,monospace;margin:8px 0}
pre i{color:#6b737b;font-style:normal;margin-right:12px}p{margin:6px 0}.note{color:#5b636b;font-size:14px;margin-top:40px}"""


def write_report(results, folder):
    e = html.escape
    skipped = sum(1 for r in results if r["skipped"] or r["error"])
    parts = ["<!doctype html><html lang='zh-CN'><meta charset='utf-8'><meta name='viewport' content='width=device-width,"
             "initial-scale=1'><title>策略体检报告</title><style>%s</style><main><h1>策略体检报告</h1>" % CSS,
             "<p class='sub'>%s，版本 %s，共 %d 个文件%s。查三类问题：%s。</p>"
             % (datetime.now().strftime("%Y-%m-%d %H:%M"), VERSION, len(results),
                "，其中 %d 个没有检查" % skipped if skipped else "", "、".join(GROUPS))]
    for res in results:
        parts.append("<h2>%s</h2><p class='sub'>%s</p>" % (e(res["path"].name), e(summary(res))))
        if res["error"]:
            parts.append("<div class='card'>%s</div>" % e(res["error"]))
        if res["skipped"]:
            parts.append("<div class='card'>%s</div>" % SKIP_WHY)
        for (rule, level), at in grouped(res).items():
            group, title, why, fix = RULES[rule]
            code = "\n".join("<i>第 %d 行</i>%s" % (ln, e(res["lines"][ln - 1].strip()[:200])) for ln in at if ln)
            parts.append("<div class='card'><h3><span class='tag t%d'>%s</span>%s：%s</h3>%s<p><b>为什么：</b>%s</p>"
                         "<p><b>怎么改：</b>%s</p></div>" % (LEVELS.index(level), level, group, e(title),
                                                          "<pre>%s</pre>" % code if code else "", e(why), e(fix)))
    parts.append("<p class='note'>%s</p></main></html>" % LIMITS)
    folder.mkdir(exist_ok=True)
    out = folder / ("体检报告_%s.html" % datetime.now().strftime("%Y%m%d_%H%M%S"))
    out.write_text("".join(parts), encoding="utf-8")
    return out


def main(argv):
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", errors="replace")
    print("策略体检 %s" % VERSION)
    if argv and argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    here = Path(__file__).resolve().parent
    targets = [Path(a).expanduser() for a in argv] or [here / "examples"]
    files = []
    for t in targets:
        if t.is_dir():
            files += sorted(p for p in t.rglob("*") if p.suffix in (".py", ".ipynb") and not any(
                x.startswith(".") or x in ("__pycache__", "site-packages", "venv") for x in p.relative_to(t).parts))
        elif t.suffix not in (".py", ".ipynb"):
            print("只能查 .py 和 .ipynb 文件：%s" % t)
        elif not t.exists():
            print("找不到文件：%s\n提示：可以把文件直接拖进这个窗口，路径会自动填好。" % t)
        else:
            files.append(t)
    if not files:
        print("没有可以查的文件。")
        return 2
    results = [check_file(f) for f in files]
    for r in results:
        print_result(r)
    print("\n" + "=" * 56)
    if len(results) > 1:
        print("汇总：")
        done = [r for r in results if not r["skipped"] and not r["error"]]
        for r in done:
            print("  %s：%s" % (r["path"].name, summary(r)))
        if len(done) < len(results):
            print("下面这些没有检查：")
            for r in results:
                if r not in done:
                    print("  %s：%s" % (r["path"].name, summary(r)))
        print()
    print(LIMITS)
    print("\n完整报告（用浏览器打开）：\n%s" % write_report(results, Path.cwd() / "体检报告"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
