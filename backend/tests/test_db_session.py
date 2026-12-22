"""请求级会话 ``get_db``：正常提交、异常回滚（真实 PostgreSQL）。"""

from fastapi import FastAPI
from fastapi import HTTPException
import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import session as db_session
from app.modules.system.models import AppMeta

pytestmark = pytest.mark.integration

_KEYS = ("req_commit", "req_rollback")


async def _cleanup(engine: AsyncEngine) -> None:
    """这些用例真正提交到测试库，结束后物理清理。"""
    async with AsyncSession(engine) as session:
        for obj in (
            await session.scalars(select(AppMeta).where(AppMeta.key.in_(_KEYS)))
        ).all():
            await session.delete(obj)
        await session.commit()


async def _exists(engine: AsyncEngine, key: str) -> bool:
    async with AsyncSession(engine) as session:
        found = await session.scalar(select(AppMeta).where(AppMeta.key == key))
        return found is not None


async def test_get_db_commits_on_success_and_rolls_back_on_error(
    integration_app: FastAPI,
    integration_client: httpx.AsyncClient,
    test_engine: AsyncEngine,
) -> None:
    await _cleanup(test_engine)

    @integration_app.post("/t/commit")
    async def commit_route(session: db_session.DbSession) -> dict[str, str]:
        session.add(AppMeta(key="req_commit", value="ok"))
        return {"status": "done"}

    @integration_app.post("/t/rollback")
    async def rollback_route(session: db_session.DbSession) -> None:
        session.add(AppMeta(key="req_rollback", value="nope"))
        await session.flush()  # 已写入事务，但随后抛错
        raise HTTPException(status_code=400, detail="boom")

    try:
        ok = await integration_client.post("/t/commit")
        assert ok.status_code == 200
        assert await _exists(test_engine, "req_commit") is True

        bad = await integration_client.post("/t/rollback")
        assert bad.status_code == 400
        # 抛错前虽已 flush，整个事务仍应回滚。
        assert await _exists(test_engine, "req_rollback") is False
    finally:
        await _cleanup(test_engine)
