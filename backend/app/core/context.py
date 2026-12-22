"""请求级上下文变量。

仅保存与单次请求绑定的值，由 ASGI 中间件写入。每个请求运行在独立的
任务上下文中，因此 ContextVar 不会在并发请求间串值。
"""

from contextvars import ContextVar

REQUEST_ID_HEADER = "X-Request-ID"
NO_REQUEST_ID = "-"

request_id_var: ContextVar[str] = ContextVar(
    "request_id", default=NO_REQUEST_ID
)


def get_request_id() -> str:
    """返回当前请求的 request_id，不在请求内时返回 ``-``。"""
    return request_id_var.get()
