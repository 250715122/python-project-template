"""OIDC ``state`` / PKCE / ``nonce`` 的一次性存储。

5 分钟过期，取出即删除。内存实现仅限单进程。
"""

from dataclasses import dataclass
import json
import time
from typing import Protocol

from redis.asyncio import Redis

_PREFIX = "auth:oidc:"
TTL_SECONDS = 300


@dataclass(frozen=True)
class OidcPending:
    """一次授权请求的待校验材料。"""

    nonce: str
    code_verifier: str
    redirect_uri: str


class OidcStateStore(Protocol):
    """OIDC 临时状态存储。"""

    async def put(self, state: str, pending: OidcPending) -> None:
        """保存，覆盖同名 state。"""
        ...

    async def pop(self, state: str) -> OidcPending | None:
        """取出并删除；不存在或过期返回 ``None``。"""
        ...


class MemoryOidcStateStore:
    """进程内 OIDC 状态。"""

    def __init__(self) -> None:
        """空存储。"""
        self._items: dict[str, tuple[float, OidcPending]] = {}

    async def put(self, state: str, pending: OidcPending) -> None:
        """保存。"""
        self._items[state] = (time.monotonic() + TTL_SECONDS, pending)

    async def pop(self, state: str) -> OidcPending | None:
        """一次性取出。"""
        item = self._items.pop(state, None)
        if item is None:
            return None
        expires, pending = item
        if expires <= time.monotonic():
            return None
        return pending


class RedisOidcStateStore:
    """Redis OIDC 状态。"""

    def __init__(self, client: Redis) -> None:
        """绑定 Redis。"""
        self._redis = client

    async def put(self, state: str, pending: OidcPending) -> None:
        """保存并设置过期。"""
        payload = json.dumps(
            {
                "nonce": pending.nonce,
                "code_verifier": pending.code_verifier,
                "redirect_uri": pending.redirect_uri,
            }
        )
        await self._redis.set(_PREFIX + state, payload, ex=TTL_SECONDS)

    async def pop(self, state: str) -> OidcPending | None:
        """一次性取出。"""
        key = _PREFIX + state
        # Redis 6.0 没有 GETDEL，用 Lua 保证取出即删除是原子的。
        raw = await self._redis.eval(
            "local v = redis.call('get', KEYS[1]); "
            "if v then redis.call('del', KEYS[1]) end; return v",
            1,
            key,
        )
        if raw is None:
            return None
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8")
        try:
            obj = json.loads(raw)
            return OidcPending(
                nonce=str(obj["nonce"]),
                code_verifier=str(obj["code_verifier"]),
                redirect_uri=str(obj["redirect_uri"]),
            )
        except (ValueError, KeyError, TypeError):
            return None
