"""Redis 页面数据热缓存。

Redis 未启用时不创建本对象。读写失败只记日志并按未命中处理，
页面请求回源，不把缓存故障升级成接口失败。
"""

from datetime import date
from datetime import datetime
from decimal import Decimal
import hashlib
import json
from typing import Any
from typing import Protocol

from fastapi import Request
from loguru import logger
from redis.asyncio import Redis
from redis.exceptions import RedisError

_PREFIX = "cache:"


class CacheStore(Protocol):
    """页面数据缓存的读写接口。"""

    async def get_json(self, key: str) -> Any | None:
        """读取 JSON 值；未命中或失败时返回 ``None``。"""
        ...

    async def set_json(self, key: str, value: Any, ttl_seconds: int) -> None:
        """写入 JSON 值并设置过期时间。"""
        ...


def make_key(namespace: str, *parts: object) -> str:
    """用命名空间和内容摘要生成缓存键。

    Args:
        namespace: 业务前缀，例如 ``analytics``。
        *parts: 参与摘要的内容，如 SQL 与绑定参数。

    Returns:
        不含 Redis 全局前缀的键。
    """
    payload = json.dumps(
        parts, ensure_ascii=False, sort_keys=True, default=_json_default
    )
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    return f"{namespace}:{digest}"


def _json_default(value: object) -> str:
    """把日期、Decimal 等转成可 JSON 序列化的字符串。"""
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    return str(value)


class RedisCache:
    """基于 Redis 的 JSON 热缓存。"""

    def __init__(self, client: Redis, default_ttl: int) -> None:
        """绑定 Redis 客户端与默认过期时间。

        Args:
            client: 已创建的异步 Redis 客户端。
            default_ttl: 默认过期秒数；``0`` 表示关闭写入。
        """
        self._client = client
        self._default_ttl = default_ttl

    @property
    def default_ttl(self) -> int:
        """默认过期秒数。"""
        return self._default_ttl

    async def get_json(self, key: str) -> Any | None:
        """读取缓存。

        Args:
            key: ``make_key`` 生成的键。

        Returns:
            反序列化后的值；未命中、损坏或 Redis 失败时返回 ``None``。
        """
        try:
            raw = await self._client.get(_PREFIX + key)
        except RedisError as exc:
            logger.warning("缓存读取失败: error={}", type(exc).__name__)
            return None
        if raw is None:
            return None
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            logger.warning("缓存内容无法解析，按未命中处理")
            return None

    async def set_json(self, key: str, value: Any, ttl_seconds: int) -> None:
        """写入缓存。

        Args:
            key: ``make_key`` 生成的键。
            value: 可 JSON 序列化的页面数据。
            ttl_seconds: 过期秒数；小于等于 0 时跳过。
        """
        if ttl_seconds <= 0:
            return
        try:
            payload = json.dumps(
                value, ensure_ascii=False, default=_json_default
            )
            await self._client.set(_PREFIX + key, payload, ex=ttl_seconds)
        except (RedisError, TypeError, ValueError) as exc:
            logger.warning("缓存写入失败: error={}", type(exc).__name__)


async def get_cache(request: Request) -> RedisCache | None:
    """依赖：取应用级缓存；Redis 未启用时返回 ``None``。"""
    cache = getattr(request.app.state, "cache", None)
    if isinstance(cache, RedisCache):
        return cache
    return None
