"""只读数据源的独立引擎。

与业务主库隔离；启动与就绪只做连通性检查，不执行任何 DDL。
"""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlalchemy.ext.asyncio import create_async_engine

from app.core import config as config_module


def create_engine(
    db: config_module.AnalyticsDbSettings,
    analytics: config_module.AnalyticsSettings,
) -> AsyncEngine:
    """创建只读数据源异步引擎。

    Args:
        db: 连接配置。
        analytics: 连接池与查询保护配置。

    Returns:
        未连接的引擎，首次使用时才建立连接。
    """
    return create_async_engine(
        db.url(),
        pool_size=analytics.pool_size,
        max_overflow=analytics.max_overflow,
        pool_pre_ping=True,
        pool_recycle=1800,
        connect_args={"connect_timeout": 5},
    )


async def check_engine(engine: AsyncEngine) -> None:
    """探测只读数据源连通性，失败时抛出异常。

    Args:
        engine: 只读数据源引擎。
    """
    async with engine.connect() as conn:
        await conn.execute(text("SELECT 1"))
