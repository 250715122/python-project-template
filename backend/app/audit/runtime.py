"""审计运行时入口：从应用状态取写入器并投递事件。"""

from typing import Any

from fastapi import FastAPI
from fastapi import Request

from app.audit import mask
from app.audit.writer import AuditWriter
from app.audit.writer import DataChangeEvent
from app.audit.writer import LoginEvent
from app.audit.writer import OperationEvent
from app.core import context


def get_writer(app: FastAPI) -> AuditWriter | None:
    """取审计写入器；数据库未启用时返回 ``None``。"""
    writer = getattr(app.state, "audit_writer", None)
    if isinstance(writer, AuditWriter):
        return writer
    return None


def record_login(
    request: Request,
    *,
    username: str,
    user_id: int | None,
    method: str,
    success: bool,
    fail_reason: str = "",
) -> None:
    """记录一次登录尝试。写入失败不影响调用方。"""
    writer = get_writer(request.app)
    if writer is None:
        return
    writer.enqueue(
        LoginEvent(
            username=username,
            user_id=user_id,
            method=method,
            ip=context.get_client_ip(),
            user_agent=context.get_user_agent(),
            success=success,
            fail_reason=fail_reason,
            request_id=context.get_request_id(),
        )
    )


def record_operation(
    request: Request,
    *,
    module: str,
    action: str,
    params: dict[str, Any] | None = None,
    success: bool = True,
    error_msg: str = "",
    duration_ms: int = 0,
) -> None:
    """记录一次操作。"""
    writer = get_writer(request.app)
    if writer is None:
        return
    safe_params = mask.mask_mapping(params or {}) or {}
    writer.enqueue(
        OperationEvent(
            actor_id=context.get_actor_id(),
            actor_name=context.get_actor_name(),
            module=module,
            action=action,
            method=request.method,
            path=request.url.path,
            params=safe_params,
            success=success,
            error_msg=error_msg,
            duration_ms=duration_ms,
            request_id=context.get_request_id(),
            ip=context.get_client_ip(),
        )
    )


def record_data_change(app: object, event: DataChangeEvent) -> None:
    """记录一条数据变更。"""
    if not isinstance(app, FastAPI):
        return
    writer = get_writer(app)
    if writer is None:
        return
    writer.enqueue(event)
