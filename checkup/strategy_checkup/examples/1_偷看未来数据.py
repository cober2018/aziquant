"""有问题的示例一：偷看未来数据。

行情是随机生成的，没有任何规律，正常策略赚不到钱。
这段代码却能跑出很漂亮的曲线，因为它用了当时还不知道的数据。
"""
import numpy as np
import pandas as pd

FEE = 0.001  # 单边费率

rng = np.random.default_rng(7)
df = pd.DataFrame({"close": 100 * np.exp(np.cumsum(rng.normal(0, 0.015, 1500)))})
df["ret"] = df["close"].pct_change()

# 错误一：信号要等今天收盘才知道，却拿去赚今天的涨幅
df["signal"] = np.where(df["close"] > df["close"].rolling(5).mean(), 1, 0)
df["cost"] = df["signal"].diff().abs() * FEE
df["profit"] = df["signal"] * df["ret"] - df["cost"]

# 错误二：直接看明天涨不涨，再决定今天买不买
df["buy"] = df["close"].shift(-1) > df["close"]

print("信号没有往后挪一天，净值：", round((1 + df["profit"].fillna(0)).prod(), 2))
