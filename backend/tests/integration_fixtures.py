"""集成测试夹具：独立测试库 + 独立 Redis DB + 事务回滚。

安全防线（任一不满足就拒绝运行，而不是静默连到业务库）：
    1. ``DB_TEST_NAME`` 必须配置，且库名含 ``test``（配置层已校验）。
    2. 测试库名不得等于业务库名 ``DB_NAME``。
    3. ``REDIS_TEST_DB`` 不得等于 ``REDIS_DB``（仅集成测试校验）。
    4. 未配置时，集成测试被跳过，单元测试不受影响。

库结构由 Alembic 迁移创建，不用 ``create_all``；因此迁移本身也被测到。
"""

from collections.abc import AsyncIterator
import os
import subprocess
import sys

from fastapi import FastAPI
import httpx
import pytest
import pytest_asyncio
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import config as config_module
from app.core import redis as redis_module
from app.db import session as db_session
from app.main import create_app


def _real_settings() -> config_module.Settings:
    """读取本机 ``.env``（含真实连接信息），仅集成测试使用。"""
    return config_module.load_settings()


def _require_test_db(settings: config_module.Settings) -> str:
    """校验并返回测试库名，不安全时直接失败。"""
    db = settings.db
    if not (db.host and db.user and db.test_name):
        pytest.skip("未配置 DB_HOST / DB_USER / DB_TEST_NAME，跳过集成测试")
    if "test" not in db.test_name.lower():
        pytest.fail(f"拒绝运行：测试库名 {db.test_name!r} 不含 test")
    if db.name and db.test_name == db.name:
        pytest.fail("拒绝运行：DB_TEST_NAME 与业务库 DB_NAME 相同")
    return db.test_name


def _require_test_redis(settings: config_module.Settings) -> None:
    """测试 Redis DB 编号不得与业务 DB 相同。"""
    redis = settings.redis
    if redis.test_db == redis.db:
        pytest.fail("拒绝运行：REDIS_TEST_DB 与 REDIS_DB 相同")


@pytest.fixture(scope="session")
def integration_settings() -> config_module.Settings:
    """通过安全校验的真实配置；校验失败则跳过 / 失败。"""
    settings = _real_settings()
    _require_test_db(settings)
    if not settings.redis.host:
        pytest.skip("未配置 REDIS_HOST，跳过集成测试")
    _require_test_redis(settings)
    return settings


@pytest.fixture(scope="session")
def migrated_test_db(
    integration_settings: config_module.Settings,
) -> str:
    """把测试库迁移到最新版本（用子进程，避免 Alembic 的事件循环冲突）。"""
    name = _require_test_db(integration_settings)
    env = {**os.environ, "ALEMBIC_TARGET": "test", "PYTHONUTF8": "1"}
    result = subprocess.run(  # noqa: S603
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    if result.returncode != 0:
        pytest.fail(f"测试库迁移失败:\n{result.stderr}")
    return name


@pytest_asyncio.fixture(scope="session")
async def test_engine(
    integration_settings: config_module.Settings,
    migrated_test_db: str,
) -> AsyncIterator[AsyncEngine]:
    """指向测试库的引擎。"""
    engine = db_session.create_engine(
        integration_settings.db, database=migrated_test_db
    )
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def db_session_rollback(
    test_engine: AsyncEngine,
) -> AsyncIterator[AsyncSession]:
    """事务内会话：用例里的 commit 只提交到外层事务，结束时整体回滚。

    使用 ``join_transaction_mode="create_savepoint"``：被测代码调用
    ``session.commit()`` 时只释放保存点，不会真正落库。
    """
    conn: AsyncConnection = await test_engine.connect()
    outer = await conn.begin()
    session = AsyncSession(
        bind=conn,
        expire_on_commit=False,
        join_transaction_mode="create_savepoint",
    )
    try:
        yield session
    finally:
        await session.close()
        await outer.rollback()
        await conn.close()


@pytest_asyncio.fixture
async def test_redis(
    integration_settings: config_module.Settings,
) -> AsyncIterator[Redis]:
    """指向测试 DB 编号的 Redis；用例前后清空该 DB。"""
    redis_settings = integration_settings.redis
    client = redis_module.create_redis(
        redis_settings, db=redis_settings.test_db
    )
    await client.flushdb()
    yield client
    await client.flushdb()
    await client.aclose()


@pytest_asyncio.fixture
async def integration_app(
    integration_settings: config_module.Settings,
    migrated_test_db: str,
) -> AsyncIterator[FastAPI]:
    """连接测试库与测试 Redis 的完整应用（含 lifespan）。"""
    settings = integration_settings.model_copy(deep=True)
    settings.db.enabled = True
    settings.db.name = migrated_test_db
    settings.redis.enabled = True
    settings.redis.db = settings.redis.test_db
    settings.auth.enabled = False
    settings.llm.enabled = False
    settings.log.dir = ""
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        yield app


@pytest_asyncio.fixture
async def integration_client(
    integration_app: FastAPI,
) -> AsyncIterator[httpx.AsyncClient]:
    """针对完整应用的客户端。"""
    transport = httpx.ASGITransport(
        app=integration_app, raise_app_exceptions=False
    )
    async with httpx.AsyncClient(
        transport=transport, base_url="http://test"
    ) as client:
        yield client
