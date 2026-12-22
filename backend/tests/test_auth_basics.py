"""密码哈希与会话存储的测试。"""

import asyncio
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from redis.asyncio import Redis

from app.modules.auth import password
from app.modules.auth import session


# ------------------------------------------------------------- 密码
async def test_hash_and_verify() -> None:
    hashed = await password.hash_password("correct-horse-battery")
    assert hashed.startswith("$argon2id$")
    assert "correct-horse" not in hashed
    assert await password.verify_password("correct-horse-battery", hashed)
    assert not await password.verify_password("wrong-password-123", hashed)


async def test_same_password_gives_different_hashes() -> None:
    a = await password.hash_password("same-password-1")
    b = await password.hash_password("same-password-1")
    assert a != b  # 随机盐


async def test_corrupted_hash_returns_false_not_raises() -> None:
    assert not await password.verify_password("whatever-1234", "not-a-hash")
    assert not await password.verify_password("whatever-1234", "")


async def test_dummy_hash_never_matches() -> None:
    assert not await password.verify_password("", password.DUMMY_HASH)
    assert not await password.verify_password(
        "admin123456", password.DUMMY_HASH
    )


def test_strength_validation() -> None:
    password.validate_strength("a-long-enough-pw")
    with pytest.raises(ValueError, match="至少"):
        password.validate_strength("short")


# ------------------------------------------------- 会话存储（双实现）
@pytest_asyncio.fixture(params=["memory", "redis"])
async def store(
    request: pytest.FixtureRequest,
    test_redis: Redis,
) -> AsyncIterator[session.SessionStore]:
    """同一组用例同时跑内存与 Redis 实现，保证行为一致。"""
    if request.param == "memory":
        yield session.MemorySessionStore()
    else:
        yield session.RedisSessionStore(test_redis)


async def test_create_and_get(store: session.SessionStore) -> None:
    sid, data = await store.create(user_id=7, ttl_seconds=60)
    assert len(sid) >= 40  # 256 位随机
    got = await store.get(sid)
    assert got == data
    assert got is not None and got.user_id == 7
    assert got.csrf_token


async def test_session_ids_are_unique(store: session.SessionStore) -> None:
    ids = {(await store.create(1, 60))[0] for _ in range(20)}
    assert len(ids) == 20


async def test_unknown_session_is_none(store: session.SessionStore) -> None:
    assert await store.get("does-not-exist") is None


async def test_delete(store: session.SessionStore) -> None:
    sid, _ = await store.create(1, 60)
    await store.delete(sid)
    assert await store.get(sid) is None


async def test_delete_user_sessions_only_affects_that_user(
    store: session.SessionStore,
) -> None:
    a1, _ = await store.create(1, 60)
    a2, _ = await store.create(1, 60)
    b1, _ = await store.create(2, 60)
    assert await store.delete_user_sessions(1) == 2
    assert await store.get(a1) is None
    assert await store.get(a2) is None
    assert await store.get(b1) is not None
    assert await store.delete_user_sessions(1) == 0


async def test_session_expires(store: session.SessionStore) -> None:
    sid, _ = await store.create(1, ttl_seconds=1)
    assert await store.get(sid) is not None
    await asyncio.sleep(1.3)
    assert await store.get(sid) is None
