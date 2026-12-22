"""密码哈希（argon2id）。

argon2 是 CPU / 内存密集运算，直接在协程里调用会阻塞事件循环，
因此都包一层 ``asyncio.to_thread``。

``verify_password`` 在账号不存在时也要调用（传入 ``DUMMY_HASH``），
让“账号不存在”和“密码错误”耗时一致，避免被用来探测账号是否存在。
"""

import asyncio

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError
from argon2.exceptions import VerificationError

# PasswordHasher 无状态且线程安全，可以模块级共享（不是可变全局状态）。
_hasher = PasswordHasher()

# 用于“账号不存在”时的等价校验；这是对随机字符串的哈希，不对应任何密码。
DUMMY_HASH = _hasher.hash("dummy-password-for-timing-equalization")

MIN_PASSWORD_LENGTH = 10


async def hash_password(password: str) -> str:
    """生成 argon2id 哈希。

    Args:
        password: 明文密码。

    Returns:
        可直接入库的哈希字符串。
    """
    return await asyncio.to_thread(_hasher.hash, password)


async def verify_password(password: str, password_hash: str) -> bool:
    """校验密码。

    Args:
        password: 明文密码。
        password_hash: 库中的哈希。

    Returns:
        是否匹配；哈希格式损坏也返回 ``False``，不抛异常。
    """

    def _verify() -> bool:
        try:
            return _hasher.verify(password_hash, password)
        except (VerificationError, InvalidHashError):
            return False

    return await asyncio.to_thread(_verify)


def needs_rehash(password_hash: str) -> bool:
    """哈希参数是否已落后于当前配置（升级参数后用于登录时顺带重算）。"""
    return _hasher.check_needs_rehash(password_hash)


def validate_strength(password: str) -> None:
    """校验新密码强度。

    Raises:
        ValueError: 长度不足。
    """
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"密码至少 {MIN_PASSWORD_LENGTH} 个字符")
