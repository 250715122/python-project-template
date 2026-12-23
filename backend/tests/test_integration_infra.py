"""迁移、Redis、/ready 的集成测试。"""

import asyncio
import os
import subprocess
import sys

from fastapi import FastAPI
import httpx
import pytest
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core import redis as redis_module
from app.db import session as db_session

pytestmark = pytest.mark.integration


def _alembic(*args: str) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "ALEMBIC_TARGET": "test", "PYTHONUTF8": "1"}
    return subprocess.run(  # noqa: S603
        [sys.executable, "-m", "alembic", *args],
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


async def _tables(engine: AsyncEngine) -> set[str]:
    async with engine.connect() as conn:
        rows = await conn.execute(
            text("SELECT tablename FROM pg_tables WHERE schemaname='public'")
        )
        return {r[0] for r in rows}


async def test_migration_downgrade_and_upgrade(
    test_engine: AsyncEngine,
) -> None:
    """Downgrade base 能完整回退，再 upgrade 能恢复。"""
    assert "app_meta" in await _tables(test_engine)

    down = await asyncio.to_thread(_alembic, "downgrade", "base")
    assert down.returncode == 0, down.stderr
    assert "app_meta" not in await _tables(test_engine)

    up = await asyncio.to_thread(_alembic, "upgrade", "head")
    assert up.returncode == 0, up.stderr
    assert "app_meta" in await _tables(test_engine)


async def test_redis_lock_exclusive_and_released(test_redis: Redis) -> None:
    async with redis_module.distributed_lock(test_redis, "job", 10):
        with pytest.raises(redis_module.LockNotAcquiredError):
            async with redis_module.distributed_lock(test_redis, "job", 10):
                pass
    # 退出后锁已释放，可以再次获取。
    async with redis_module.distributed_lock(test_redis, "job", 10):
        pass
    assert await test_redis.exists("lock:job") == 0


async def test_redis_lock_only_owner_can_release(test_redis: Redis) -> None:
    """锁过期被他人获取后，原持有者退出不能误删新锁。"""
    async with redis_module.distributed_lock(test_redis, "k", 10):
        await test_redis.set("lock:k", "someone-else")
    # 退出时 token 不匹配，不应删除别人的锁。
    assert await test_redis.get("lock:k") == "someone-else"


async def test_redis_lock_expires(test_redis: Redis) -> None:
    async with redis_module.distributed_lock(test_redis, "ttl", 1):
        assert 0 < await test_redis.ttl("lock:ttl") <= 1


async def test_ready_ok(integration_client: httpx.AsyncClient) -> None:
    resp = await integration_client.get("/ready")
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["postgres"] == "ok"
    assert data["redis"] == "ok"
    assert data.get("analytics") in {"off", "ok"}


async def test_ready_503_when_redis_down(
    integration_app: FastAPI, integration_client: httpx.AsyncClient
) -> None:
    """Redis 不可达时 /ready 返回 503，且不泄露连接细节。"""
    broken = Redis(host="127.0.0.1", port=1, socket_connect_timeout=0.5)
    original = integration_app.state.redis
    integration_app.state.redis = broken
    try:
        resp = await integration_client.get("/ready")
    finally:
        integration_app.state.redis = original
        await broken.aclose()

    body = resp.json()
    assert resp.status_code == 503
    assert body["code"] == 5003
    assert body["data"]["postgres"] == "ok"
    assert body["data"]["redis"] == "down"
    assert "127.0.0.1" not in resp.text


async def test_ready_503_when_db_down(
    integration_app: FastAPI, integration_client: httpx.AsyncClient
) -> None:
    """PostgreSQL 不可达时 /ready 返回 503，恢复后自动恢复。"""
    good = integration_app.state.db_engine
    bad = db_session.create_engine(
        integration_app.state.settings.db.model_copy(
            update={"host": "127.0.0.1", "port": 1}
        )
    )
    integration_app.state.db_engine = bad
    try:
        down = await integration_client.get("/ready")
    finally:
        integration_app.state.db_engine = good
        await bad.dispose()
    assert down.status_code == 503
    down_data = down.json()["data"]
    assert down_data["postgres"] == "down"
    assert down_data["redis"] == "ok"

    recovered = await integration_client.get("/ready")
    assert recovered.status_code == 200
