"""可插拔能力的单元测试：不需要任何外部服务。"""

from collections.abc import Callable

from fastapi import FastAPI
import httpx
import pytest

from app import capabilities
from app.core import capability
from app.core import config as config_module
from app.main import create_app
from tests.conftest import make_settings


def _settings(
    *, db_enabled: bool = False, redis_enabled: bool = False
) -> config_module.Settings:
    """内核模式配置（DB / Redis 默认都不启用，且不填任何连接信息）。"""
    base = make_settings()
    return config_module.Settings(
        app=base.app,
        log=base.log,
        db=config_module.DatabaseSettings(_env_file=None, enabled=db_enabled),
        redis=config_module.RedisSettings(
            _env_file=None, enabled=redis_enabled
        ),
        auth=config_module.AuthSettings(_env_file=None, enabled=False),
    )


# ---------------------------------------------------------- 内核模式
async def test_core_only_app_starts_and_is_ready(
    app_factory: Callable[..., FastAPI],
) -> None:
    """什么外部服务都不配，应用照样启动，/ready 也是 200。"""
    app = app_factory()
    transport = httpx.ASGITransport(app=app)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            ready = await client.get("/ready")
    assert ready.status_code == 200
    assert ready.json()["data"] == {}


async def test_disabled_capabilities_create_no_resources(
    app_factory: Callable[..., FastAPI],
) -> None:
    app = app_factory()
    async with app.router.lifespan_context(app):
        assert not hasattr(app.state, "db_engine")
        assert not hasattr(app.state, "db_session_factory")
        assert not hasattr(app.state, "redis")


# ------------------------------------------------- 启用但配置不全
def test_enabled_postgres_without_config_fails_at_creation() -> None:
    settings = _settings(db_enabled=True)
    with pytest.raises(capability.CapabilityConfigError) as exc:
        capabilities.build_capabilities(settings)
    message = str(exc.value)
    assert "DB_HOST" in message
    assert "DB_ENABLED=false" in message  # 提示如何关闭


def test_enabled_redis_without_host_fails() -> None:
    settings = _settings(redis_enabled=True)
    with pytest.raises(capability.CapabilityConfigError, match="REDIS_HOST"):
        capabilities.build_capabilities(settings)


def test_create_app_fails_fast_not_at_first_request() -> None:
    """缺配置在创建应用时就失败，不会拖到 lifespan 或请求时。"""
    with pytest.raises(capability.CapabilityConfigError):
        create_app(_settings(db_enabled=True))


def test_only_enabled_capabilities_are_validated() -> None:
    """未启用的能力即使配置为空也不报错。"""
    registry = capabilities.build_capabilities(_settings())
    assert registry.enabled() == []
    assert not registry.is_enabled(capabilities.POSTGRES)


# -------------------------------------------------- 注册表行为
async def test_dependency_on_disabled_capability_rejected() -> None:
    registry = capability.CapabilityRegistry(settings=_settings())
    registry.capabilities = [
        capability.Capability(name="base", enabled=False),
        capability.Capability(name="child", enabled=True, requires=("base",)),
    ]
    with pytest.raises(capability.CapabilityConfigError, match="依赖"):
        registry.validate()


async def test_startup_order_and_reverse_shutdown() -> None:
    order: list[str] = []

    def make(name: str, enabled: bool = True) -> capability.Capability:
        async def start(_app: FastAPI, _s: config_module.Settings) -> None:
            order.append(f"start:{name}")

        async def stop(_app: FastAPI) -> None:
            order.append(f"stop:{name}")

        return capability.Capability(
            name=name, enabled=enabled, startup=start, shutdown=stop
        )

    registry = capability.CapabilityRegistry(settings=_settings())
    registry.capabilities = [make("a"), make("b", enabled=False), make("c")]
    app = FastAPI()
    await registry.startup(app)
    await registry.shutdown(app)
    assert order == ["start:a", "start:c", "stop:c", "stop:a"]


async def test_one_shutdown_failure_does_not_block_others() -> None:
    stopped: list[str] = []

    async def bad_stop(_app: FastAPI) -> None:
        raise RuntimeError("boom")

    async def good_stop(_app: FastAPI) -> None:
        stopped.append("good")

    registry = capability.CapabilityRegistry(settings=_settings())
    registry.capabilities = [
        capability.Capability(name="good", enabled=True, shutdown=good_stop),
        capability.Capability(name="bad", enabled=True, shutdown=bad_stop),
    ]
    app = FastAPI()
    await registry.startup(app)
    await registry.shutdown(app)  # 反向：先 bad 抛错，再 good
    assert stopped == ["good"]


async def test_ready_only_probes_enabled(
    app_factory: Callable[..., FastAPI],
) -> None:
    """只有启用且带探测的能力才出现在 /ready 里。"""
    app = app_factory()
    probed: list[str] = []

    async def probe_on(_app: FastAPI) -> None:
        probed.append("on")

    async def probe_off(_app: FastAPI) -> None:
        probed.append("off")

    registry: capability.CapabilityRegistry = app.state.capabilities
    registry.capabilities = [
        capability.Capability(name="on", enabled=True, probe=probe_on),
        capability.Capability(name="off", enabled=False, probe=probe_off),
    ]
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://test"
    ) as client:
        resp = await client.get("/ready")
    assert resp.json()["data"] == {"on": "ok"}
    assert probed == ["on"]
