"""只读数据源接口的响应模型。"""

from pydantic import BaseModel


class AnalyticsStatus(BaseModel):
    """管理员可见的只读数据源状态。"""

    enabled: bool
    query_timeout: float
    max_rows: int
    slow_query_ms: int
    cache_ttl: int
    cache_enabled: bool


class AnalyticsPing(BaseModel):
    """连通性探测结果。"""

    ok: int
