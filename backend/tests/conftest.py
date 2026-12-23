"""测试公共夹具。

测试配置显式构造，不读取真实 ``.env``，避免依赖本机环境。
"""

from collections.abc import AsyncIterator
from collections.abc import Callable
from typing import Any

from fastapi import FastAPI
import httpx
from pydantic import SecretStr
import pytest

from app.core import config as config_module
from app.main import create_app

# 集成测试夹具（需要真实 PostgreSQL / Redis，未配置时自动跳过）。
pytest_plugins = ["tests.integration_fixtures"]


def make_settings(
    env: str = "test", **app_overrides: Any
) -> config_module.Settings:
    """构造不依赖环境文件的测试配置。

    默认是“内核模式”：PostgreSQL 与 Redis 都未启用，单元测试不需要
    任何外部服务。集成测试夹具会自己构造带真实连接信息的配置。
    """
    return config_module.Settings(
        app=config_module.AppSettings(_env_file=None, env=env, **app_overrides),
        log=config_module.LogSettings(_env_file=None, dir=""),
        db=config_module.DatabaseSettings(_env_file=None, enabled=False),
        redis=config_module.RedisSettings(_env_file=None, enabled=False),
        auth=config_module.AuthSettings(_env_file=None, enabled=False),
        casdoor=config_module.CasdoorSettings(_env_file=None),
        scheduler=config_module.SchedulerSettings(
            _env_file=None, enabled=False
        ),
        llm=config_module.LlmSettings(
            _env_file=None,
            enabled=False,
            base_url="",
            api_key=SecretStr(""),
        ),
        analytics=config_module.AnalyticsSettings(
            _env_file=None, enabled=False
        ),
        analytics_db=config_module.AnalyticsDbSettings(_env_file=None),
    )


@pytest.fixture
def app_factory() -> Callable[..., FastAPI]:
    """返回可按需覆盖配置的应用工厂。"""

    def _factory(**kwargs: Any) -> FastAPI:
        return create_app(make_settings(**kwargs))

    return _factory


@pytest.fixture
async def client(
    app_factory: Callable[..., FastAPI],
) -> AsyncIterator[httpx.AsyncClient]:
    """默认测试应用的异步客户端。"""
    app = app_factory()
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://test"
    ) as test_client:
        yield test_client
