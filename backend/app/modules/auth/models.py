"""用户表。

只有两种角色（``user`` / ``admin``），不做 RBAC 表。用户同时承载本地
账号与 Casdoor 账号：本地账号有 ``password_hash``，Casdoor 账号有
``casdoor_id``。

``User`` 本身不带数据权限（它是权限的主体，不是被过滤的数据）。
"""

from datetime import datetime
from enum import StrEnum

from sqlalchemy import Boolean
from sqlalchemy import DateTime
from sqlalchemy import String
from sqlalchemy.orm import Mapped
from sqlalchemy.orm import mapped_column

from app.db.base import BaseModel


class Role(StrEnum):
    """用户角色。"""

    USER = "user"
    ADMIN = "admin"


class User(BaseModel):
    """系统用户。

    Attributes:
        username: 登录名，唯一。
        display_name: 显示名。
        email: 邮箱，可空。
        avatar: 头像地址，可空。
        role: 角色。
        is_active: 是否启用；停用后所有会话立即失效。
        casdoor_id: Casdoor 用户唯一标识，可空且唯一。
        password_hash: argon2 哈希，仅本地账号有值。
        must_change_password: 是否需要首次登录改密。
        last_login_at: 最后登录时间。
    """

    __tablename__ = "sys_user"
    __audit__ = True

    username: Mapped[str] = mapped_column(String(64), unique=True)
    display_name: Mapped[str] = mapped_column(String(100), default="")
    email: Mapped[str | None] = mapped_column(String(200), default=None)
    avatar: Mapped[str | None] = mapped_column(String(500), default=None)
    role: Mapped[str] = mapped_column(
        String(16), default=Role.USER.value, server_default=Role.USER.value
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true"
    )
    casdoor_id: Mapped[str | None] = mapped_column(
        String(100), unique=True, default=None
    )
    password_hash: Mapped[str | None] = mapped_column(String(255), default=None)
    must_change_password: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false"
    )
    last_login_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), default=None
    )
