"""认证与用户管理的请求 / 响应模型。"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel
from pydantic import Field


class LoginRequest(BaseModel):
    """本地账号登录。"""

    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


class ChangePasswordRequest(BaseModel):
    """修改密码。"""

    old_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=1, max_length=128)


class RoleUpdateRequest(BaseModel):
    """变更角色。"""

    role: Literal["user", "admin"]


class ActiveUpdateRequest(BaseModel):
    """启用 / 停用。"""

    is_active: bool


class PasswordResetRequest(BaseModel):
    """管理员重置用户密码。"""

    new_password: str = Field(min_length=1, max_length=128)


class UserOut(BaseModel):
    """对外的用户信息，不含密码哈希。"""

    id: int
    username: str
    display_name: str
    email: str | None
    avatar: str | None
    role: str
    is_active: bool
    must_change_password: bool
    last_login_at: datetime | None

    model_config = {"from_attributes": True}


class LoginResult(BaseModel):
    """登录成功后返回给前端的会话信息。"""

    user: UserOut
    csrf_token: str


class AuthStatus(BaseModel):
    """当前认证配置，供登录页决定展示哪种入口。"""

    provider: str
    local_login_enabled: bool
    sso_login_url: str | None = None
