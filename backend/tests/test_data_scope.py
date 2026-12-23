"""数据权限：普通用户只能看到自己的行。"""

from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from sqlalchemy import String
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped
from sqlalchemy.orm import mapped_column
from sqlalchemy.sql.schema import Table

from app.db.base import BaseModel
from app.db.base import DataScopeMixin
from app.db.repository import BaseRepository
from app.db.repository import DataScope
from app.deps import pagination

pytestmark = pytest.mark.integration


class ScopeItem(DataScopeMixin, BaseModel):
    """仅测试使用的带数据权限表。"""

    __tablename__ = "test_scope_item"

    title: Mapped[str] = mapped_column(String(50))


@pytest_asyncio.fixture
async def scope_session(
    test_engine: AsyncEngine, db_session_rollback: AsyncSession
) -> AsyncIterator[AsyncSession]:
    async with test_engine.begin() as conn:
        table = ScopeItem.__table__
        assert isinstance(table, Table)
        await conn.run_sync(table.create, checkfirst=True)
    yield db_session_rollback


async def test_user_sees_only_own_rows(scope_session: AsyncSession) -> None:
    admin_repo = BaseRepository(
        scope_session,
        ScopeItem,
        DataScope(user_id=1, is_admin=True),
    )
    await admin_repo.add({"title": "a"}, actor_id=1)
    user_repo = BaseRepository(
        scope_session,
        ScopeItem,
        DataScope(user_id=2, is_admin=False),
    )
    mine = await user_repo.add({"title": "b"})
    assert mine.created_by == 2

    items, total = await user_repo.list_page(pagination.PageParams())
    assert total == 1
    assert items[0].title == "b"
    assert await user_repo.get(mine.id) is not None

    other = BaseRepository(
        scope_session,
        ScopeItem,
        DataScope(user_id=3, is_admin=False),
    )
    assert await other.get(mine.id) is None

    all_items, all_total = await admin_repo.list_page(pagination.PageParams())
    assert all_total >= 2
    skipped = BaseRepository(
        scope_session,
        ScopeItem,
        DataScope(user_id=3, is_admin=False, skip=True),
    )
    _, skip_total = await skipped.list_page(pagination.PageParams())
    assert skip_total == all_total
