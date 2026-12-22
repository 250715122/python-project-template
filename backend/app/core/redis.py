"""Redis 连接与简单分布式锁。

连接在 lifespan 中创建并挂到 ``app.state``，不使用模块级全局变量。
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated
import uuid

from fastapi import Depends
from fastapi import Request
from redis.asyncio import Redis

from app.core import config as config_module

# 只有持有者才能释放：比较值再删除，必须原子执行。
_RELEASE_SCRIPT = """
if redis.call("get", KEYS[1]) == ARGV[1] then
    return redis.call("del", KEYS[1])
end
return 0
"""


def create_redis(
    settings: config_module.RedisSettings, db: int | None = None
) -> Redis:
    """创建 Redis 客户端（内部是连接池，连接在首次使用时建立）。

    Args:
        settings: Redis 配置。
        db: 覆盖 DB 编号，测试用。

    Returns:
        异步 Redis 客户端。
    """
    return Redis(
        host=settings.host or "localhost",
        port=settings.port,
        password=settings.password.get_secret_value() or None,
        db=settings.db if db is None else db,
        socket_connect_timeout=settings.connect_timeout,
        socket_timeout=settings.socket_timeout,
        decode_responses=True,
        health_check_interval=30,
    )


async def get_redis(request: Request) -> Redis:
    """依赖：取应用级 Redis 客户端。"""
    client: Redis = request.app.state.redis
    return client


RedisClient = Annotated[Redis, Depends(get_redis)]


async def check_redis(client: Redis) -> None:
    """探测 Redis 连通性，失败时抛出异常。"""
    await client.ping()


class LockNotAcquiredError(Exception):
    """没有拿到分布式锁。"""


@asynccontextmanager
async def distributed_lock(
    client: Redis, name: str, ttl_seconds: int = 30
) -> AsyncIterator[None]:
    """简单分布式锁：``SET NX EX`` 加锁，Lua 校验持有者后释放。

    锁带过期时间，进程崩溃也不会死锁；若业务耗时超过 ``ttl_seconds``，
    锁会自动失效，调用方需自行保证任务幂等。

    Args:
        client: Redis 客户端。
        name: 锁名，会加 ``lock:`` 前缀。
        ttl_seconds: 锁的过期时间。

    Yields:
        无。

    Raises:
        LockNotAcquiredError: 锁已被他人持有。
    """
    key = f"lock:{name}"
    token = uuid.uuid4().hex
    acquired = await client.set(key, token, nx=True, ex=ttl_seconds)
    if not acquired:
        raise LockNotAcquiredError(name)
    try:
        yield
    finally:
        await client.eval(_RELEASE_SCRIPT, 1, key, token)
