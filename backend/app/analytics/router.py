"""只读数据源管理接口，仅管理员可访问。"""

from fastapi import APIRouter
from fastapi import Request

from app.analytics.repository import AnalyticsRepository
from app.analytics.schemas import AnalyticsPing
from app.analytics.schemas import AnalyticsStatus
from app.core import config as config_module
from app.core import exceptions
from app.core import response
from app.deps.auth import AdminUser

router = APIRouter(prefix="/api/analytics", tags=["analytics"])


def _repo(request: Request) -> AnalyticsRepository:
    repo = getattr(request.app.state, "analytics_repo", None)
    if not isinstance(repo, AnalyticsRepository):
        raise exceptions.BizException(
            exceptions.ErrorCode.SERVICE_UNAVAILABLE,
            "只读数据源未启用",
            http_status=503,
        )
    return repo


@router.get("/status", response_model=response.Resp[AnalyticsStatus])
async def status(
    request: Request, unused_admin: AdminUser
) -> response.Resp[AnalyticsStatus]:
    """返回查询保护参数，不回显连接信息。"""
    settings: config_module.Settings = request.app.state.settings
    _repo(request)
    analytics = settings.analytics
    cache_on = (
        getattr(request.app.state, "cache", None) is not None
        and analytics.cache_ttl > 0
    )
    return response.ok(
        AnalyticsStatus(
            enabled=True,
            query_timeout=analytics.query_timeout,
            max_rows=analytics.max_rows,
            slow_query_ms=analytics.slow_query_ms,
            cache_ttl=analytics.cache_ttl if cache_on else 0,
            cache_enabled=cache_on,
        )
    )


@router.get("/ping", response_model=response.Resp[AnalyticsPing])
async def ping(
    request: Request, unused_admin: AdminUser
) -> response.Resp[AnalyticsPing]:
    """用参数化 ``SELECT`` 探测只读数据源。"""
    row = await _repo(request).query_one(
        "SELECT :ok AS ok", {"ok": 1}, use_cache=False
    )
    value = 0 if row is None else int(row["ok"])
    return response.ok(AnalyticsPing(ok=value))
