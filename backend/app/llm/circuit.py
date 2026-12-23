"""主用熔断：Redis 共享；没有 Redis 时退化为进程内状态。"""

import time
from typing import Protocol

from redis.asyncio import Redis

_FAILS_KEY = "llm:circuit:fails"
_OPENED_KEY = "llm:circuit:opened_at"


class CircuitBreaker(Protocol):
    """熔断器接口。"""

    async def state(self, open_seconds: int) -> str:
        """返回 closed / open / half_open。"""
        ...

    async def record_success(self) -> None:
        """成功后关闭熔断。"""
        ...

    async def record_failure(self, threshold: int) -> None:
        """失败计数；达到阈值则打开熔断。"""
        ...

    async def snapshot(self, open_seconds: int) -> dict[str, int | str]:
        """给后台看的状态。"""
        ...


class MemoryCircuitBreaker:
    """进程内熔断状态。"""

    def __init__(self) -> None:
        """初始化计数。"""
        self._fails = 0
        self._opened_at = 0.0

    async def state(self, open_seconds: int) -> str:
        """根据打开时间判断状态。"""
        if not self._opened_at:
            return "closed"
        if time.time() - self._opened_at < open_seconds:
            return "open"
        return "half_open"

    async def record_success(self) -> None:
        """清零。"""
        self._fails = 0
        self._opened_at = 0.0

    async def record_failure(self, threshold: int) -> None:
        """累加失败。"""
        self._fails += 1
        if self._fails >= threshold:
            self._opened_at = time.time()

    async def snapshot(self, open_seconds: int) -> dict[str, int | str]:
        """当前状态摘要。"""
        state = await self.state(open_seconds)
        remain = 0
        if state == "open":
            remain = max(0, int(self._opened_at + open_seconds - time.time()))
        return {"state": state, "fails": self._fails, "remain_s": remain}


class RedisCircuitBreaker:
    """Redis 熔断状态，多进程共享。"""

    def __init__(self, client: Redis) -> None:
        """绑定 Redis。"""
        self._redis = client

    async def _read(self) -> tuple[int, float]:
        fails_raw = await self._redis.get(_FAILS_KEY)
        opened_raw = await self._redis.get(_OPENED_KEY)
        fails = int(fails_raw) if fails_raw is not None else 0
        opened = float(opened_raw) if opened_raw is not None else 0.0
        return fails, opened

    async def state(self, open_seconds: int) -> str:
        """根据打开时间判断状态。"""
        _fails, opened = await self._read()
        if not opened:
            return "closed"
        if time.time() - opened < open_seconds:
            return "open"
        return "half_open"

    async def record_success(self) -> None:
        """清零。"""
        await self._redis.delete(_FAILS_KEY, _OPENED_KEY)

    async def record_failure(self, threshold: int) -> None:
        """累加失败。"""
        fails = int(await self._redis.incr(_FAILS_KEY))
        if fails >= threshold:
            await self._redis.set(_OPENED_KEY, str(time.time()))

    async def snapshot(self, open_seconds: int) -> dict[str, int | str]:
        """当前状态摘要。"""
        fails, opened = await self._read()
        state = await self.state(open_seconds)
        remain = 0
        if state == "open" and opened:
            remain = max(0, int(opened + open_seconds - time.time()))
        return {"state": state, "fails": fails, "remain_s": remain}
