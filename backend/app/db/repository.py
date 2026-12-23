"""通用异步仓储：按 ID 查、分页、新增、更新、软删除。

约定：
    * 只用 ``select()`` 风格，不用旧的 ``Query``。
    * 关系字段必须显式 ``selectinload``，异步下不允许隐式懒加载。
    * 排序字段走白名单，防止把用户输入直接拼进 ``ORDER BY``。
    * 仓储内部只 ``flush``，提交由请求级会话统一完成。
"""

from collections.abc import Mapping
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.interfaces import LoaderOption
from sqlalchemy.sql import ColumnElement

from app.db.base import BaseModel
from app.db.base import DataScopeMixin
from app.deps import pagination

# 更新时不允许被调用方覆盖的字段。
_PROTECTED_FIELDS = frozenset({"id", "created_at", "created_by", "is_deleted"})


@dataclass(frozen=True)
class DataScope:
    """当前请求的数据权限上下文。

    Attributes:
        user_id: 当前用户 ID。
        is_admin: 管理员不过滤。
        skip: 显式跳过数据权限，必须在代码中写明原因。
    """

    user_id: int
    is_admin: bool
    skip: bool = False


class BaseRepository[ModelT: BaseModel]:
    """某个模型的通用仓储。

    Attributes:
        model: 绑定的模型类。
        sortable: 允许排序的字段名白名单，默认只允许 ``id`` 与时间字段。
    """

    model: type[ModelT]
    sortable: frozenset[str] = frozenset({"id", "created_at", "updated_at"})

    def __init__(
        self,
        session: AsyncSession,
        model: type[ModelT],
        scope: DataScope | None = None,
    ) -> None:
        """初始化仓储。

        Args:
            session: 请求级会话。
            model: 绑定的模型类。
            scope: 数据权限；带 ``DataScopeMixin`` 的模型在普通用户下
                自动按 ``created_by`` 过滤。``None`` 表示调用方自行保证
                （如系统任务）。
        """
        self.session = session
        self.model = model
        self.scope = scope

    def _apply_data_scope(self) -> bool:
        """是否应对当前查询追加数据权限过滤。"""
        if self.scope is None or self.scope.skip or self.scope.is_admin:
            return False
        return issubclass(self.model, DataScopeMixin)

    def _base_select(self) -> Any:
        """基础查询：默认排除已软删除的记录，并套用数据权限。"""
        stmt = select(self.model).where(self.model.is_deleted.is_(False))
        if self._apply_data_scope() and self.scope is not None:
            stmt = stmt.where(self.model.created_by == self.scope.user_id)
        return stmt

    async def get(
        self,
        obj_id: int,
        options: Sequence[LoaderOption] = (),
    ) -> ModelT | None:
        """按 ID 查询，已软删除视为不存在。

        Args:
            obj_id: 主键。
            options: 显式的加载选项，如 ``selectinload(Model.rel)``。

        Returns:
            记录；不存在返回 ``None``。
        """
        stmt = self._base_select().where(self.model.id == obj_id)
        if options:
            stmt = stmt.options(*options)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def list_page(
        self,
        params: pagination.PageParams,
        *,
        filters: Sequence[ColumnElement[bool]] = (),
        order_by: str = "id",
        descending: bool = True,
        options: Sequence[LoaderOption] = (),
    ) -> tuple[list[ModelT], int]:
        """分页查询。

        Args:
            params: 分页参数。
            filters: 额外过滤条件。
            order_by: 排序字段名，必须在 ``sortable`` 白名单内。
            descending: 是否倒序。
            options: 显式的加载选项。

        Returns:
            ``(当前页数据, 满足条件的总数)``。

        Raises:
            ValueError: ``order_by`` 不在白名单内。
        """
        if order_by not in self.sortable:
            raise ValueError(f"不允许按 {order_by!r} 排序")
        column = getattr(self.model, order_by)
        # 追加 id 作为次级排序，保证翻页顺序稳定。
        order = [column.desc() if descending else column.asc()]
        if order_by != "id":
            order.append(self.model.id.desc())

        stmt = self._base_select().where(*filters)
        count_stmt = select(func.count()).select_from(
            stmt.order_by(None).subquery()
        )
        total = (await self.session.execute(count_stmt)).scalar_one()

        page_stmt = (
            stmt.order_by(*order).offset(params.offset).limit(params.page_size)
        )
        if options:
            page_stmt = page_stmt.options(*options)
        result = await self.session.execute(page_stmt)
        return list(result.scalars().all()), total

    async def add(
        self, data: Mapping[str, Any], *, actor_id: int | None = None
    ) -> ModelT:
        """新增记录。

        Args:
            data: 字段值。
            actor_id: 操作人，写入 ``created_by`` / ``updated_by``。

        Returns:
            已 ``flush`` 的新记录（主键已生成）。
        """
        values = dict(data)
        if self.scope is not None:
            actor_id = actor_id if actor_id is not None else self.scope.user_id
            if issubclass(self.model, DataScopeMixin):
                values["created_by"] = self.scope.user_id
        if actor_id is not None:
            values.setdefault("created_by", actor_id)
            values.setdefault("updated_by", actor_id)
        obj = self.model(**values)
        self.session.add(obj)
        await self.session.flush()
        await self.session.refresh(obj)
        return obj

    async def update(
        self,
        obj: ModelT,
        data: Mapping[str, Any],
        *,
        actor_id: int | None = None,
    ) -> ModelT:
        """更新记录，保护 ``id`` 等不可改字段。

        Args:
            obj: 待更新的记录。
            data: 要更新的字段。
            actor_id: 操作人，写入 ``updated_by``。

        Returns:
            更新后的记录。

        Raises:
            ValueError: ``data`` 包含受保护字段或模型上不存在的字段。
        """
        for key, value in data.items():
            if key in _PROTECTED_FIELDS:
                raise ValueError(f"字段 {key!r} 不允许更新")
            if not hasattr(self.model, key):
                raise ValueError(f"模型没有字段 {key!r}")
            setattr(obj, key, value)
        if actor_id is not None:
            obj.updated_by = actor_id
        await self.session.flush()
        await self.session.refresh(obj)
        return obj

    async def soft_delete(
        self, obj: ModelT, *, actor_id: int | None = None
    ) -> None:
        """软删除：置 ``is_deleted``，不物理删除。

        Args:
            obj: 待删除的记录。
            actor_id: 操作人，写入 ``updated_by``。
        """
        obj.is_deleted = True
        if actor_id is not None:
            obj.updated_by = actor_id
        await self.session.flush()
