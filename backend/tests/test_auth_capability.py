"""认证能力的配置校验：不连外部服务。"""

import pytest

from app import capabilities
from app.core import capability
from app.core import config as config_module
from app.main import create_app
from tests.conftest import make_settings


def _auth_settings(
    *,
    db: bool = True,
    redis: bool = False,
    backend: str = "memory",
    provider: str = "local",
    casdoor_endpoint: str = "",
) -> config_module.Settings:
    base = make_settings()
    return config_module.Settings(
        app=base.app,
        log=base.log,
        db=config_module.DatabaseSettings(
            _env_file=None,
            enabled=db,
            host="db.example" if db else "",
            user="u" if db else "",
            name="app" if db else "",
        ),
        redis=config_module.RedisSettings(
            _env_file=None,
            enabled=redis,
            host="redis.example" if redis else "",
        ),
        auth=config_module.AuthSettings(
            _env_file=None,
            enabled=True,
            provider=provider,
            session_backend=backend,
        ),
        casdoor=config_module.CasdoorSettings(
            _env_file=None,
            endpoint=casdoor_endpoint,
            client_id="id" if casdoor_endpoint else "",
            client_secret="secret" if casdoor_endpoint else "",
        ),
    )


def test_auth_disabled_does_not_mount_routes() -> None:
    app = create_app(make_settings())
    paths = {getattr(r, "path", "") for r in app.routes}
    assert "/api/auth/login" not in paths


def test_auth_requires_postgres() -> None:
    with pytest.raises(capability.CapabilityConfigError, match="postgres"):
        capabilities.build_capabilities(_auth_settings(db=False))


def test_redis_session_requires_redis_capability() -> None:
    with pytest.raises(capability.CapabilityConfigError, match="redis"):
        capabilities.build_capabilities(
            _auth_settings(backend="redis", redis=False)
        )


def test_casdoor_missing_config_fails() -> None:
    with pytest.raises(
        capability.CapabilityConfigError, match="CASDOOR_ENDPOINT"
    ):
        capabilities.build_capabilities(_auth_settings(provider="casdoor"))


def test_local_auth_with_postgres_ok() -> None:
    registry = capabilities.build_capabilities(_auth_settings())
    assert registry.is_enabled(capabilities.AUTH)
