"""BaseRepository 集成测试：真实 PostgreSQL，事务回滚隔离。"""

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.repository import BaseRepository
from app.deps import pagination
from app.modules.system.models import AppMeta

pytestmark = pytest.mark.integration


@pytest.fixture
def repo(db_session_rollback: AsyncSession) -> BaseRepository[AppMeta]:
    return BaseRepository(db_session_rollback, AppMeta)


async def test_add_and_get(repo: BaseRepository[AppMeta]) -> None:
    obj = await repo.add({"key": "k1", "value": "v1"}, actor_id=7)
    assert obj.id is not None
    assert obj.created_by == 7
    assert obj.updated_by == 7
    assert obj.created_at is not None

    found = await repo.get(obj.id)
    assert found is not None
    assert found.key == "k1"


async def test_get_missing_returns_none(
    repo: BaseRepository[AppMeta],
) -> None:
    assert await repo.get(999_999_999) is None


async def test_update_sets_updated_by_and_protects_fields(
    repo: BaseRepository[AppMeta],
) -> None:
    obj = await repo.add({"key": "k", "value": "a"}, actor_id=1)
    updated = await repo.update(obj, {"value": "b"}, actor_id=2)
    assert updated.value == "b"
    assert updated.updated_by == 2
    assert updated.created_by == 1

    for forbidden in ("id", "created_by", "is_deleted", "created_at"):
        with pytest.raises(ValueError, match="不允许更新"):
            await repo.update(obj, {forbidden: 1})
    with pytest.raises(ValueError, match="没有字段"):
        await repo.update(obj, {"no_such_field": 1})


async def test_soft_delete_hides_record(
    repo: BaseRepository[AppMeta],
) -> None:
    obj = await repo.add({"key": "gone", "value": ""})
    obj_id = obj.id
    await repo.soft_delete(obj, actor_id=3)

    assert await repo.get(obj_id) is None
    items, total = await repo.list_page(pagination.PageParams())
    assert obj_id not in {i.id for i in items}
    assert total == len(items)
    # 记录仍在库里，只是被标记。
    assert obj.is_deleted is True
    assert obj.updated_by == 3


async def test_list_page_pagination_and_order(
    repo: BaseRepository[AppMeta],
) -> None:
    for i in range(5):
        await repo.add({"key": f"p{i}", "value": ""})

    params = pagination.PageParams(page=1, page_size=2)
    items, total = await repo.list_page(params)
    assert total == 5
    assert len(items) == 2
    assert [i.key for i in items] == ["p4", "p3"]  # 默认 id 倒序

    page3, _ = await repo.list_page(pagination.PageParams(page=3, page_size=2))
    assert [i.key for i in page3] == ["p0"]

    asc, _ = await repo.list_page(params, descending=False)
    assert [i.key for i in asc] == ["p0", "p1"]


async def test_list_page_filters(repo: BaseRepository[AppMeta]) -> None:
    await repo.add({"key": "a", "value": "x"})
    await repo.add({"key": "b", "value": "y"})
    items, total = await repo.list_page(
        pagination.PageParams(), filters=[AppMeta.value == "y"]
    )
    assert total == 1
    assert items[0].key == "b"


async def test_order_by_whitelist(repo: BaseRepository[AppMeta]) -> None:
    with pytest.raises(ValueError, match="不允许按"):
        await repo.list_page(
            pagination.PageParams(), order_by="value; DROP TABLE app_meta"
        )
    with pytest.raises(ValueError, match="不允许按"):
        await repo.list_page(pagination.PageParams(), order_by="key")


async def test_unique_violation_surfaces(
    repo: BaseRepository[AppMeta],
) -> None:
    await repo.add({"key": "dup", "value": ""})
    with pytest.raises(IntegrityError):
        await repo.add({"key": "dup", "value": ""})


async def test_rollback_isolation_between_tests(
    repo: BaseRepository[AppMeta],
) -> None:
    """前面用例写入的数据不应出现在这里。"""
    _, total = await repo.list_page(pagination.PageParams())
    assert total == 0
