"""运行时配置快照：用 APP_SECRET_KEY 加密后导出 / 导入。"""

import json
from typing import Any

from app.core import exceptions
from app.llm import crypto

_VERSION = 1


def dump_snapshot(secret: str, payload: dict[str, Any]) -> str:
    """把快照加密成可下载的密文。

    Args:
        secret: ``APP_SECRET_KEY``。
        payload: 明文快照。

    Returns:
        Fernet 密文。
    """
    body = {"version": _VERSION, **payload}
    text = json.dumps(body, ensure_ascii=False, separators=(",", ":"))
    return crypto.encrypt_secret(secret, text)


def load_snapshot(secret: str, token: str) -> dict[str, Any]:
    """解密并校验快照。

    Args:
        secret: ``APP_SECRET_KEY``。
        token: 导出得到的密文。

    Returns:
        快照字典。

    Raises:
        ValueError: 密文无法解密或结构不合法。
    """
    try:
        text = crypto.decrypt_secret(secret, token.strip())
    except exceptions.BizException as exc:
        raise ValueError("快照无法解密，请确认 APP_SECRET_KEY 一致") from exc
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError("快照内容不是合法 JSON") from exc
    if not isinstance(data, dict):
        raise ValueError("快照格式不正确")
    if int(data.get("version") or 0) != _VERSION:
        raise ValueError("快照版本不受支持")
    configs = data.get("configs")
    if not isinstance(configs, dict):
        raise ValueError("快照缺少 configs")
    return data
