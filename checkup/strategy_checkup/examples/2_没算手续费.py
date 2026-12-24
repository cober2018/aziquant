"""有问题的示例二：没算手续费。

信号已经往后挪了一天，没有偷看未来。
但它几乎每隔一两天就换一次仓，费用一分没扣。
"""
import numpy as np
import pandas as pd

rng = np.random.default_rng(11)
df = pd.DataFrame({"close": 100 * np.exp(np.cumsum(rng.normal(0.0003, 0.012, 1500)))})
df["ret"] = df["close"].pct_change()

# 昨天跌了，今天就拿一天
df["position"] = (df["ret"] < 0).astype(int).shift(1)
df["strategy_ret"] = df["position"] * df["ret"]

nav = (1 + df["strategy_ret"].fillna(0)).cumprod()
print("净值：", round(nav.iloc[-1], 2), "，换仓次数：", int(df["position"].diff().abs().sum()))
