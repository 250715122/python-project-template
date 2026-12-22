"""模型基类：命名约定、通用字段与数据权限混入。

约定：
    * 所有业务表继承 ``BaseModel``。
    * 带数据权限的业务表同时继承 ``DataScopeMixin``。
    * 表结构变更只通过 Alembic，不用 ``create_all``。
"""

from datetime import datetime

from sqlalchemy import BigInteger
from sqlalchemy import Boolean
from sqlalchemy import DateTime
from sqlalchemy import MetaData
from sqlalchemy import func
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.orm import Mapped
from sqlalchemy.orm import declared_attr
from sqlalchemy.orm import mapped_column

# 统一约束命名：迁移可预测、downgrade 能按名字删除。
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    """全部模型的声明基类。"""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class BaseModel(Base):
    """业务表通用字段。

    Attributes:
        id: 自增主键。
        created_at: 创建时间（带时区，库内生成）。
        updated_at: 最后更新时间，更新时自动刷新。
        created_by: 创建人用户 ID。
        updated_by: 最后更新人用户 ID。
        is_deleted: 软删除标记，查询默认过滤。
    """

    __abstract__ = True

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
    )
    created_by: Mapped[int | None] = mapped_column(BigInteger, default=None)
    updated_by: Mapped[int | None] = mapped_column(BigInteger, default=None)
    is_deleted: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", index=True
    )


class DataScopeMixin:
    """数据权限混入：把 ``created_by`` 覆盖为必填，并预留部门字段。

    只有两种角色：管理员看全部；普通用户只看 ``created_by`` 为自己的
    数据。过滤逻辑在阶段 3 接入 ``BaseRepository``。

    使用时必须写在 ``BaseModel`` 之前，覆盖才会生效::

        class Note(DataScopeMixin, BaseModel): ...

    Attributes:
        created_by: 数据归属用户 ID，必填，建索引（覆盖基类的可空定义）。
        dept_id: 预留的部门 ID，当前不参与过滤。
    """

    @declared_attr
    def created_by(cls) -> Mapped[int | None]:  # noqa: N805
        """数据归属用户 ID。

        类型标注与 ``BaseModel.created_by`` 保持一致（否则 mypy 报
        定义不兼容），但列本身 ``nullable=False``，数据库层强制必填。
        """
        return mapped_column(BigInteger, nullable=False, index=True)

    @declared_attr
    def dept_id(cls) -> Mapped[int | None]:  # noqa: N805
        """预留的部门 ID。"""
        return mapped_column(BigInteger, nullable=True, default=None)
