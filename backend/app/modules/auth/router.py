"""认证接口：状态、本地登录、SSO、回调、当前用户、改密、登出。"""

import base64
import hashlib
import secrets
from typing import Any
from urllib.parse import quote
from urllib.parse import urlparse

from fastapi import APIRouter
from fastapi import Request
from fastapi.responses import RedirectResponse
from fastapi.responses import Response

from app.audit import runtime as audit_runtime
from app.audit.decorate import audit
from app.core import exceptions
from app.core import response
from app.db.session import DbSession
from app.deps.auth import AppSettings
from app.deps.auth import CsrfProtect
from app.deps.auth import CurrentUser
from app.deps.auth import Session
from app.deps.auth import Store
from app.modules.auth import cookies
from app.modules.auth import service
from app.modules.auth.casdoor import CasdoorClient
from app.modules.auth.lockout import LoginLockout
from app.modules.auth.oidc_state import OidcPending
from app.modules.auth.oidc_state import OidcStateStore
from app.modules.auth.schemas import AuthStatus
from app.modules.auth.schemas import ChangePasswordRequest
from app.modules.auth.schemas import LoginRequest
from app.modules.auth.schemas import LoginResult
from app.modules.auth.schemas import UserOut
from app.modules.system.config_service import ConfigService

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _client_ip(request: Request) -> str:
    if request.client is None:
        return "unknown"
    return request.client.host


def _frontend_home(settings: AppSettings) -> str:
    base = settings.app.frontend_url.strip().rstrip("/")
    return f"{base}/" if base else "/"


def _frontend_login(settings: AppSettings) -> str:
    base = settings.app.frontend_url.strip().rstrip("/")
    return f"{base}/login" if base else "/login"


async def _config(request: Request) -> ConfigService | None:
    service = getattr(request.app.state, "config_service", None)
    if isinstance(service, ConfigService):
        return service
    return None


async def _session_ttl(request: Request, settings: AppSettings) -> int:
    service = await _config(request)
    if service is None:
        return settings.auth.session_ttl_seconds
    return await service.get_int("auth.session_ttl_seconds")


async def _local_login_allowed(request: Request, settings: AppSettings) -> bool:
    if settings.auth.provider == "local":
        return True
    service = await _config(request)
    if service is None:
        return settings.auth.local_login_enabled
    return await service.get_bool("auth.local_login_enabled")


async def _apply_lock_limits(
    request: Request, settings: AppSettings, lockout: LoginLockout
) -> None:
    service = await _config(request)
    if service is None:
        lockout.apply_limits(
            settings.auth.max_login_failures, settings.auth.lock_seconds
        )
        return
    lockout.apply_limits(
        await service.get_int("auth.max_login_failures"),
        await service.get_int("auth.lock_seconds"),
    )


def _redirect_uri(request: Request, settings: AppSettings) -> str:
    configured = settings.casdoor.redirect_uri.strip()
    if configured:
        return configured
    if settings.app.is_prod:
        raise exceptions.BizException(
            exceptions.ErrorCode.INTERNAL_ERROR,
            "生产环境必须配置 CASDOOR_REDIRECT_URI",
            http_status=500,
        )
    return str(request.base_url).rstrip("/") + "/api/auth/callback"


def _pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


@router.get("/status", response_model=response.Resp[AuthStatus])
async def auth_status(
    request: Request, settings: AppSettings
) -> response.Resp[AuthStatus]:
    """登录页用来决定展示本地登录还是 SSO。"""
    sso_url = None
    if settings.auth.provider == "casdoor":
        sso_url = "/api/auth/sso/login"
    return response.ok(
        AuthStatus(
            provider=settings.auth.provider,
            local_login_enabled=await _local_login_allowed(request, settings),
            sso_login_url=sso_url,
        )
    )


