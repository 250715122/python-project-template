"""用户管理接口（仅管理员）。"""

from fastapi import APIRouter
from fastapi import Request

from app.audit.decorate import audit
from app.core import exceptions
from app.core import response
from app.db.session import DbSession
from app.deps.auth import AdminUser
from app.deps.auth import CsrfProtect
from app.deps.auth import Store
from app.deps.pagination import Page
from app.deps.pagination import Pagination
from app.modules.auth import password as password_module
from app.modules.auth.models import Role
from app.modules.auth.repository import UserRepository
from app.modules.auth.schemas import ActiveUpdateRequest
from app.modules.auth.schemas import PasswordResetRequest
from app.modules.auth.schemas import RoleUpdateRequest
from app.modules.auth.schemas import UserOut

router = APIRouter(prefix="/api/users", tags=["users"])


@router.get("", response_model=response.Resp[Page[UserOut]])
async def list_users(
    db: DbSession,
    _admin: AdminUser,
    params: Pagination,
) -> response.Resp[Page[UserOut]]:
    """用户分页列表。"""
    repo = UserRepository(db)
    items, total = await repo.list_page(params, order_by="id")
    return response.ok(
        Page(
            items=[UserOut.model_validate(item) for item in items],
            total=total,
            page=params.page,
            page_size=params.page_size,
        )
    )


@router.patch("/{user_id}/role", response_model=response.Resp[UserOut])
@audit("用户管理", "修改角色")
async def update_role(
    user_id: int,
    payload: RoleUpdateRequest,
    request: Request,
    db: DbSession,
    admin: AdminUser,
    store: Store,
    _csrf: CsrfProtect,
) -> response.Resp[UserOut]:
    """设为管理员或普通用户。不允许去掉最后一个管理员。"""
    repo = UserRepository(db)
    user = await repo.get(user_id)
    if user is None:
        raise exceptions.BizException(
            exceptions.ErrorCode.NOT_FOUND, "用户不存在", http_status=404
        )
    if (
        user.role == Role.ADMIN.value
        and payload.role != Role.ADMIN.value
        and await repo.count_active_admins() <= 1
    ):
        raise exceptions.BizException(
            exceptions.ErrorCode.CONFLICT,
            "不能去掉最后一个管理员",
            http_status=409,
        )
    await repo.update(user, {"role": payload.role}, actor_id=admin.id)
    await store.delete_user_sessions(user.id)
    return response.ok(UserOut.model_validate(user))


@router.patch("/{user_id}/active", response_model=response.Resp[UserOut])
@audit("用户管理", "启用停用")
async def update_active(
    user_id: int,
    payload: ActiveUpdateRequest,
    request: Request,
    db: DbSession,
    admin: AdminUser,
    store: Store,
    _csrf: CsrfProtect,
) -> response.Resp[UserOut]:
    """启用或停用用户。不允许停用自己；停用后立即踢下线。"""
    if user_id == admin.id and not payload.is_active:
        raise exceptions.BizException(
            exceptions.ErrorCode.CONFLICT,
            "不能停用自己",
            http_status=409,
        )
    repo = UserRepository(db)
    user = await repo.get(user_id)
    if user is None:
        raise exceptions.BizException(
            exceptions.ErrorCode.NOT_FOUND, "用户不存在", http_status=404
        )
    if (
        user.role == Role.ADMIN.value
        and user.is_active
        and not payload.is_active
        and await repo.count_active_admins() <= 1
    ):
        raise exceptions.BizException(
            exceptions.ErrorCode.CONFLICT,
            "不能停用最后一个管理员",
            http_status=409,
        )
    await repo.update(user, {"is_active": payload.is_active}, actor_id=admin.id)
    if not payload.is_active:
        await store.delete_user_sessions(user.id)
    return response.ok(UserOut.model_validate(user))


@router.patch("/{user_id}/password", response_model=response.Resp[UserOut])
@audit("用户管理", "重置密码")
async def reset_password(
    user_id: int,
    payload: PasswordResetRequest,
    request: Request,
    db: DbSession,
    admin: AdminUser,
    store: Store,
    _csrf: CsrfProtect,
) -> response.Resp[UserOut]:
    """管理员重置他人密码。重置后强制改密并踢下线。"""
    if user_id == admin.id:
        raise exceptions.BizException(
            exceptions.ErrorCode.CONFLICT,
            "请通过修改密码更新自己的密码",
            http_status=409,
        )
    try:
        password_module.validate_strength(payload.new_password)
    except ValueError as exc:
        raise exceptions.BizException(
            exceptions.ErrorCode.VALIDATION_ERROR, str(exc)
        ) from exc
    repo = UserRepository(db)
    user = await repo.get(user_id)
    if user is None:
        raise exceptions.BizException(
            exceptions.ErrorCode.NOT_FOUND, "用户不存在", http_status=404
        )
    hashed = await password_module.hash_password(payload.new_password)
    await repo.update(
        user,
        {
            "password_hash": hashed,
            "must_change_password": True,
        },
        actor_id=admin.id,
    )
    await store.delete_user_sessions(user.id)
    return response.ok(UserOut.model_validate(user))
