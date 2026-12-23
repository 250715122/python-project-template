"""StarRocks 等外部只读数据源。"""

from app.analytics.datasource import ReadOnlySource
from app.analytics.repository import AnalyticsRepository

__all__ = ["AnalyticsRepository", "ReadOnlySource"]
