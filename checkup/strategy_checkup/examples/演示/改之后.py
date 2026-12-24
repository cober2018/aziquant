"""演示用的小策略：收盘价站上 10 天均线就拿着，跌破就空仓。

行情是随机编出来的示例数据，不是任何真实股票；里面没有规律，正常策略赚不到钱。
"""
import numpy as np
import pandas as pd

FEE = 0.0005      # 买卖各收一次的佣金和滑点
TAX = 0.0005      # 只在卖出时收的印花税


def sample():
    """编 1000 个交易日的收盘价。"""
    rng = np.random.default_rng(2026)
    days = pd.bdate_range("2021-01-04", periods=1000)
    return pd.Series(10 * np.exp(np.cumsum(rng.normal(0, 0.015, 1000))), index=days)


def backtest(close):
    ret = close.pct_change().fillna(0)
    signal = (close > close.rolling(10).mean()).astype(int)
    hold = signal.shift(1).fillna(0)  # 昨天收盘的信号，今天才能用
    change = hold.diff().fillna(hold)
    cost = change.clip(lower=0) * FEE + (-change).clip(lower=0) * (FEE + TAX)
    return (1 + hold * ret - cost).cumprod()


if __name__ == "__main__":
    nav = backtest(sample())
    print("期末 1 元变成 %.2f 元，最大回撤 %.1f%%" % (nav.iloc[-1], (1 - nav / nav.cummax()).max() * 100))
