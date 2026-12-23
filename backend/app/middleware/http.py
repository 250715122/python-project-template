"""纯 ASGI 中间件：request_id 与访问日志。

不用 ``BaseHTTPMiddleware``：它会破坏 ContextVar 传播，并且对
流式响应（SSE）有额外缓冲与取消问题。
"""

import time
import uuid

from loguru import logger
from starlette.datastructures import Headers
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp
from starlette.types import Message
from starlette.types import Receive
from starlette.types import Scope
from starlette.types import Send

from app.core import context

SLOW_THRESHOLD_SECONDS = 1.5
_MAX_REQUEST_ID_LENGTH = 64


def _valid_request_id(value: str | None) -> str | None:
    """只接受短且仅含安全字符的请求 ID，防止日志注入。"""
    if not value or len(value) > _MAX_REQUEST_ID_LENGTH:
        return None
    allowed = all(ch.isalnum() or ch in "-_." for ch in value)
    return value if allowed else None


class RequestIdMiddleware:
    """生成或透传 ``X-Request-ID``，写入上下文与响应头。"""

    def __init__(self, app: ASGIApp) -> None:
        """初始化。"""
        self.app = app

    async def __call__(
        self, scope: Scope, receive: Receive, send: Send
    ) -> None:
        """处理一次 ASGI 调用。"""
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return

        incoming = Headers(scope=scope).get(context.REQUEST_ID_HEADER)
        request_id = _valid_request_id(incoming) or uuid.uuid4().hex
        token = context.request_id_var.set(request_id)
        headers = Headers(scope=scope)
        client = scope.get("client")
        ip = client[0] if isinstance(client, (list, tuple)) and client else ""
        ip_token = context.client_ip_var.set(str(ip)[:64])
        ua_token = context.user_agent_var.set(
            (headers.get("user-agent") or "")[:300]
        )
        actor_token = context.actor_id_var.set(None)
        name_token = context.actor_name_var.set("")
        app_token = context.audit_app_var.set(scope.get("app"))

        async def send_with_id(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers[context.REQUEST_ID_HEADER] = request_id
            await send(message)

        # 未捕获的异常由 Starlette 最外层的 ServerErrorMiddleware 处理，
        # 它在本中间件退出之后才生成 500 响应，仍需读取 request_id。
        # 因此异常路径不重置上下文（每个请求在独立任务中，不会串值）。
        await self.app(scope, receive, send_with_id)
        context.audit_app_var.reset(app_token)
        context.actor_name_var.reset(name_token)
        context.actor_id_var.reset(actor_token)
        context.user_agent_var.reset(ua_token)
        context.client_ip_var.reset(ip_token)
        context.request_id_var.reset(token)


class AccessLogMiddleware:
    """记录方法、路径、状态码、耗时；慢请求标记 SLOW。

    不记录请求体与查询参数，避免泄露敏感信息。
    """

    def __init__(self, app: ASGIApp) -> None:
        """初始化。"""
        self.app = app

    async def __call__(
        self, scope: Scope, receive: Receive, send: Send
    ) -> None:
        """处理一次 ASGI 调用。"""
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        start = time.perf_counter()
        status_code = 500

        async def send_capture(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, send_capture)
        finally:
            elapsed = time.perf_counter() - start
            tag = "SLOW " if elapsed > SLOW_THRESHOLD_SECONDS else ""
            logger.info(
                "{}{} {} -> {} {:.1f}ms",
                tag,
                scope["method"],
                scope["path"],
                status_code,
                elapsed * 1000,
            )
