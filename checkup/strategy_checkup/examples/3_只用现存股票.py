"""有问题的示例三：只用现存股票。

名单是今天还在交易的股票，却拿去跑 2015 年以来的行情。
这些年退市的公司都不在名单里，等于提前避开了输家。
（运行它需要 Tushare 账号；体检只读代码，不需要。）
"""
import pandas as pd
import tushare as ts

FEE = 0.001  # 单边费率

pro = ts.pro_api()
stocks = pro.stock_basic(list_status="L", fields="ts_code,name")["ts_code"].head(50)

prices = pd.DataFrame({
    code: pro.daily(ts_code=code, start_date="20150101").set_index("trade_date")["pct_chg"]
    for code in stocks
}).sort_index() / 100

prices = prices.dropna(axis=1)            # 中途上市、退市的又被删了一遍
nav = (1 + prices.mean(axis=1)).cumprod() * (1 - FEE)
print("净值：", round(nav.iloc[-1], 2))
