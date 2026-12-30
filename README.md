<div align="center">

# 知数回测 · AziQuant Pro V2

**面向中国 A 股 / ETF / 可转债 / 股指期货的本地化机构级量化数据管道与策略回测工作台**

[![License: Apache-2.0](https://img.shields.io/badge/License-Apache_2.0-2563eb.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-0f172a.svg)](pyproject.toml)
[![Engine: DuckDB Local](https://img.shields.io/badge/Engine-DuckDB_100%25_Offline-059669.svg)](#4-100-离线零云端上传local-first--zero-telemetry)
[![Contract: v2.0 Attribution](https://img.shields.io/badge/Strategy_Contract-v2.0_FIFO_Verified-7c3aed.svg)](#3-强制-tag--reason-契约的-k-线-bs-买卖点与-fifo-盈亏归因对账)

</div>

**AziQuant Pro V2（知数回测）** 是一套基于嵌入式 **DuckDB** 构建的 **100% 离线、100% 免费开源（Apache-2.0）** 桌面量化投研终端。无需搭建繁重数据库服务、不隐藏任何真实交易摩擦、不向云端上传一行策略源码——内置 `< 200 KB` 合规迷你 ODS Parquet + 独立 `adj_factor.parquet` 样本集，**`git clone` 后仅需 1 条命令即可在 30 秒内开箱体验从 `ODS → HFQ` 后复权管道校验到 K 线 `B/S` 买卖归因对账的完整闭环**。

![AziQuant Pro V2 — 后复权 K 线 B/S 买卖点、14 项机构量化指标与资金净值联动终端](docs/images/03_kline_buysell_markers_and_nav.png)

---

## 30 秒开箱即跑（1 条命令启动）

> **macOS 免配置桌面安装包**：Apple Silicon（M 系列芯片）用户可直接前往 **[GitHub Releases（v0.2.0）](https://github.com/cober2018/aziquant/releases/tag/v0.2.0)** 下载原生 `.dmg` 离线安装包双击运行。

环境要求：**Python `>= 3.10`**（macOS / Windows / Linux）。

```bash
git clone https://github.com/cober2018/aziquant.git
cd aziquant
./quickstart.sh          # Windows 终端运行: quickstart.bat
```

> 已有 Python 虚拟环境的开发者亦可直接安装并通过 `aziquant` 命令一键唤起：
> ```bash
> pip install -e . && aziquant
> ```

**开箱首屏即刻呈现（零手工导数配置）**：
1. **自动完成内置迷你 ODS 数据集入库**：扫描 [`zsbt/demo/ods_parquet/`](zsbt/demo/ods_parquet/)（含 `ods_stock_daily.parquet` + 独立 `adj_factor.parquet`），**`ODS → HFQ` 6 项数据质量校验全绿通过**并落盘 `daily_hfq` 后复权宽表；
2. **自动载入 2 套遵循 Contract v2.0 的内置示范策略**：[`01_donchian_atr_breakout.py`](zsbt/demo/strategies/01_donchian_atr_breakout.py)（唐奇安突破 + ATR 动态止损）与 [`02_rsi_bollinger_reversion.py`](zsbt/demo/strategies/02_rsi_bollinger_reversion.py)（RSI + 布林带共振均值回归）；
3. **首屏直出完整回测全景工作台**：**后复权 K 线 `B/S` 买卖点锚定 + 为什么买/卖双栏信号归因表 + 100% FIFO 勾稽的逐笔往返交割账本**！

---

## 四大硬核差异化特性

### 1. 本地 DuckDB `ODS Parquet → HFQ` 自动复权数据管道

告别手写除权清洗脚本。AziQuant Pro 内置纯本地 DuckDB 数据工程管道（[`zsbt/pipeline.py`](zsbt/pipeline.py)），**原生兼容网盘分发的标准化 ODS Parquet 数仓目录、分片文件及 CSV**：

- **三步极简闭环**：绑定本地 ODS 目录 → 自动识别并允许微调核心列映射（支持同表内联或跨表自动 `JOIN` 独立 `adj_factor.parquet`） → 一键执行 **6 项连续性与复权完整性绿灯检验**并落盘 `daily_hfq` 宽表。
- **A 股微观交易状态自动派生**：在本地 DuckDB 内一次性完成 `hfq_open/high/low/close = raw × adj_factor` 后复权连续序列计算、基于除权昨收的**分板块涨跌停价自动推导（主板 ±10% / 科创板与创业板 ±20% / 北交所 ±30%）**、停牌标记与 `T+1` 交收约束对齐。

![本地 DuckDB ODS Parquet -> HFQ 数据管道与 6 项绿灯质量审计](docs/images/01_data_pipeline_ods_parquet.png)

---

### 2. 零废话机构级深色量化工作台 + 顶栏 12 项显眼真实摩擦配置

拒绝玩具级“纸面富贵”与层层折叠隐藏的费率抽屉。工作台默认采用高对比度 **Obsidian Slate 机构深色主题**（侧栏支持一键切换清爽浅色主题，全局财务与净值列强制 `tabular-nums` 等宽数字排版）：

- **主控栏显眼直出全部 12 项核心回测与摩擦参数（零 `<details>` 折叠隐藏）**：
  `数据源（本地 ODS→HFQ 库 / 内置示例库）` · `标的/主合约` · `回测时间区间（ALL/3Y/1Y）` · `K 线周期（1d/30m/15m/5m/1m）` · `复权口径（默认 HFQ 后复权 / Raw 原始价）` · `初始本金` · `成交基准价（次日开盘 / 当日收盘）` · `滑点摩擦（bps 基点 / Ticks 跳数）` · `佣金费率` · `最低佣金（¥5 起）` · `印花税率（含历史分段）` · `对比基准与 A 股 T+1 / 涨跌停限制开关`。
- **Python 策略 IDE + 右侧常驻《接口规范（Contract v2.0）》+ 10 套参数化模板**：既支持 `initialize(context)` + `on_bar(context, data)` 多标的横截面 Python 策略研发（运行前由 [`zsbt/lint.py`](zsbt/lint.py) 执行 AST 静态契约校验并精确到行号报错，独立子进程隔离执行），亦支持 10 套经典因子模板一键转写为等价 Python 源码。

![策略研发与回测主控工作台：顶栏 12 项显式摩擦配置与 Contract v2.0 接口规范面板](docs/images/02_strategy_editor_and_spec.png)

---

### 3. 强制 `tag / reason` 契约的 K 线 `B/S` 买卖点与 FIFO 盈亏归因对账

跑完回测不仅知道“赚了多少”，更能逐笔审计“每一分钱从哪类信号赚来、在哪类止损亏掉”：

- **后复权 K 线 `B/S` 成交锚点与同轴三图联动**：主图在后复权蜡烛图影线外侧精准锚定高辨识度 **`B`（买入） / `S`（卖出） / `×`（涨跌停或停牌拒单）** 标记，右侧检视器同步对照**后复权成交价、原始成交价、单笔佣金+印花税、滑点损耗及代码触发原因**；下方同轴联动组合净值曲线与水下回撤（Underwater Drawdown）曲线。
- **「为什么买 / 为什么卖」双栏信号归因面板**：基于 Contract v2.0 下单指令中的 `tag`（分类短标签）与 `reason`（逐笔触发详情），自动按入场信号与出场机制双栏聚合**成交回合数、胜率、平均盈亏比、单笔均益、均持仓周期与净收益贡献（¥ & %）**，底部强制执行 **FIFO 往返回合净盈亏合计 = 账户总净值变动 100% 勾稽核对**。
- **14 项机构量化指标 + 逐笔交割单 + 独立纯 SQL 双轨核账**：直出 `Net Return / CAGR / Alpha / Beta / Sharpe / Sortino / Calmar / MaxDD / Win Rate / Payoff / Profit Factor / Turnover / Exposure / Friction Drag` 及 1200×780 2× Retina PNG 报告卡；引擎底层另配零内部依赖的纯 DuckDB SQL 独立核账器（[`zsbt/check.py`](zsbt/check.py)）与未来函数截断探针，确保每一笔撮合零未来函数、零算账漂移。

![买入信号归因（为什么买）与卖出原因归因（为什么卖）及 FIFO 100% 勾稽对账](docs/images/04_signal_attribution_breakdown.png)

![完整交易记录与 FIFO 往返交割账本（支持一键定位至对应 K 线区间）](docs/images/05_trade_ledger_records.png)

---

### 4. 100% 离线零云端上传（Local-First & Zero Telemetry）

- **纯本地环回安全边界**：后台服务仅绑定 `127.0.0.1`，每次启动动态签发一次性随机令牌并严格校验 `Host`、`Origin` 与 `X-Zsbt-Token`（防本地跨站调用）。
- **零外部 CDN 与零遥测**：前端 HTML/CSS/SVG/Canvas 资源 100% 本地自包含，响应头强制实施 `Content-Security-Policy: default-src 'none'`，全库静态资源通过自动化离线门禁测试（零 `https://` 外链依赖）。
- **系统级凭据隔离**：不接入外部接口时完全不联网；如需配置可选增量数据同步 Key，密钥仅经 [`zsbt/secret.py`](zsbt/secret.py) 存入操作系统原生安全凭据库（macOS Keychain / Windows Credential Locker），绝不落盘至 DuckDB、日志或导出报告。

---

## 策略契约速览（AziQuant Strategy Contract v2.0）

内置完整示范脚本见 [`zsbt/demo/strategies/`](zsbt/demo/strategies/)：

```python
SYMBOL = '300750.SZ'

def initialize(context):
    set_benchmark('000300.SH')
    g.symbol = SYMBOL

def on_bar(context, data):
    df = attribute_history(g.symbol, 22, '1d', ['high', 'low', 'close'], fq='post')
    if len(df) < 22:
        return
    px = float(df['close'].iloc[-1])
    upper = float(df['high'].iloc[-21:-1].max())
    ma20 = float(df['close'].iloc[-20:].mean())
    record(UPPER_20=upper, MA_20=ma20)

    has_pos = bool(context.portfolio.positions.get(g.symbol) and context.portfolio.positions[g.symbol].total_amount > 0)
    if not has_pos and px > upper:
        order_target_value(
            g.symbol,
            context.portfolio.available_cash * 0.95,
            tag='唐奇安通道突破',
            reason=f'HFQ收盘({px:.2f})突破20日高点({upper:.2f})',
        )
    elif has_pos and px < ma20:
        order_target(
            g.symbol,
            0,
            tag='跌破均线离场',
            reason=f'HFQ收盘({px:.2f})跌破MA20({ma20:.2f})趋势兑现',
        )
```

---

## 桌面安装包构建与自动化测试

```bash
# 1. 运行全量自动化测试套件（含双轨 SQL 核账、未来函数探针、ODS->HFQ 管道与安全门禁）
.venv/bin/pytest -q

# 2. 构建 macOS 原生桌面客户端安装包 (.app & .dmg，需先安装 pip install -e ".[app]")
packaging/mac.sh
```

Windows 安装包（Inno Setup + WebView2）与跨平台自检流水线配置详见 [`packaging/README.md`](packaging/README.md) 与 [`.github/workflows/package.yml`](.github/workflows/package.yml)。

---

## 开源生态与标准化数据入口

- **软件永久免费开源**：**AziQuant Pro（知数回测）** 与配套免安装浏览器单页工具集 **[`quant-tools`](https://github.com/cober2018/quant-tools)**（离线 Parquet 极速预览/分钟重采样转换器 + 净值一键成绩单）均采用 **Apache-2.0** 开源协议，**100% 免费开源、无激活码、无任何功能付费墙**。你可以直接使用任何自备的标准 CSV / Parquet 行情文件开展本地研究。
- **开箱即用的历史标准化 Parquet 数据集与日度市场看板**：如果你希望省去自行收集与清洗多年历史除权因子（`adj_factor`）、停牌日历、可转债/股指期货主力连续映射及分钟级 K 线对齐的工程时间，可按需访问 **[知数星耀（dk.dreamotech.cn）](https://dk.dreamotech.cn)** 获取与本工作台 `ODS → HFQ` 管道原生零配置兼容的标准化历史 Parquet 数据包，或访问 **[DreamOtech（dreamotech.cn）](https://dreamotech.cn)** 查看日度市场量化统计看板。

---

## 开源许可与免责声明

- **开源协议**：本项目基于 **[Apache License 2.0](LICENSE)** 许可发布，第三方开源组件（DuckDB / NumPy / pandas / keyring / pywebview，0 GPL 运行时传染）声明详见 **[NOTICE](NOTICE)**。
- **合规与风险提示**：本软件及内置合成示范样本仅为纯本地历史数据回测与量化工程统计工具，**不构成任何证券/期货投资建议，不提供荐股、实盘自动下单或收益承诺服务**。历史回测绩效不代表未来实际表现。
