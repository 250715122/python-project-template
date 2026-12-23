"""通用外部只读数据源：独立引擎 + 只读仓储，启动不做 DDL。"""

from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncEngine

from app.analytics.engine import check_engine
from app.analytics.repository import AnalyticsRepository


@dataclass(frozen=True)
class ReadOnlySource:
    """一个已挂到应用上的只读数据源。

    Attributes:
        name: 登记名，例如 ``analytics``。
        engine: 独立连接池。
        repository: 只暴露查询方法的仓储。
    """

    name: str
    engine: AsyncEngine
    repository: AnalyticsRepository

    async def check(self) -> None:
        """连通性检查。失败时抛出异常。"""
        await check_engine(self.engine)
