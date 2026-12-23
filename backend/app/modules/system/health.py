"""健康检查：``/health`` 存活，``/ready`` 就绪。

``/ready`` 只探测**已启用**的能力；未启用但带探测的能力标为
``off``。全部未启用时也返回 200，这样仅运行内核的模板同样能
通过就绪检查。``off`` 不视为失败。
"""

import asyncio
from collections.abc import Awaitable
from collections.abc import Callable

from fastapi import APIRouter
from fastapi import FastAPI
from fastapi import Request
from fastapi.responses import JSONResponse
from loguru import logger

from app.core import capability
from app.core import context
from app.core import exceptions
from app.core import response

router = APIRouter(tags=["health"])

# 探测整体超时：一个挂掉的依赖不能把 /ready 拖住。
_PROBE_TIMEOUT_SECONDS = 5.0


@router.get("/health", response_model=response.Resp[dict[str, str]])
async def health() -> response.Resp[dict[str, str]]:
    """存活检查：进程能响应即返回成功。"""
    return response.ok({"status": "alive"})


async def _probe(
    app: FastAPI,
    name: str,
    probe: Callable[[FastAPI], Awaitable[None]],
) -> tuple[str, bool]:
    try:
        await asyncio.wait_for(probe(app), _PROBE_TIMEOUT_SECONDS)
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
    """就绪检查：所有已启用的能力都连通才返回 200，否则 503。"""
    registry: capability.CapabilityRegistry = request.app.state.capabilities
    probes = [
        _probe(request.app, cap.name, cap.probe)
        for cap in registry.enabled()
        if cap.probe is not None
    ]
    results = await asyncio.gather(*probes)
    status = {name: "ok" if good else "down" for name, good in results}
    for cap in registry.capabilities:
        if not cap.enabled and cap.probe is not None:
            status[cap.name] = "off"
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
