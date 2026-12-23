"""Redis 页面数据热缓存的单元测试，不连接真实 Redis。"""

from datetime import date
from decimal import Decimal
from typing import cast

from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.cache import RedisCache
from app.core.cache import make_key


class _FakeRedis:
    def __init__(self) -> None:
        self.store: dict[str, str] = {}
        self.ttl: dict[str, int] = {}

    async def get(self, key: str) -> str | None:
        return self.store.get(key)

    async def set(self, key: str, value: str, ex: int | None = None) -> None:
        self.store[key] = value
        if ex is not None:
            self.ttl[key] = ex


class _BrokenRedis:
    async def get(self, key: str) -> str | None:
        raise RedisError("down")

    async def set(self, key: str, value: str, ex: int | None = None) -> None:
        raise RedisError("down")


def test_make_key_is_stable_for_same_params() -> None:
    left = make_key("analytics", "SELECT :n AS n", {"n": 1, "k": "a"})
    right = make_key("analytics", "SELECT :n AS n", {"k": "a", "n": 1})
    assert left == right
    other = make_key("analytics", "SELECT :n AS n", {"n": 2, "k": "a"})
    assert left != other


async def test_set_and_get_roundtrip() -> None:
    cache = RedisCache(cast(Redis, _FakeRedis()), default_ttl=30)
    key = make_key("page", "home")
    await cache.set_json(key, [{"n": 1}], 30)
    assert await cache.get_json(key) == [{"n": 1}]


async def test_serializes_decimal_and_date() -> None:
    fake = _FakeRedis()
    cache = RedisCache(cast(Redis, fake), default_ttl=15)
    key = make_key("page", "row")
    await cache.set_json(
        key, {"amount": Decimal("1.50"), "day": date(2026, 12, 23)}, 15
    )
    loaded = await cache.get_json(key)
    assert loaded == {"amount": "1.50", "day": "2026-12-23"}
    assert fake.ttl["cache:" + key] == 15


async def test_zero_ttl_skips_write() -> None:
    fake = _FakeRedis()
    cache = RedisCache(cast(Redis, fake), default_ttl=0)
    key = make_key("page", "skip")
    await cache.set_json(key, {"ok": 1}, 0)
    assert fake.store == {}


async def test_redis_error_is_treated_as_miss() -> None:
    cache = RedisCache(cast(Redis, _BrokenRedis()), default_ttl=30)
    key = make_key("page", "down")
    assert await cache.get_json(key) is None
    await cache.set_json(key, {"ok": 1}, 30)


async def test_invalid_json_is_treated_as_miss() -> None:
    fake = _FakeRedis()
    cache = RedisCache(cast(Redis, fake), default_ttl=30)
    key = make_key("page", "bad")
    fake.store["cache:" + key] = "{not-json"
    assert await cache.get_json(key) is None
