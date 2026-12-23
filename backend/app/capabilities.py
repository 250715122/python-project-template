"""能力登记表：``lifespan`` 与 ``/ready`` 只通过它认识各个能力。

新增能力（认证、定时任务、大模型等）时，在这里加一个工厂函数并写入
``build_capabilities``，其余代码无需改动。
"""

from collections.abc import Awaitable

from fastapi import FastAPI
from loguru import logger
from sqlalchemy.exc import InterfaceError
from sqlalchemy.exc import OperationalError
from sqlalchemy.exc import SQLAlchemyError

from app.analytics.datasource import ReadOnlySource
from app.analytics.engine import check_engine
from app.analytics.engine import create_engine as create_analytics_engine
from app.analytics.repository import AnalyticsRepository
from app.audit import listeners as audit_listeners
from app.audit.writer import AuditWriter
from app.core import cache as cache_module
from app.core import capability
from app.core import config as config_module
from app.core import exceptions
from app.core import redis as redis_module
from app.db import session as db_session
from app.llm import ssrf
from app.llm.circuit import MemoryCircuitBreaker
from app.llm.circuit import RedisCircuitBreaker
from app.llm.config_store import LlmConfigStore
from app.llm.gateway import LlmGateway
from app.llm.log_writer import LlmLogWriter
from app.modules.auth import bootstrap as auth_bootstrap
from app.modules.auth.casdoor import CasdoorClient
from app.modules.auth.oidc_state import MemoryOidcStateStore
from app.modules.auth.oidc_state import RedisOidcStateStore
from app.modules.auth.password import validate_strength
from app.modules.system.config_service import ConfigService

POSTGRES = "postgres"
REDIS = "redis"
SYSTEM = "system"
AUTH = "auth"
LLM = "llm"
ANALYTICS = "analytics"

_DB_UNAVAILABLE = (OperationalError, InterfaceError, OSError, TimeoutError)


async def _run_db_init(label: str, action: Awaitable[None]) -> None:
    """执行启动期写库。数据库暂时不可用时跳过，由 ``/ready`` 反映。"""
    try:
        await action
    except _DB_UNAVAILABLE as exc:
        logger.warning(
            "{} 跳过：数据库暂时不可用，error={}",
            label,
            type(exc).__name__,
        )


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
    app.state.cache = cache_module.RedisCache(
        app.state.redis, settings.redis.cache_ttl
    )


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


# ----------------------------------------------------------------- Auth
def _validate_auth(settings: config_module.Settings) -> None:
    auth = settings.auth
    if auth.session_backend == "redis" and not settings.redis.enabled:
        raise capability.CapabilityConfigError(
            "AUTH_SESSION_BACKEND=redis 需要同时设置 REDIS_ENABLED=true"
        )
    if auth.provider == "casdoor":
        missing = [
            name
            for name, value in (
                ("CASDOOR_ENDPOINT", settings.casdoor.endpoint),
                ("CASDOOR_CLIENT_ID", settings.casdoor.client_id),
                (
                    "CASDOOR_CLIENT_SECRET",
                    settings.casdoor.client_secret.get_secret_value(),
                ),
            )
            if not str(value).strip()
        ]
        if missing:
            raise capability.CapabilityConfigError(
                "Casdoor 已启用但缺少配置: "
                + ", ".join(missing)
                + "（改用本地登录请设置 AUTH_PROVIDER=local）"
            )
        if settings.app.is_prod and not settings.casdoor.redirect_uri.strip():
            raise capability.CapabilityConfigError(
                "生产环境 AUTH_PROVIDER=casdoor 时必须配置 CASDOOR_REDIRECT_URI"
            )
    password = auth.admin_init_password.get_secret_value()
    if auth.admin_init_username.strip() and password:
        try:
            validate_strength(password)
        except ValueError as exc:
            raise capability.CapabilityConfigError(str(exc)) from exc


async def _startup_auth(app: FastAPI, settings: config_module.Settings) -> None:
    redis_client = getattr(app.state, "redis", None)
    app.state.session_store = auth_bootstrap.build_session_store(
        settings, redis_client
    )
    app.state.login_lockout = auth_bootstrap.build_lockout(
        settings, redis_client
    )
    if settings.auth.session_backend == "memory":
        logger.warning(
            "会话存储为 memory，仅限单进程开发与测试；"
            "多进程请设置 AUTH_SESSION_BACKEND=redis"
        )
    if settings.auth.provider == "casdoor":
        app.state.casdoor_client = CasdoorClient(settings.casdoor)
        if settings.auth.session_backend == "redis" and redis_client:
            app.state.oidc_state_store = RedisOidcStateStore(redis_client)
        else:
            app.state.oidc_state_store = MemoryOidcStateStore()
    await _run_db_init(
        "初始管理员",
        auth_bootstrap.ensure_init_admin(
            app.state.db_session_factory, settings
        ),
    )


async def _shutdown_auth(_app: FastAPI) -> None:
    return None


async def _probe_auth(app: FastAPI) -> None:
    settings: config_module.Settings = app.state.settings
    if settings.auth.provider == "casdoor":
        client: CasdoorClient = app.state.casdoor_client
        await client.probe()


def _auth(settings: config_module.Settings) -> capability.Capability:
    requires: tuple[str, ...] = (POSTGRES,)
    if settings.auth.session_backend == "redis":
        requires = (POSTGRES, REDIS)
    return capability.Capability(
        name=AUTH,
        enabled=settings.auth.enabled,
        requires=requires,
        validate=_validate_auth,
        startup=_startup_auth,
        shutdown=_shutdown_auth,
        probe=_probe_auth if settings.auth.provider == "casdoor" else None,
    )


