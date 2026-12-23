"""数据变更审计：按模型声明，在 flush 时收集，提交后入队。"""

from typing import Any

from sqlalchemy import event
from sqlalchemy import inspect as sa_inspect
from sqlalchemy.orm import Session

from app.audit import mask
from app.audit import runtime
from app.audit.writer import DataChangeEvent
from app.core import context

_SKIP_FIELDS = frozenset(
    {
        "created_at",
        "updated_at",
        "created_by",
        "updated_by",
        "password_hash",
        "last_login_at",
    }
)
_INFO_KEY = "audit_changes"


def register_listeners() -> None:
    """注册全局会话事件。重复调用是安全的。"""
    if event.contains(Session, "before_flush", _before_flush):
        return
    event.listen(Session, "before_flush", _before_flush)
    event.listen(Session, "after_commit", _after_commit)
    event.listen(Session, "after_rollback", _after_rollback)


def _audited(obj: object) -> bool:
    return bool(getattr(obj, "__audit__", False))


def _row_id(obj: object) -> str:
    value = getattr(obj, "id", "")
    return "" if value is None else str(value)


def _snapshot(obj: object) -> dict[str, Any]:
    mapper = sa_inspect(obj).mapper
    data: dict[str, Any] = {}
    for column in mapper.columns:
        key = column.key
        if key in _SKIP_FIELDS:
            continue
        data[key] = mask.mask_value(key, getattr(obj, key, None))
    return _mask_config_secret(obj, data)


def _before_flush(
    session: Session,
    unused_flush_context: object,
    unused_instances: object,
) -> None:
    if context.get_request_id() == context.NO_REQUEST_ID:
        return
    changes: list[DataChangeEvent] = session.info.setdefault(_INFO_KEY, [])
    for obj in session.new:
        if _audited(obj):
            changes.append(_event(obj, "insert", None, _snapshot(obj)))
    for obj in session.dirty:
        if not _audited(obj) or not session.is_modified(obj):
            continue
        before, after = _diff(obj)
        if before or after:
            action = "delete" if after.get("is_deleted") is True else "update"
            changes.append(_event(obj, action, before, after))
    for obj in session.deleted:
        if _audited(obj):
            changes.append(_event(obj, "delete", _snapshot(obj), None))


def _diff(obj: object) -> tuple[dict[str, Any], dict[str, Any]]:
    state = sa_inspect(obj)
    before: dict[str, Any] = {}
    after: dict[str, Any] = {}
    for attr in state.mapper.column_attrs:
        key = attr.key
        if key in _SKIP_FIELDS:
            continue
        history = state.attrs[key].history
        if not history.has_changes():
            continue
        old = history.deleted[0] if history.deleted else None
        new = history.added[0] if history.added else getattr(obj, key, None)
        before[key] = mask.mask_value(key, old)
        after[key] = mask.mask_value(key, new)
    return (
        _mask_config_secret(obj, before),
        _mask_config_secret(obj, after),
    )


def _mask_config_secret(obj: object, data: dict[str, Any]) -> dict[str, Any]:
    """大模型运行时配置含密文，审计只记已变更。"""
    table = str(getattr(obj, "__tablename__", ""))
    key = str(getattr(obj, "key", ""))
    if table == "system_config" and key == "llm.runtime" and "value" in data:
        data = dict(data)
        data["value"] = "***"
    return data


def _event(
    obj: object,
    action: str,
    before: dict[str, Any] | None,
    after: dict[str, Any] | None,
) -> DataChangeEvent:
    table = str(getattr(obj, "__tablename__", obj.__class__.__name__))
    row_id = _row_id(obj)
    summary = f"{table}#{row_id} {action}"
    return DataChangeEvent(
        table_name=table,
        row_id=row_id,
        action=action,
        actor_id=context.get_actor_id(),
        actor_name=context.get_actor_name(),
        before_data=before,
        after_data=after,
        request_id=context.get_request_id(),
        summary=summary,
    )


def _after_commit(session: Session) -> None:
    changes = session.info.pop(_INFO_KEY, [])
    app = context.get_audit_app()
    if not changes or app is None:
        return
    for item in changes:
        runtime.record_data_change(app, item)


def _after_rollback(session: Session) -> None:
    session.info.pop(_INFO_KEY, None)
