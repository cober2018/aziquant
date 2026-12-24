"""对照示例：三类问题都没有。

信号往后挪一天才用；每次换仓都扣费用；标的是示例行情，不涉及选股名单。
"""
import numpy as np
import pandas as pd

FEE = 0.001  # 单边费率

rng = np.random.default_rng(7)
df = pd.DataFrame({"close": 100 * np.exp(np.cumsum(rng.normal(0, 0.015, 1500)))})
df["ret"] = df["close"].pct_change()

signal = (df["close"] > df["close"].rolling(5).mean()).astype(int)
df["position"] = signal.shift(1).fillna(0)
df["cost"] = df["position"].diff().abs().fillna(0) * FEE
df["profit"] = df["position"] * df["ret"].fillna(0) - df["cost"]

print("净值：", round((1 + df["profit"]).prod(), 2))
