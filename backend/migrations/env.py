"""Alembic 异步迁移环境。

连接信息来自 ``DB_*`` 环境变量（与应用同一份配置）。需要迁移测试库时，
设置环境变量 ``ALEMBIC_TARGET=test`` 以使用 ``DB_TEST_NAME``。
"""

import asyncio
import os

from alembic import context
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import create_async_engine

from app.core import config as config_module
from app.db import registry
from app.db.base import Base

config = context.config

# 导入全部模型，使 Base.metadata 完整（autogenerate 依赖它）。
registry.import_all_models()
target_metadata = Base.metadata


def _database_name(settings: config_module.DatabaseSettings) -> str:
    """选择迁移目标库；目标为 test 时必须配置了测试库名。"""
    if os.environ.get("ALEMBIC_TARGET") == "test":
        if not settings.test_name:
            raise RuntimeError("ALEMBIC_TARGET=test 但未配置 DB_TEST_NAME")
        return settings.test_name
    if not settings.name:
        raise RuntimeError("未配置 DB_NAME")
    return settings.name


def run_migrations_offline() -> None:
    """离线模式：只生成 SQL，不连接数据库。"""
    settings = config_module.load_settings().db
    url = settings.url(_database_name(settings))
    context.configure(
        url=url.render_as_string(hide_password=False),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    """在已建立的连接上执行迁移。"""
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    """创建一次性引擎并执行迁移。"""
    settings = config_module.load_settings().db
    engine = create_async_engine(
        settings.url(_database_name(settings)),
        poolclass=pool.NullPool,
    )
    async with engine.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await engine.dispose()


def run_migrations_online() -> None:
    """在线模式：连接数据库执行迁移。"""
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
