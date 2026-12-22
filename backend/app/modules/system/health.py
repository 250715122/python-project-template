"""健康检查：``/health`` 存活，``/ready`` 就绪（探测 DB 与 Redis）。"""

import asyncio
from collections.abc import Coroutine
from typing import Any

from fastapi import APIRouter
from fastapi import Request
from fastapi.responses import JSONResponse
from loguru import logger
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core import context
from app.core import exceptions
from app.core import redis as redis_module
from app.core import response
from app.db import session as db_session

router = APIRouter(tags=["health"])

# 探测整体超时：一个挂掉的依赖不能把 /ready 拖住。
_PROBE_TIMEOUT_SECONDS = 5.0


@router.get("/health", response_model=response.Resp[dict[str, str]])
async def health() -> response.Resp[dict[str, str]]:
    """存活检查：进程能响应即返回成功。"""
    return response.ok({"status": "alive"})


async def _probe(
    name: str, coro: Coroutine[Any, Any, None]
) -> tuple[str, bool]:
    try:
        await asyncio.wait_for(coro, _PROBE_TIMEOUT_SECONDS)
    except Exception as exc:  # noqa: BLE001
        # 只记录异常类型，不回显连接串；细节在 DEBUG 才输出。
        logger.warning(
            "就绪检查失败: dep={} error={}", name, type(exc).__name__
        )
        logger.opt(exception=exc).debug("就绪检查失败详情: dep={}", name)
        return name, False
    return name, True


@router.get("/ready", response_model=response.Resp[dict[str, str]])
async def ready(
    request: Request,
) -> JSONResponse | response.Resp[dict[str, str]]:
    """就绪检查：DB 与 Redis 都连通才返回 200，否则 503。"""
    engine: AsyncEngine = request.app.state.db_engine
    results = await asyncio.gather(
        _probe("postgres", db_session.check_db(engine)),
        _probe("redis", redis_module.check_redis(request.app.state.redis)),
    )
    status = {name: "ok" if good else "down" for name, good in results}
    if all(good for _, good in results):
        return response.ok(status)
    return JSONResponse(
        status_code=503,
        content={
            "code": int(exceptions.ErrorCode.SERVICE_UNAVAILABLE),
            "msg": "依赖服务不可用",
            "data": status,
            "request_id": context.get_request_id(),
        },
    )
