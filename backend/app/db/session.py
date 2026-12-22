"""主库异步引擎与请求级会话。

引擎和 sessionmaker 在 lifespan 中创建并挂到 ``app.state``，
不使用模块级可变全局变量。
"""

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends
from fastapi import Request
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlalchemy.ext.asyncio import create_async_engine

from app.core import config as config_module


def create_engine(
    settings: config_module.DatabaseSettings,
    database: str | None = None,
) -> AsyncEngine:
    """创建异步引擎。

    Args:
        settings: 主库配置。
        database: 覆盖库名，测试用。

    Returns:
        未连接的引擎，连接在首次使用时才建立。
    """
    return create_async_engine(
        settings.url(database),
        pool_size=settings.pool_size,
        max_overflow=settings.max_overflow,
        # 取连接前先探活，避免用到被服务端断开的连接。
        pool_pre_ping=True,
        pool_recycle=1800,
    )


def create_session_factory(
    engine: AsyncEngine,
) -> async_sessionmaker[AsyncSession]:
    """创建会话工厂。

    ``expire_on_commit=False``：提交后对象仍可读取，避免异步下
    隐式刷新触发懒加载而报错。
    """
    return async_sessionmaker(engine, expire_on_commit=False)


async def get_db(request: Request) -> AsyncIterator[AsyncSession]:
    """请求级会话依赖：正常结束提交，异常回滚。

    Args:
        request: 当前请求，用于取 ``app.state`` 中的会话工厂。

    Yields:
        绑定到本次请求的会话。
    """
    factory: async_sessionmaker[AsyncSession] = (
        request.app.state.db_session_factory
    )
    async with factory() as session:
        try:
            yield session
            await session.commit()
        except BaseException:
            await session.rollback()
            raise


DbSession = Annotated[AsyncSession, Depends(get_db)]


async def check_db(engine: AsyncEngine) -> None:
    """探测数据库连通性，失败时抛出异常。"""
    async with engine.connect() as conn:
        await conn.execute(text("SELECT 1"))
