"""Key 存在系统钥匙串里（Mac 的钥匙串、Windows 的凭据管理器），用 keyring 库读写。

数据库、日志、导出文件里都不放 Key。
"""
from __future__ import annotations

SERVICE = "zhishu-backtest"
ACCOUNT = "data-api-key"


def _kr():
    import keyring  # 只在用到接口时才需要

    return keyring


def save_key(key: str) -> None:
    _kr().set_password(SERVICE, ACCOUNT, key.strip())


def load_key() -> str | None:
    return _kr().get_password(SERVICE, ACCOUNT)


def forget_key() -> None:
    kr = _kr()
    if kr.get_password(SERVICE, ACCOUNT) is not None:
        kr.delete_password(SERVICE, ACCOUNT)


def looks_like_key(s: str) -> bool:
    """粘贴时先粗查一下格式，免得把别的东西存进去。"""
    s = s.strip()
    return s.startswith("zsdk_") and len(s) >= 40 and all(c.isalnum() or c in "_-" for c in s)
