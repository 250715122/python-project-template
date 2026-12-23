"""登录、改密、Casdoor 回调后的用户落库。"""

from datetime import UTC
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.core import exceptions
from app.modules.auth import password as password_module
from app.modules.auth.lockout import LoginLockout
from app.modules.auth.models import Role
from app.modules.auth.models import User
from app.modules.auth.repository import UserRepository
from app.modules.auth.session import SessionStore

_LOGIN_FAILED = "用户名或密码错误"


async def login_local(
    *,
    db: AsyncSession,
    store: SessionStore,
    lockout: LoginLockout,
    username: str,
    password: str,
    ip: str,
    ttl_seconds: int,
) -> tuple[User, str, str]:
    """本地账号登录。

    Returns:
        ``(用户, session_id, csrf_token)``。

    Raises:
        BizException: 锁定、凭据错误或账号停用。
    """
    if await lockout.is_locked(username, ip):
        raise exceptions.BizException(
            exceptions.ErrorCode.ACCOUNT_LOCKED,
            "登录失败次数过多，请稍后再试",
            http_status=429,
        )
    repo = UserRepository(db)
    user = await repo.get_by_username(username)
    hashed = (
        user.password_hash
        if user is not None and user.password_hash
        else password_module.DUMMY_HASH
    )
    matched = await password_module.verify_password(password, hashed)
    if user is None or not user.password_hash or not matched:
        await lockout.record_failure(username, ip)
        raise exceptions.BizException(
            exceptions.ErrorCode.UNAUTHORIZED, _LOGIN_FAILED, http_status=401
        )
    if not user.is_active:
        await lockout.record_failure(username, ip)
        raise exceptions.BizException(
            exceptions.ErrorCode.UNAUTHORIZED, _LOGIN_FAILED, http_status=401
        )
    if password_module.needs_rehash(hashed):
        user.password_hash = await password_module.hash_password(password)
    user.last_login_at = datetime.now(UTC)
    await db.flush()
    await lockout.clear(username, ip)
    session_id, data = await store.create(user.id, ttl_seconds)
    return user, session_id, data.csrf_token


async def change_password(
    *,
    db: AsyncSession,
    user: User,
    old_password: str,
    new_password: str,
) -> None:
    """修改本地账号密码。"""
    if not user.password_hash:
        raise exceptions.BizException(
            exceptions.ErrorCode.BAD_REQUEST,
            "当前账号不是本地账号，无法改密",
        )
    if not await password_module.verify_password(
        old_password, user.password_hash
    ):
        raise exceptions.BizException(
            exceptions.ErrorCode.UNAUTHORIZED,
            "原密码不正确",
            http_status=401,
        )
    try:
        password_module.validate_strength(new_password)
    except ValueError as exc:
        raise exceptions.BizException(
            exceptions.ErrorCode.VALIDATION_ERROR, str(exc)
        ) from exc
    user.password_hash = await password_module.hash_password(new_password)
    user.must_change_password = False
    await db.flush()


async def upsert_casdoor_user(
    db: AsyncSession,
    profile: dict[str, object],
    default_role: str = Role.USER.value,
) -> User:
    """按 Casdoor 标识匹配或创建本地用户，并更新资料。"""
    casdoor_id = str(
        profile.get("sub") or profile.get("id") or profile.get("name") or ""
    )
    if not casdoor_id:
        raise exceptions.BizException(
            exceptions.ErrorCode.UNAUTHORIZED,
            "Casdoor 用户标识缺失",
            http_status=401,
        )
    repo = UserRepository(db)
    user = await repo.get_by_casdoor_id(casdoor_id)
    display = str(
        profile.get("displayName")
        or profile.get("name")
        or profile.get("preferred_username")
        or casdoor_id
    )
    email = profile.get("email")
    avatar = profile.get("avatar") or profile.get("picture")
    username_hint = str(
        profile.get("preferred_username")
        or profile.get("name")
        or f"casdoor_{casdoor_id[:12]}"
    )
    if user is None:
        username = username_hint[:64]
        if await repo.get_by_username(username) is not None:
            username = f"{username[:50]}_{casdoor_id[:8]}"
        user = await repo.add(
            {
                "username": username,
                "display_name": display[:100],
                "email": str(email)[:200] if email else None,
                "avatar": str(avatar)[:500] if avatar else None,
                "role": default_role,
                "casdoor_id": casdoor_id[:100],
                "is_active": True,
            }
        )
    else:
        user.display_name = display[:100]
        user.email = str(email)[:200] if email else user.email
        user.avatar = str(avatar)[:500] if avatar else user.avatar
    if not user.is_active:
        raise exceptions.BizException(
            exceptions.ErrorCode.UNAUTHORIZED,
            "账号已停用",
            http_status=401,
        )
    user.last_login_at = datetime.now(UTC)
    await db.flush()
    return user
