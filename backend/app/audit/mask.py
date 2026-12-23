"""审计字段脱敏与截断。"""

from typing import Any

_SENSITIVE_PARTS = (
    "password",
    "passwd",
    "secret",
    "token",
    "authorization",
    "cookie",
    "csrf",
    "api_key",
    "apikey",
    "hash",
)
_MAX_TEXT = 2000
_MASK = "***"


def is_sensitive_key(key: str) -> bool:
    """字段名是否属于敏感信息。"""
    lowered = key.lower()
    return any(part in lowered for part in _SENSITIVE_PARTS)


def mask_value(key: str, value: Any) -> Any:
    """按字段名脱敏，并截断过长文本。

    Args:
        key: 字段名。
        value: 原始值。

    Returns:
        可安全写入审计日志的值。
    """
    if is_sensitive_key(key):
        return _MASK
    return truncate_value(value)


def truncate_value(value: Any) -> Any:
    """递归截断字符串与容器，避免单条日志过大。"""
    if isinstance(value, str):
        if len(value) <= _MAX_TEXT:
            return value
        return value[:_MAX_TEXT] + "...(truncated)"
    if isinstance(value, dict):
        return {
            str(key): mask_value(str(key), item) for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [truncate_value(item) for item in value[:50]]
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    return truncate_value(str(value))


def mask_mapping(data: dict[str, Any] | None) -> dict[str, Any] | None:
    """脱敏一个字典；``None`` 原样返回。"""
    if data is None:
        return None
    return {
        str(key): mask_value(str(key), value) for key, value in data.items()
    }
