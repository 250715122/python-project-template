"""Loguru 配置，并接管标准 logging（Uvicorn、SQLAlchemy 等）。

约定：
    * 业务代码用 ``logger.info("x={}", x)`` 延迟格式化，不用 f-string。
    * 不记录密码、令牌、密钥。
    * 每条日志自动带 request_id。
"""

import inspect
import logging
from pathlib import Path
import sys
from types import FrameType
from typing import Any

from loguru import logger

from app.core import config as config_module
from app.core import context

_CONSOLE_FORMAT = (
    "<green>{time:YYYY-MM-DD HH:mm:ss.SSS}</green> "
    "| <level>{level: <8}</level> "
    "| <cyan>{name}:{function}:{line}</cyan> "
    "| {extra[request_id]} "
    "- <level>{message}</level>"
)
_FILE_FORMAT = (
    "{time:YYYY-MM-DD HH:mm:ss.SSS} | {level: <8} "
    "| {name}:{function}:{line} | {extra[request_id]} | {message}"
)
_INTERCEPTED = ("uvicorn", "uvicorn.error", "sqlalchemy")
# 访问日志由 AccessLogMiddleware 统一记录，关闭 Uvicorn 自带的避免重复。
_SILENCED = ("uvicorn.access",)


class InterceptHandler(logging.Handler):
    """把标准 logging 的记录转发给 Loguru。"""

    def emit(self, record: logging.LogRecord) -> None:
        """转发一条记录，保持原调用栈深度以便定位来源。"""
        try:
            level: str | int = logger.level(record.levelname).name
        except ValueError:
            level = record.levelno
        # 从当前帧起回溯，跳过 logging 模块自身的帧，定位真实调用处。
        frame: FrameType | None = inspect.currentframe()
        depth = 0
        while frame and (
            depth == 0 or frame.f_code.co_filename == logging.__file__
        ):
            frame = frame.f_back
            depth += 1
        logger.opt(depth=depth, exception=record.exc_info).log(
            level, record.getMessage()
        )


def _inject_request_id(record: Any) -> None:
    record["extra"]["request_id"] = context.get_request_id()


def setup_logging(settings: config_module.LogSettings) -> None:
    """按配置初始化日志。可重复调用，每次会重置已有输出。

    Args:
        settings: 日志配置。
    """
    logger.remove()
    logger.configure(patcher=_inject_request_id)

    if settings.json_format:
        logger.add(sys.stderr, level=settings.level, serialize=True)
    else:
        logger.add(
            sys.stderr,
            level=settings.level,
            format=_CONSOLE_FORMAT,
            colorize=True,
        )

    if settings.dir:
        log_dir = Path(settings.dir)
        log_dir.mkdir(parents=True, exist_ok=True)
        logger.add(
            log_dir / "app_{time:YYYY-MM-DD}.log",
            level=settings.level,
            format=_FILE_FORMAT,
            rotation="00:00",
            retention=f"{settings.retention_days} days",
            encoding="utf-8",
            enqueue=True,
            serialize=settings.json_format,
        )

    logging.basicConfig(handlers=[InterceptHandler()], level=0, force=True)
    for name in _INTERCEPTED:
        std_logger = logging.getLogger(name)
        std_logger.handlers = [InterceptHandler()]
        std_logger.propagate = False
    for name in _SILENCED:
        silenced = logging.getLogger(name)
        silenced.handlers = []
        silenced.propagate = False
