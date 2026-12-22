"""应用元信息表：键值形式，记录模板版本、初始化标记等。

阶段 2 的第一张表，用来验证迁移链路；不带数据权限。
"""

from sqlalchemy import String
from sqlalchemy.orm import Mapped
from sqlalchemy.orm import mapped_column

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
