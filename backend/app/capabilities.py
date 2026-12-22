"""能力登记表：``lifespan`` 与 ``/ready`` 只通过它认识各个能力。

新增能力（认证、定时任务、大模型等）时，在这里加一个工厂函数并写入
``build_capabilities``，其余代码无需改动。
"""

from fastapi import FastAPI

from app.core import capability
from app.core import config as config_module
from app.core import redis as redis_module
from app.db import session as db_session

POSTGRES = "postgres"
REDIS = "redis"


# ------------------------------------------------------------ PostgreSQL
def _validate_postgres(settings: config_module.Settings) -> None:
    db = settings.db
    missing = [
        name
        for name, value in (
            ("DB_HOST", db.host),
            ("DB_USER", db.user),
            ("DB_NAME", db.name),
        )
        if not value.strip()
    ]
    if missing:
        raise capability.CapabilityConfigError(
            "PostgreSQL 已启用但缺少配置: "
            + ", ".join(missing)
            + "（不需要数据库时请设置 DB_ENABLED=false）"
        )


async def _startup_postgres(
    app: FastAPI, settings: config_module.Settings
) -> None:
    # 引擎是惰性连接：数据库暂时不可用时应用仍能启动，由 /ready 反映。
    engine = db_session.create_engine(settings.db)
    app.state.db_engine = engine
    app.state.db_session_factory = db_session.create_session_factory(engine)


async def _shutdown_postgres(app: FastAPI) -> None:
    await app.state.db_engine.dispose()


async def _probe_postgres(app: FastAPI) -> None:
    await db_session.check_db(app.state.db_engine)


def _postgres(settings: config_module.Settings) -> capability.Capability:
    return capability.Capability(
        name=POSTGRES,
        enabled=settings.db.enabled,
        validate=_validate_postgres,
        startup=_startup_postgres,
        shutdown=_shutdown_postgres,
        probe=_probe_postgres,
    )


# ----------------------------------------------------------------- Redis
def _validate_redis(settings: config_module.Settings) -> None:
    if not settings.redis.host.strip():
        raise capability.CapabilityConfigError(
            "Redis 已启用但缺少配置: REDIS_HOST"
            "（不需要 Redis 时请设置 REDIS_ENABLED=false）"
        )


async def _startup_redis(
    app: FastAPI, settings: config_module.Settings
) -> None:
    app.state.redis = redis_module.create_redis(settings.redis)


async def _shutdown_redis(app: FastAPI) -> None:
    await app.state.redis.aclose()


async def _probe_redis(app: FastAPI) -> None:
    await redis_module.check_redis(app.state.redis)


def _redis(settings: config_module.Settings) -> capability.Capability:
    return capability.Capability(
        name=REDIS,
        enabled=settings.redis.enabled,
        validate=_validate_redis,
        startup=_startup_redis,
        shutdown=_shutdown_redis,
        probe=_probe_redis,
    )


def build_capabilities(
    settings: config_module.Settings,
) -> capability.CapabilityRegistry:
    """按配置构造能力登记表。登记顺序即启动顺序，关闭时反向。

    Args:
        settings: 应用配置。

    Returns:
        已校验依赖与配置的登记表。

    Raises:
        capability.CapabilityConfigError: 启用的能力配置不完整。
    """
    registry = capability.CapabilityRegistry(settings=settings)
    registry.capabilities = [_postgres(settings), _redis(settings)]
    registry.validate()
    return registry
