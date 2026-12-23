from collections.abc import Callable

from fastapi import FastAPI
import httpx
from pydantic import ValidationError
import pytest

from app.core import config as config_module
from tests.conftest import make_settings


def test_cors_origins_parsed_from_comma_string(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("APP_CORS_ORIGINS", "http://a.test, http://b.test")
    settings = config_module.AppSettings(_env_file=None)
    assert settings.cors_origins == ["http://a.test", "http://b.test"]


def test_cors_wildcard_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_CORS_ORIGINS", "*")
    with pytest.raises(ValidationError):
        config_module.AppSettings(_env_file=None)


def test_db_test_name_must_contain_test(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DB_TEST_NAME", "app_prod")
    with pytest.raises(ValidationError):
        config_module.DatabaseSettings(_env_file=None)

    monkeypatch.setenv("DB_TEST_NAME", "app_test")
    settings = config_module.DatabaseSettings(_env_file=None)
    assert settings.test_name == "app_test"


def test_redis_test_db_may_match_runtime_db(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("REDIS_DB", "15")
    monkeypatch.setenv("REDIS_TEST_DB", "15")
    settings = config_module.RedisSettings(_env_file=None)
    assert settings.db == 15
    assert settings.test_db == 15


def test_prod_requires_long_secret_key() -> None:
    with pytest.raises(ValidationError):
        make_settings(env="prod", secret_key="short")

    settings = make_settings(env="prod", secret_key="x" * 32)
    assert settings.app.is_prod


def test_secret_not_leaked_in_repr() -> None:
    settings = make_settings(secret_key="super-secret-value")
    assert "super-secret-value" not in repr(settings)


async def test_prod_disables_swagger(
    app_factory: Callable[..., FastAPI],
) -> None:
    app = app_factory(env="prod", secret_key="x" * 32)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://test"
    ) as c:
        assert (await c.get("/docs")).status_code == 404
        assert (await c.get("/openapi.json")).status_code == 404


async def test_dev_enables_swagger(client: httpx.AsyncClient) -> None:
    assert (await client.get("/docs")).status_code == 200
