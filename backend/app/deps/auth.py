"""认证相关依赖：会话、当前用户、管理员、CSRF、数据权限上下文。"""

from typing import Annotated

from fastapi import Depends
from fastapi import Request

from app.core import config as config_module
from app.core import context
from app.core import exceptions
from app.db.repository import DataScope
from app.db.session import DbSession
from app.modules.auth.models import Role
from app.modules.auth.models import User
from app.modules.auth.repository import UserRepository
from app.modules.auth.session import SessionData
from app.modules.auth.session import SessionStore

CSRF_HEADER = "X-CSRF-Token"
_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
_PASSWORD_CHANGE_PATHS = frozenset(
    {
        "/api/auth/me",
        "/api/auth/change-password",
        "/api/auth/logout",
        "/api/auth/status",
    }
)


def get_settings(request: Request) -> config_module.Settings:
    """取应用配置。"""
    settings: config_module.Settings = request.app.state.settings
    return settings


def get_session_store(request: Request) -> SessionStore:
    """取会话存储。"""
    store: SessionStore = request.app.state.session_store
    return store


async def get_session_data(
    request: Request,
    store: Annotated[SessionStore, Depends(get_session_store)],
    settings: Annotated[config_module.Settings, Depends(get_settings)],
) -> SessionData:
    """从 Cookie 读取会话；缺失或过期返回 401。"""
    session_id = request.cookies.get(settings.auth.cookie_name)
    if not session_id:
        raise exceptions.BizException(
            exceptions.ErrorCode.UNAUTHORIZED, "未登录", http_status=401
        )
    data = await store.get(session_id)
    if data is None:
        raise exceptions.BizException(
            exceptions.ErrorCode.UNAUTHORIZED,
            "会话已失效，请重新登录",
            http_status=401,
        )
    request.state.session_id = session_id
    request.state.session_data = data
    return data


async def get_current_user(
    request: Request,
    db: DbSession,
    store: Annotated[SessionStore, Depends(get_session_store)],
    data: Annotated[SessionData, Depends(get_session_data)],
) -> User:
    """当前登录用户。停用或不存在视为未登录，并清掉该会话。

    首次登录必须改密时，除白名单路径外一律拒绝。
    """
    repo = UserRepository(db)
    user = await repo.get(data.user_id)
    if user is None or not user.is_active:
        session_id = getattr(request.state, "session_id", "")
        if session_id:
            await store.delete(session_id)
        raise exceptions.BizException(
            exceptions.ErrorCode.UNAUTHORIZED,
            "会话已失效，请重新登录",
            http_status=401,
        )
    if user.must_change_password and request.url.path not in (
        _PASSWORD_CHANGE_PATHS
    ):
        raise exceptions.BizException(
            exceptions.ErrorCode.PASSWORD_CHANGE_REQUIRED,
            "请先修改初始密码",
            http_status=403,
        )
    context.actor_id_var.set(user.id)
    context.actor_name_var.set(user.username)
    return user


async def require_admin(
    user: Annotated[User, Depends(get_current_user)],
) -> User:
    """要求管理员角色。"""
    if user.role != Role.ADMIN.value:
        raise exceptions.BizException(
            exceptions.ErrorCode.FORBIDDEN, "需要管理员权限", http_status=403
        )
    return user


async def verify_csrf(
    request: Request,
    data: Annotated[SessionData, Depends(get_session_data)],
) -> None:
    """非安全方法必须带与会话匹配的 CSRF Token。"""
    if request.method in _SAFE_METHODS:
        return
    token = request.headers.get(CSRF_HEADER, "")
    if not token or token != data.csrf_token:
        raise exceptions.BizException(
            exceptions.ErrorCode.CSRF_FAILED,
            "CSRF 校验失败",
            http_status=403,
        )


def get_data_scope(
    user: Annotated[User, Depends(get_current_user)],
) -> DataScope:
    """给仓储用的数据权限上下文。"""
    return DataScope(user_id=user.id, is_admin=user.role == Role.ADMIN.value)


CurrentUser = Annotated[User, Depends(get_current_user)]
AdminUser = Annotated[User, Depends(require_admin)]
CsrfProtect = Annotated[None, Depends(verify_csrf)]
Scope = Annotated[DataScope, Depends(get_data_scope)]
AppSettings = Annotated[config_module.Settings, Depends(get_settings)]
Store = Annotated[SessionStore, Depends(get_session_store)]
Session = Annotated[SessionData, Depends(get_session_data)]
