"""应用工厂与 lifespan。

资源（数据库引擎、Redis 连接等）由各个能力在 lifespan 中创建并挂到
``app.state``，不使用模块级可变全局变量。哪些能力启用由配置决定，
见 ``app/capabilities.py``。
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from loguru import logger

from app import capabilities
from app.analytics.router import router as analytics_router
from app.audit.router import router as audit_router
from app.core import config as config_module
from app.core import exceptions
from app.core import logging as app_logging
from app.llm.router import router as llm_router
from app.middleware import http as http_middleware
from app.modules.auth.router import router as auth_router
from app.modules.auth.users_router import router as users_router
from app.modules.system import health
from app.modules.system.router import router as system_router


def create_app(
    settings: config_module.Settings | None = None,
) -> FastAPI:
    """创建 FastAPI 应用。

    Args:
        settings: 配置；为空时从环境变量加载。测试可传入覆盖值。

    Returns:
        配置好中间件、异常处理器与路由的应用。

    Raises:
        app.core.capability.CapabilityConfigError: 启用的能力配置不完整。
            在创建应用时就失败，而不是等到第一个请求。
    """
    settings = settings or config_module.load_settings()
    registry = capabilities.build_capabilities(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app_logging.setup_logging(settings.log)
        logger.info(
            "应用启动: name={} env={}", settings.app.name, settings.app.env
        )
        try:
            await registry.startup(app)
            yield
        finally:
            await registry.shutdown(app)
            logger.info("应用关闭")

    in_prod = settings.app.is_prod
    app = FastAPI(
        title=settings.app.name,
        lifespan=lifespan,
        # 生产环境不暴露接口文档。
        docs_url=None if in_prod else "/docs",
        redoc_url=None if in_prod else "/redoc",
        openapi_url=None if in_prod else "/openapi.json",
    )
    app.state.settings = settings
    app.state.capabilities = registry

    # add_middleware 后加入的在外层：RequestId 最外，访问日志次之。
    if settings.app.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.app.cors_origins,
            allow_credentials=True,
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
            allow_headers=["Content-Type", "X-CSRF-Token", "X-Request-ID"],
            expose_headers=["X-Request-ID"],
        )
    app.add_middleware(http_middleware.AccessLogMiddleware)
    app.add_middleware(http_middleware.RequestIdMiddleware)

    exceptions.register_exception_handlers(app)
    app.include_router(health.router)
    if settings.auth.enabled:
        app.include_router(auth_router)
        app.include_router(users_router)
        app.include_router(system_router)
        app.include_router(audit_router)
        # 大模型路由仅在能力启用时挂载。
        if settings.llm.enabled:
            app.include_router(llm_router)
        # 只读数据源默认只开放给管理员，且仅在能力启用时挂载。
        if settings.analytics.enabled:
            app.include_router(analytics_router)
    return app
