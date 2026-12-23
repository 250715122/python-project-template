"""错误码、业务异常与全局异常处理器。

约定：未知异常只在日志中记录完整堆栈，响应里不暴露任何内部细节。
"""

from enum import IntEnum
from typing import Any

from fastapi import FastAPI
from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from loguru import logger
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core import context


class ErrorCode(IntEnum):
    """业务错误码。

    取值规则：1xxx 通用，2xxx 认证与权限，其余模块在对应阶段分段。
    """

    BAD_REQUEST = 1000
    VALIDATION_ERROR = 1001
    NOT_FOUND = 1004
    METHOD_NOT_ALLOWED = 1005
    CONFLICT = 1009
    TOO_MANY_REQUESTS = 1029
    UNAUTHORIZED = 2001
    FORBIDDEN = 2003
    CSRF_FAILED = 2004
    PASSWORD_CHANGE_REQUIRED = 2005
    ACCOUNT_LOCKED = 2006
    LLM_ERROR = 3001
    ANALYTICS_READONLY = 4001
    ANALYTICS_TIMEOUT = 4002
    ANALYTICS_ROW_LIMIT = 4003
    INTERNAL_ERROR = 5000
    SERVICE_UNAVAILABLE = 5003


class BizException(Exception):
    """可预期的业务异常，由全局处理器转成统一响应。

    Attributes:
        code: 业务错误码。
        msg: 面向用户的提示。
        http_status: HTTP 状态码。
        data: 附加数据（如字段级错误），可为空。
    """

    def __init__(
        self,
        code: ErrorCode,
        msg: str,
        http_status: int = 400,
        data: Any = None,
    ) -> None:
        """初始化业务异常。"""
        super().__init__(msg)
        self.code = code
        self.msg = msg
        self.http_status = http_status
        self.data = data


def _body(code: int, msg: str, data: Any = None) -> dict[str, Any]:
    return {
        "code": code,
        "msg": msg,
        "data": data,
        "request_id": context.get_request_id(),
    }


_HTTP_CODE_MAP: dict[int, ErrorCode] = {
    400: ErrorCode.BAD_REQUEST,
    401: ErrorCode.UNAUTHORIZED,
    403: ErrorCode.FORBIDDEN,
    404: ErrorCode.NOT_FOUND,
    405: ErrorCode.METHOD_NOT_ALLOWED,
    409: ErrorCode.CONFLICT,
    429: ErrorCode.TOO_MANY_REQUESTS,
}


async def _handle_biz(_request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, BizException)  # noqa: S101
    return JSONResponse(
        status_code=exc.http_status,
        content=_body(int(exc.code), exc.msg, exc.data),
    )


async def _handle_validation(_request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)  # noqa: S101
    errors = [
        {
            "field": ".".join(str(part) for part in err["loc"]),
            "msg": err["msg"],
        }
        for err in exc.errors()
    ]
    return JSONResponse(
        status_code=422,
        content=_body(int(ErrorCode.VALIDATION_ERROR), "参数错误", errors),
    )


async def _handle_http(_request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, StarletteHTTPException)  # noqa: S101
    code = _HTTP_CODE_MAP.get(exc.status_code, ErrorCode.BAD_REQUEST)
    return JSONResponse(
        status_code=exc.status_code,
        content=_body(int(code), str(exc.detail)),
        headers=getattr(exc, "headers", None),
    )


async def _handle_unknown(_request: Request, exc: Exception) -> JSONResponse:
    logger.opt(exception=exc).error("未处理的异常")
    return JSONResponse(
        status_code=500,
        content=_body(int(ErrorCode.INTERNAL_ERROR), "服务器内部错误"),
        # 500 由最外层中间件生成，不经过 RequestIdMiddleware 的响应包装。
        headers={context.REQUEST_ID_HEADER: context.get_request_id()},
    )


def register_exception_handlers(app: FastAPI) -> None:
    """向应用注册全部异常处理器。"""
    app.add_exception_handler(BizException, _handle_biz)
    app.add_exception_handler(RequestValidationError, _handle_validation)
    app.add_exception_handler(StarletteHTTPException, _handle_http)
    app.add_exception_handler(Exception, _handle_unknown)
