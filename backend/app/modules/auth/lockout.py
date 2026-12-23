"""登录失败锁定：按账号、按 IP 两层计数。

内存实现仅限单进程；多进程、多实例必须用 Redis。两者行为一致。
账号不存在时也要走失败计数，避免通过“是否被锁”探测账号是否存在。
"""

import time
from typing import Protocol

from redis.asyncio import Redis

_ACCOUNT_PREFIX = "auth:lock:account:"
_IP_PREFIX = "auth:lock:ip:"


class LoginLockout(Protocol):
    """登录锁定接口。"""

    async def is_locked(self, username: str, ip: str) -> bool:
        """账号或 IP 任一达到阈值即视为锁定。"""
        ...

    async def record_failure(self, username: str, ip: str) -> None:
        """记录一次失败；达到阈值后开始锁定计时。"""
        ...

    async def clear(self, username: str, ip: str) -> None:
        """登录成功后清除该账号与该 IP 的失败计数。"""
        ...

    def apply_limits(self, max_failures: int, lock_seconds: int) -> None:
        """用运行时参数覆盖锁定阈值。"""
        ...


class MemoryLoginLockout:
    """进程内失败计数。"""

    def __init__(self, max_failures: int, lock_seconds: int) -> None:
        """保存阈值。"""
        self._max = max_failures
        self._lock_seconds = lock_seconds
        # key -> (失败次数, 锁定截止 monotonic)
        self._items: dict[str, tuple[int, float]] = {}

    def _locked(self, key: str) -> bool:
        item = self._items.get(key)
        if item is None:
            return False
        count, until = item
        if until and until <= time.monotonic():
            del self._items[key]
            return False
        return count >= self._max and until > time.monotonic()

    def _bump(self, key: str) -> None:
        now = time.monotonic()
        count, until = self._items.get(key, (0, 0.0))
        if until and until <= now:
            count, until = 0, 0.0
        count += 1
        if count >= self._max:
            until = now + self._lock_seconds
        self._items[key] = (count, until)

    async def is_locked(self, username: str, ip: str) -> bool:
        """账号或 IP 被锁定。"""
        return self._locked(_ACCOUNT_PREFIX + username) or self._locked(
            _IP_PREFIX + ip
        )

    async def record_failure(self, username: str, ip: str) -> None:
        """累加失败次数。"""
        self._bump(_ACCOUNT_PREFIX + username)
        self._bump(_IP_PREFIX + ip)

    async def clear(self, username: str, ip: str) -> None:
        """清除计数。"""
        self._items.pop(_ACCOUNT_PREFIX + username, None)
        self._items.pop(_IP_PREFIX + ip, None)

    def apply_limits(self, max_failures: int, lock_seconds: int) -> None:
        """用运行时参数覆盖锁定阈值。"""
        self._max = max_failures
        self._lock_seconds = lock_seconds


class RedisLoginLockout:
    """Redis 失败计数，键带 TTL，锁定窗口结束后自动解除。"""

    def __init__(
        self, client: Redis, max_failures: int, lock_seconds: int
    ) -> None:
        """绑定 Redis 与阈值。"""
        self._redis = client
        self._max = max_failures
        self._lock_seconds = lock_seconds

    async def _count(self, key: str) -> int:
        raw = await self._redis.get(key)
        return int(raw) if raw is not None else 0

    async def is_locked(self, username: str, ip: str) -> bool:
        """账号或 IP 被锁定。"""
        account = await self._count(_ACCOUNT_PREFIX + username)
        addr = await self._count(_IP_PREFIX + ip)
        return account >= self._max or addr >= self._max

    async def _bump(self, key: str) -> None:
        count = await self._redis.incr(key)
        if count == 1 or count >= self._max:
            await self._redis.expire(key, self._lock_seconds)

    async def record_failure(self, username: str, ip: str) -> None:
        """累加失败次数。"""
        await self._bump(_ACCOUNT_PREFIX + username)
        await self._bump(_IP_PREFIX + ip)

    async def clear(self, username: str, ip: str) -> None:
        """清除计数。"""
        await self._redis.delete(_ACCOUNT_PREFIX + username, _IP_PREFIX + ip)

    def apply_limits(self, max_failures: int, lock_seconds: int) -> None:
        """用运行时参数覆盖锁定阈值。"""
        self._max = max_failures
        self._lock_seconds = lock_seconds
