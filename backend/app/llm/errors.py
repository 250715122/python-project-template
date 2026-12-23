"""大模型错误分类。"""

from dataclasses import dataclass

import httpx2
from openai import APIConnectionError
from openai import APIStatusError
from openai import APITimeoutError
from openai import AuthenticationError
from openai import RateLimitError

_TOO_LONG = ("context", "too long", "maximum", "length limit", "max_tokens")
_QUOTA = ("quota", "insufficient", "balance", "额度", "余额", "配额", "billing")
_HTTP_BAD_REQUEST = 400
_HTTP_UNAUTHORIZED = 401
_HTTP_PAYMENT = 402
_HTTP_FORBIDDEN = 403
_HTTP_RATE_LIMIT = 429
_HTTP_SERVER_ERROR = 500
SWITCHABLE = frozenset(
    {"timeout", "network", "rate_limit", "server_5xx", "empty"}
)


@dataclass(frozen=True)
class ClassifiedError:
    """分类后的调用错误。

    Attributes:
        kind: 错误类型。
        message: 面向日志的说明，不含密钥。
        retryable: 是否允许切换到备用。
        http_status: HTTP 状态码，可空。
    """

    kind: str
    message: str
    retryable: bool
    http_status: int | None = None


def classify_exception(exc: BaseException) -> ClassifiedError:
    """把 SDK / 网络异常分成规划中的错误类型。

    Args:
        exc: 原始异常。

    Returns:
        分类结果。
    """
    classified = _from_sdk(exc)
    if classified is not None:
        return classified
    if isinstance(exc, httpx2.TimeoutException):
        return ClassifiedError("timeout", "调用超时", True)
    if isinstance(exc, httpx2.NetworkError):
        return ClassifiedError("network", "网络错误", True)
    return ClassifiedError("error", type(exc).__name__, False)


def _from_sdk(exc: BaseException) -> ClassifiedError | None:
    if isinstance(exc, APITimeoutError):
        return ClassifiedError("timeout", "调用超时", True)
    if isinstance(exc, RateLimitError):
        return ClassifiedError("rate_limit", "触发限流", True, _HTTP_RATE_LIMIT)
    if isinstance(exc, AuthenticationError):
        return ClassifiedError("auth", "鉴权失败", False, _HTTP_UNAUTHORIZED)
    if isinstance(exc, APIConnectionError):
        return ClassifiedError("network", "网络错误", True)
    if isinstance(exc, APIStatusError):
        return classify_http(exc.status_code, str(exc))
    return None


def classify_http(status: int, body: str) -> ClassifiedError:
    """按 HTTP 状态和响应摘要分类。"""
    low = body.lower()
    if status in {_HTTP_UNAUTHORIZED, _HTTP_FORBIDDEN}:
        return ClassifiedError("auth", "鉴权失败", False, status)
    if status == _HTTP_PAYMENT or any(hint in low for hint in _QUOTA):
        return ClassifiedError("quota", "额度不足", False, status)
    if status == _HTTP_RATE_LIMIT:
        return ClassifiedError("rate_limit", "触发限流", True, status)
    if status == _HTTP_BAD_REQUEST and any(hint in low for hint in _TOO_LONG):
        return ClassifiedError("too_long", "上下文过长", False, status)
    if status >= _HTTP_SERVER_ERROR:
        return ClassifiedError("server_5xx", "服务端错误", True, status)
    return ClassifiedError("bad_request", f"HTTP {status}", False, status)


def empty_response() -> ClassifiedError:
    """模型返回空内容。"""
    return ClassifiedError("empty", "模型返回为空", True)
