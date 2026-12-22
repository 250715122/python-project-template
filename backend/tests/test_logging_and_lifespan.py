from collections.abc import Iterator
import json
import logging
from pathlib import Path
from typing import Any

import httpx
from loguru import logger
import pytest

from app.core import config as config_module
from app.core import context
from app.core import logging as app_logging
from app.main import create_app
from tests.conftest import make_settings


@pytest.fixture(autouse=True)
def _restore_logging() -> Iterator[None]:
    """每个用例结束后恢复默认日志，避免文件句柄残留。"""
    yield
    logger.remove()


def _log_settings(tmp_path: Path, **kwargs: Any) -> config_module.LogSettings:
    return config_module.LogSettings(
        _env_file=None, dir=str(tmp_path / "logs"), **kwargs
    )


async def test_lifespan_sets_up_logging_and_state() -> None:
    app = create_app(make_settings())
    async with app.router.lifespan_context(app):
        assert app.state.settings.app.env == "test"


def test_file_log_written_with_request_id(tmp_path: Path) -> None:
    app_logging.setup_logging(_log_settings(tmp_path))
    token = context.request_id_var.set("rid-file")
    try:
        logger.info("hello {}", "file")
    finally:
        context.request_id_var.reset(token)
    logger.complete()
    logger.remove()  # 刷新并关闭文件

    files = list((tmp_path / "logs").glob("app_*.log"))
    assert files
    content = files[0].read_text(encoding="utf-8")
    assert "rid-file" in content
    assert "hello file" in content


def test_json_log_is_valid_json(tmp_path: Path) -> None:
    app_logging.setup_logging(_log_settings(tmp_path, LOG_JSON=True))
    logger.info("json line")
    logger.complete()
    logger.remove()

    files = list((tmp_path / "logs").glob("app_*.log"))
    line = files[0].read_text(encoding="utf-8").strip().splitlines()[-1]
    assert json.loads(line)["record"]["message"] == "json line"


def test_standard_logging_intercepted(tmp_path: Path) -> None:
    app_logging.setup_logging(_log_settings(tmp_path))
    logging.getLogger("uvicorn.error").warning("from uvicorn")
    logging.getLogger("uvicorn.access").info("duplicate access line")
    logger.complete()
    logger.remove()

    files = list((tmp_path / "logs").glob("app_*.log"))
    content = files[0].read_text(encoding="utf-8")
    assert "from uvicorn" in content
    # 来源应指向调用处（本测试函数），而不是 logging 内部。
    assert "callHandlers" not in content
    assert "test_standard_logging_intercepted" in content
    # Uvicorn 自带访问日志已关闭，由 AccessLogMiddleware 统一记录。
    assert "duplicate access line" not in content


async def test_cors_allows_only_configured_origin() -> None:
    app = create_app(make_settings(cors_origins="http://ok.test"))
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://test"
    ) as c:
        ok = await c.get("/health", headers={"Origin": "http://ok.test"})
        bad = await c.get("/health", headers={"Origin": "http://evil.test"})
    assert ok.headers.get("access-control-allow-origin") == "http://ok.test"
    assert "access-control-allow-origin" not in bad.headers