@router.post("/login", response_model=response.Resp[LoginResult])
async def login(
    payload: LoginRequest,
    request: Request,
    db: DbSession,
    store: Store,
    settings: AppSettings,
    http_response: Response,
) -> response.Resp[LoginResult]:
    """本地账号登录。"""
    username = payload.username.strip()
    if not await _local_login_allowed(request, settings):
        audit_runtime.record_login(
            request,
            username=username,
            user_id=None,
            method="local",
            success=False,
            fail_reason="本地账号登录已关闭",
        )
        raise exceptions.BizException(
            exceptions.ErrorCode.FORBIDDEN,
            "本地账号登录已关闭",
            http_status=403,
        )
    lockout: LoginLockout = request.app.state.login_lockout
    await _apply_lock_limits(request, settings, lockout)
    ttl = await _session_ttl(request, settings)
    try:
        user, session_id, csrf = await service.login_local(
            db=db,
            store=store,
            lockout=lockout,
            username=username,
            password=payload.password,
            ip=_client_ip(request),
            ttl_seconds=ttl,
        )
    except exceptions.BizException as exc:
        audit_runtime.record_login(
            request,
            username=username,
            user_id=None,
            method="local",
            success=False,
            fail_reason=exc.msg,
        )
        raise
    audit_runtime.record_login(
        request,
        username=user.username,
        user_id=user.id,
        method="local",
        success=True,
    )
    cookies.set_session_cookie(http_response, settings, session_id, max_age=ttl)
    return response.ok(
        LoginResult(user=UserOut.model_validate(user), csrf_token=csrf)
    )


@router.get("/sso/login")
async def sso_login(
    request: Request, settings: AppSettings
) -> RedirectResponse:
    """跳转到 Casdoor 授权页。"""
    if settings.auth.provider != "casdoor":
        raise exceptions.BizException(
            exceptions.ErrorCode.BAD_REQUEST, "当前未启用 Casdoor 登录"
        )
    client: CasdoorClient = request.app.state.casdoor_client
    state_store: OidcStateStore = request.app.state.oidc_state_store
    state = secrets.token_urlsafe(24)
    nonce = secrets.token_urlsafe(24)
    verifier, challenge = _pkce_pair()
    redirect_uri = _redirect_uri(request, settings)
    await state_store.put(
        state,
        OidcPending(
            nonce=nonce, code_verifier=verifier, redirect_uri=redirect_uri
        ),
    )
    url = await client.authorization_url(
        redirect_uri=redirect_uri,
        state=state,
        nonce=nonce,
        code_challenge=challenge,
    )
    return RedirectResponse(url, status_code=302)


@router.get("/callback")
async def casdoor_callback(
    request: Request,
    db: DbSession,
    store: Store,
    settings: AppSettings,
    code: str = "",
    state: str = "",
) -> RedirectResponse:
    """Casdoor 回调：校验 state，换 Token，建立本地会话。"""
    try:
        return await _finish_casdoor_login(
            request, db, store, settings, code, state
        )
    except exceptions.BizException as exc:
        # 浏览器地址栏打开回调时回到登录页，避免直接展示 JSON。
        accept = request.headers.get("accept", "").lower()
        if "text/html" in accept:
            login = _frontend_login(settings)
            sep = "&" if "?" in login else "?"
            target = f"{login}{sep}error={quote(exc.msg)}"
            return RedirectResponse(target, status_code=302)
        raise


