"""健康检查：``/health`` 存活，``/ready`` 就绪。"""

from fastapi import APIRouter

from app.core import response

router = APIRouter(tags=["health"])


@router.get("/health", response_model=response.Resp[dict[str, str]])
async def health() -> response.Resp[dict[str, str]]:
    """存活检查：进程能响应即返回成功。"""
    return response.ok({"status": "alive"})


@router.get("/ready", response_model=response.Resp[dict[str, str]])
async def ready() -> response.Resp[dict[str, str]]:
    """就绪检查。阶段 2 接入 DB / Redis 后改为真实探测。"""
    return response.ok({"status": "ready"})
