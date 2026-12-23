"""系统模块模型：应用元信息与运行时参数。

都不带数据权限：元信息与系统参数是全局配置，不是按人隔离的业务数据。
"""

from datetime import datetime

from sqlalchemy import BigInteger
from sqlalchemy import DateTime
from sqlalchemy import String
from sqlalchemy import Text
from sqlalchemy import func
from sqlalchemy.orm import Mapped
from sqlalchemy.orm import mapped_column

from app.db.base import Base
from app.db.base import BaseModel


class AppMeta(BaseModel):
    """应用元信息（键值）。

    Attributes:
        key: 元信息键，唯一。
        value: 元信息值。
    """

    __tablename__ = "app_meta"

    key: Mapped[str] = mapped_column(String(100), unique=True)
    value: Mapped[str] = mapped_column(String(500), default="")


class SystemConfig(BaseModel):
    """运行时可调的系统参数。

    Attributes:
        key: 参数键，唯一，如 ``auth.session_ttl_seconds``。
        value: 参数值，一律存字符串，读取时按定义转换。
        value_type: 值类型：``int`` / ``bool`` / ``str`` / ``enum``。
        group_name: 后台分组名。
        label: 后台显示名。
        description: 说明。
    """

    __tablename__ = "system_config"
    __audit__ = True

    key: Mapped[str] = mapped_column(String(100), unique=True)
    value: Mapped[str] = mapped_column(Text, default="")
    value_type: Mapped[str] = mapped_column(String(16), default="str")
    group_name: Mapped[str] = mapped_column(String(50), default="")
    label: Mapped[str] = mapped_column(String(100), default="")
    description: Mapped[str] = mapped_column(String(300), default="")


class SystemConfigHistory(Base):
    """系统参数变更历史，只追加，用于回滚。

    Attributes:
        key: 参数键。
        old_value: 变更前的值；密钥类配置只存密文或掩码后的快照。
        new_value: 变更后的值。
        action: ``update`` / ``import`` / ``rollback``。
        actor_id: 操作人 ID。
        actor_name: 操作人用户名。
    """

    __tablename__ = "system_config_history"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
    key: Mapped[str] = mapped_column(String(100), index=True)
    old_value: Mapped[str] = mapped_column(Text, default="")
    new_value: Mapped[str] = mapped_column(Text, default="")
    action: Mapped[str] = mapped_column(String(16), default="update")
    actor_id: Mapped[int | None] = mapped_column(BigInteger, default=None)
    actor_name: Mapped[str] = mapped_column(String(64), default="")