async def _finish_casdoor_login(
    request: Request,
    db: DbSession,
    store: Store,
    settings: AppSettings,
    code: str,
    state: str,
) -> RedirectResponse:
    """完成 Casdoor 授权码回调。"""
    if settings.auth.provider != "casdoor":
        raise exceptions.BizException(
            exceptions.ErrorCode.BAD_REQUEST, "当前未启用 Casdoor 登录"
        )
    # 登出回跳可能带 state=logout；没有授权码就当作退出完成。
    if not code:
        return RedirectResponse(_frontend_login(settings), status_code=302)
    if not state:
        raise exceptions.BizException(
            exceptions.ErrorCode.UNAUTHORIZED,
            "回调参数不完整",
            http_status=401,
        )
    state_store: OidcStateStore = request.app.state.oidc_state_store
    pending = await state_store.pop(state)
    if pending is None:
        raise exceptions.BizException(
            exceptions.ErrorCode.UNAUTHORIZED,
            "登录状态已失效，请重新登录",
            http_status=401,
        )
    client: CasdoorClient = request.app.state.casdoor_client
    tokens = await client.exchange_code(
        code=code,
        redirect_uri=pending.redirect_uri,
        code_verifier=pending.code_verifier,
    )
    claims = await client.verify_id_token(
        str(tokens["id_token"]), nonce=pending.nonce
    )
    profile: dict[str, Any] = dict(claims)
    access = tokens.get("access_token")
    if isinstance(access, str) and access:
        try:
            info = await client.userinfo(access)
            profile.update(info)
        except exceptions.BizException:
            pass
    default_role = "user"
    config = await _config(request)
    if config is not None:
        default_role = await config.get_str("auth.default_role") or "user"
    try:
        user = await service.upsert_casdoor_user(
            db, profile, default_role=default_role
        )
    except exceptions.BizException as exc:
        audit_runtime.record_login(
            request,
            username=str(profile.get("name") or ""),
            user_id=None,
            method="casdoor",
            success=False,
            fail_reason=exc.msg,
        )
        raise
    audit_runtime.record_login(
        request,
        username=user.username,
        user_id=user.id,
        method="casdoor",
        success=True,
    )
    # Casdoor /api/logout 按 access_token 查找并作废，优先存 access_token。
    hint = access if isinstance(access, str) and access else ""
    if not hint and isinstance(tokens.get("id_token"), str):
        hint = str(tokens["id_token"])
    ttl = await _session_ttl(request, settings)
    session_id, _data = await store.create(user.id, ttl, idp_hint=hint)
    redirect = RedirectResponse(_frontend_home(settings), status_code=302)
    cookies.set_session_cookie(redirect, settings, session_id, max_age=ttl)
    return redirect


@router.get("/me", response_model=response.Resp[LoginResult])
async def me(user: CurrentUser, session: Session) -> response.Resp[LoginResult]:
    """当前用户与 CSRF Token。"""
    return response.ok(
        LoginResult(
            user=UserOut.model_validate(user), csrf_token=session.csrf_token
        )
    )


@router.post("/change-password", response_model=response.Resp[dict[str, str]])
@audit("认证", "修改密码")
async def change_password(
    payload: ChangePasswordRequest,
    request: Request,
    db: DbSession,
    user: CurrentUser,
    _csrf: CsrfProtect,
) -> response.Resp[dict[str, str]]:
    """修改本地账号密码。"""
    await service.change_password(
        db=db,
        user=user,
        old_password=payload.old_password,
        new_password=payload.new_password,
    )
    return response.ok({"status": "ok"})


@router.post("/logout", response_model=response.Resp[dict[str, str | None]])
async def logout(
    request: Request,
    store: Store,
    settings: AppSettings,
    session: Session,
    _csrf: CsrfProtect,
    http_response: Response,
) -> response.Resp[dict[str, str | None]]:
    """退出：删本地会话、清 Cookie；Casdoor 时返回登出地址。"""
    session_id = request.cookies.get(settings.auth.cookie_name, "")
    if session_id:
        await store.delete(session_id)
    cookies.clear_session_cookie(http_response, settings)
    redirect_url: str | None = None
    # 只有 Casdoor 会话才去统一认证注销；本地应急账号只清本地会话。
    if settings.auth.provider == "casdoor" and session.idp_hint:
        client: CasdoorClient = request.app.state.casdoor_client
        # 登出回跳必须在 Casdoor 白名单内，复用已登记的 callback。
        redirect_url = await client.logout_url(
            _redirect_uri(request, settings), session.idp_hint
        )
        parsed = urlparse(redirect_url or "")
        if redirect_url and parsed.scheme not in {"http", "https"}:
            redirect_url = None
    _ = session
    return response.ok({"redirect_url": redirect_url})
