"""应用工厂与 lifespan。

数据库引擎、Redis 连接等资源在 lifespan 中创建并挂到 ``app.state``，
不使用模块级可变全局变量（阶段 2 起接入）。
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from loguru import logger

from app.core import config as config_module
from app.core import exceptions
from app.core import logging as app_logging
from app.core import redis as redis_module
from app.db import session as db_session
from app.middleware import http as http_middleware
from app.modules.system import health


def create_app(
    settings: config_module.Settings | None = None,
) -> FastAPI:
    """创建 FastAPI 应用。

    Args:
        settings: 配置；为空时从环境变量加载。测试可传入覆盖值。

    Returns:
        配置好中间件、异常处理器与路由的应用。
    """
    settings = settings or config_module.load_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app_logging.setup_logging(settings.log)
        logger.info(
            "应用启动: name={} env={}", settings.app.name, settings.app.env
        )
        app.state.settings = settings
        # 资源在此创建并挂到 app.state；引擎与 Redis 都是惰性连接，
        # 依赖暂时不可用时应用仍能启动，由 /ready 反映状态。
        engine = db_session.create_engine(settings.db)
        app.state.db_engine = engine
        app.state.db_session_factory = db_session.create_session_factory(engine)
        app.state.redis = redis_module.create_redis(settings.redis)
        try:
            yield
        finally:
            await app.state.redis.aclose()
            await engine.dispose()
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
    return app