# ---------------------------------------------------------------- System
async def _startup_system(
    app: FastAPI, settings: config_module.Settings
) -> None:
    factory = app.state.db_session_factory
    service = ConfigService(factory, settings)
    await _run_db_init("系统参数初始化", service.seed_missing())
    app.state.config_service = service
    writer = AuditWriter(factory)
    writer.start()
    app.state.audit_writer = writer
    audit_listeners.register_listeners()


async def _shutdown_system(app: FastAPI) -> None:
    writer = getattr(app.state, "audit_writer", None)
    if isinstance(writer, AuditWriter):
        await writer.stop()


def _system(settings: config_module.Settings) -> capability.Capability:
    return capability.Capability(
        name=SYSTEM,
        enabled=settings.db.enabled,
        requires=(POSTGRES,),
        startup=_startup_system,
        shutdown=_shutdown_system,
    )


# ------------------------------------------------------------------ LLM
def _validate_llm(settings: config_module.Settings) -> None:
    missing = [
        name
        for name, value in (
            ("LLM_BASE_URL", settings.llm.base_url),
            ("LLM_API_KEY", settings.llm.api_key.get_secret_value()),
            ("LLM_PRIMARY_MODEL", settings.llm.primary_model),
            ("APP_SECRET_KEY", settings.app.secret_key.get_secret_value()),
        )
        if not str(value).strip()
    ]
    if missing:
        raise capability.CapabilityConfigError(
            "大模型已启用但缺少配置: "
            + ", ".join(missing)
            + "（不需要大模型时请设置 LLM_ENABLED=false）"
        )


async def _startup_llm(app: FastAPI, settings: config_module.Settings) -> None:
    try:
        await ssrf.validate_base_url(
            settings.llm.base_url,
            allow_insecure=settings.llm.allow_insecure_url,
        )
    except exceptions.BizException as exc:
        raise capability.CapabilityConfigError(exc.msg) from exc
    factory = app.state.db_session_factory
    store = LlmConfigStore(factory, settings)
    await _run_db_init("大模型配置初始化", store.ensure_from_env())
    writer = LlmLogWriter(factory)
    writer.start()
    redis_client = getattr(app.state, "redis", None)
    if settings.redis.enabled and redis_client is not None:
        circuit: MemoryCircuitBreaker | RedisCircuitBreaker = (
            RedisCircuitBreaker(redis_client)
        )
    else:
        circuit = MemoryCircuitBreaker()
    app.state.llm_store = store
    app.state.llm_writer = writer
    app.state.llm_circuit = circuit
    app.state.llm_gateway = LlmGateway(store, circuit, writer)


async def _shutdown_llm(app: FastAPI) -> None:
    writer = getattr(app.state, "llm_writer", None)
    if isinstance(writer, LlmLogWriter):
        await writer.stop()


def _llm(settings: config_module.Settings) -> capability.Capability:
    return capability.Capability(
        name=LLM,
        enabled=settings.llm.enabled,
        requires=(POSTGRES, SYSTEM, AUTH),
        validate=_validate_llm,
        startup=_startup_llm,
        shutdown=_shutdown_llm,
    )


# ------------------------------------------------------------- Analytics
def _validate_analytics(settings: config_module.Settings) -> None:
    db = settings.analytics_db
    missing = [
        name
        for name, value in (
            ("ANALYTICS_DB_HOST", db.host),
            ("ANALYTICS_DB_USER", db.user),
            ("ANALYTICS_DB_NAME", db.name),
        )
        if not value.strip()
    ]
    if missing:
        raise capability.CapabilityConfigError(
            "只读数据源已启用但缺少配置: "
            + ", ".join(missing)
            + "（不需要只读数据源时请设置 ANALYTICS_ENABLED=false）"
        )


async def _startup_analytics(
    app: FastAPI, settings: config_module.Settings
) -> None:
    engine = create_analytics_engine(settings.analytics_db, settings.analytics)
    cache = getattr(app.state, "cache", None)
    cache_ttl = settings.analytics.cache_ttl if cache is not None else 0
    repo = AnalyticsRepository(
        engine,
        settings.analytics,
        cache=cache,
        cache_ttl=cache_ttl,
    )
    source = ReadOnlySource(name=ANALYTICS, engine=engine, repository=repo)
    app.state.analytics_engine = engine
    app.state.analytics_repo = repo
    sources = dict(getattr(app.state, "readonly_sources", {}))
    sources[ANALYTICS] = source
    app.state.readonly_sources = sources
    try:
        await source.check()
    except (OSError, TimeoutError, SQLAlchemyError) as exc:
        # 与主库一样：暂时连不上仍允许进程起来，由 /ready 反映。
        logger.warning("只读数据源启动探活失败: error={}", type(exc).__name__)


async def _shutdown_analytics(app: FastAPI) -> None:
    engine = getattr(app.state, "analytics_engine", None)
    if engine is not None:
        await engine.dispose()


async def _probe_analytics(app: FastAPI) -> None:
    await check_engine(app.state.analytics_engine)


def _analytics(settings: config_module.Settings) -> capability.Capability:
    return capability.Capability(
        name=ANALYTICS,
        enabled=settings.analytics.enabled,
        validate=_validate_analytics,
        startup=_startup_analytics,
        shutdown=_shutdown_analytics,
        probe=_probe_analytics,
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
    registry.capabilities = [
        _postgres(settings),
        _redis(settings),
        _system(settings),
        _auth(settings),
        _llm(settings),
        _analytics(settings),
    ]
    registry.validate()
    return registry
