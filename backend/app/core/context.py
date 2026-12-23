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
client_ip_var: ContextVar[str] = ContextVar("client_ip", default="")
user_agent_var: ContextVar[str] = ContextVar("user_agent", default="")
actor_id_var: ContextVar[int | None] = ContextVar("actor_id", default=None)
actor_name_var: ContextVar[str] = ContextVar("actor_name", default="")
audit_app_var: ContextVar[object | None] = ContextVar("audit_app", default=None)


def get_request_id() -> str:
    """返回当前请求的 request_id，不在请求内时返回 ``-``。"""
    return request_id_var.get()


def get_client_ip() -> str:
    """返回当前请求的客户端 IP。"""
    return client_ip_var.get()


def get_user_agent() -> str:
    """返回当前请求的 User-Agent。"""
    return user_agent_var.get()


def get_actor_id() -> int | None:
    """返回当前操作人用户 ID；未登录时为 ``None``。"""
    return actor_id_var.get()


def get_actor_name() -> str:
    """返回当前操作人用户名；未登录时为空字符串。"""
    return actor_name_var.get()


def get_audit_app() -> object | None:
    """返回当前请求所属的 FastAPI 应用。"""
    return audit_app_var.get()
