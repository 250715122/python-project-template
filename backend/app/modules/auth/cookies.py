"""会话 Cookie 的写入与清除。"""

from fastapi import Response

from app.core import config as config_module


def set_session_cookie(
    response: Response,
    settings: config_module.Settings,
    session_id: str,
    max_age: int | None = None,
) -> None:
    """写入 HttpOnly 会话 Cookie。

    Args:
        response: 当前响应。
        settings: 应用配置。
        session_id: 会话 ID。
        max_age: Cookie 有效期秒数；为空时用环境配置。
    """
    ttl = settings.auth.session_ttl_seconds if max_age is None else max_age
    response.set_cookie(
        key=settings.auth.cookie_name,
        value=session_id,
        max_age=ttl,
        httponly=True,
        samesite="lax",
        secure=settings.app.is_prod,
        path="/",
    )


def clear_session_cookie(
    response: Response, settings: config_module.Settings
) -> None:
    """清除会话 Cookie。"""
    response.delete_cookie(
        key=settings.auth.cookie_name,
        path="/",
        httponly=True,
        samesite="lax",
        secure=settings.app.is_prod,
    )
