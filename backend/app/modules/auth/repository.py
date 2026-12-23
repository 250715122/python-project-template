"""用户仓储。"""

from sqlalchemy import func
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.repository import BaseRepository
from app.modules.auth.models import Role
from app.modules.auth.models import User


class UserRepository(BaseRepository[User]):
    """用户表查询。"""

    sortable = frozenset({"id", "created_at", "updated_at", "username"})

    def __init__(self, session: AsyncSession) -> None:
        """绑定会话。"""
        super().__init__(session, User)

    async def get_by_username(self, username: str) -> User | None:
        """按登录名查询，已软删除视为不存在。"""
        stmt = self._base_select().where(User.username == username)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_by_casdoor_id(self, casdoor_id: str) -> User | None:
        """按 Casdoor 唯一标识查询。"""
        stmt = self._base_select().where(User.casdoor_id == casdoor_id)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def count_active_admins(self) -> int:
        """当前启用中的管理员数量。"""
        stmt = (
            select(func.count())
            .select_from(User)
            .where(
                User.is_deleted.is_(False),
                User.is_active.is_(True),
                User.role == Role.ADMIN.value,
            )
        )
        result = await self.session.execute(stmt)
        return int(result.scalar_one())
