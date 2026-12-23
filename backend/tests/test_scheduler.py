"""定时任务：配置校验与日汇总 / 分批清理集成测试。"""

from collections.abc import AsyncIterator
from datetime import UTC
from datetime import date
from datetime import datetime
from datetime import time
from datetime import timedelta

import pytest
import pytest_asyncio
from redis.asyncio import Redis
from sqlalchemy import delete
from sqlalchemy import func
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.audit.models import AuditDailySummary
from app.audit.models import AuditDataChangeLog
from app.audit.models import AuditLoginLog
from app.audit.models import AuditOperationLog
from app.core import capability
from app.core import config as config_module
from app.core import redis as redis_module
from app.db import session as db_session
from app.llm.models import LlmCallLog
from app.llm.models import LlmUsageDaily
from app.modules.system.config_service import ConfigService
from app.tasks.maintenance import DailyMaintenanceService
from app.tasks.scheduler import SchedulerRuntime
from app.tasks.scheduler import run_maintenance_once
from app.tasks.scheduler import validate_scheduler_settings
from tests.conftest import make_settings

pytestmark = pytest.mark.integration

_NOW = datetime(2026, 1, 20, 12, tzinfo=UTC)
_OLD_DAY = date(2020, 1, 1)
_RECENT_DAY = date(2026, 1, 1)
_CLEAN_DAYS = (_OLD_DAY, _RECENT_DAY)


def _at(day: date, hour: int = 12) -> datetime:
    return datetime.combine(day, time(hour=hour), tzinfo=UTC)


@pytest_asyncio.fixture
async def maintenance_runtime(
    integration_settings: config_module.Settings,
    migrated_test_db: str,
    test_redis: Redis,
) -> AsyncIterator[SchedulerRuntime]:
    """构造调度运行时，并清掉测试用自然日的残留数据。"""
    settings = integration_settings.model_copy(deep=True)
    settings.db.enabled = True
    settings.db.name = migrated_test_db
    settings.redis.enabled = True
    settings.redis.db = settings.redis.test_db
    settings.log.dir = ""
    settings.scheduler.enabled = True
    engine: AsyncEngine = db_session.create_engine(settings.db)
    factory: async_sessionmaker[AsyncSession] = (
        db_session.create_session_factory(engine)
    )
    config = ConfigService(factory, settings)
    await config.seed_missing(overwrite=True)
    await config.set_value("audit.retention_days", 7, actor_id=None)
    service = DailyMaintenanceService(factory, config, batch_size=1)
    runtime = SchedulerRuntime(
        engine=engine,
        factory=factory,
        redis_client=test_redis,
        config=config,
        service=service,
        lock_ttl_seconds=30,
    )
    async with factory() as session:
        for model in (
            AuditLoginLog,
            AuditOperationLog,
            AuditDataChangeLog,
        ):
            for day in _CLEAN_DAYS:
                start = _at(day, 0)
                await session.execute(
                    delete(model).where(
                        model.created_at >= start,
                        model.created_at < start + timedelta(days=1),
                    )
                )
        await session.execute(
            delete(AuditDailySummary).where(
                AuditDailySummary.stat_date.in_(_CLEAN_DAYS)
            )
        )
        await session.execute(
            delete(LlmCallLog).where(
                LlmCallLog.created_at >= _at(_OLD_DAY, 0),
                LlmCallLog.created_at < _at(_RECENT_DAY, 0) + timedelta(days=1),
            )
        )
        await session.execute(
            delete(LlmUsageDaily).where(
                LlmUsageDaily.stat_date.in_(_CLEAN_DAYS)
            )
        )
        await session.commit()
    try:
        yield runtime
    finally:
        await engine.dispose()


def _audit_rows() -> list[object]:
    stamp = _at(_OLD_DAY)
    return [
        AuditLoginLog(
            created_at=stamp,
            username="alice",
            user_id=1,
            method="local",
            success=True,
        ),
        AuditLoginLog(
            created_at=stamp,
            username="alice",
            user_id=1,
            method="local",
            success=False,
            fail_reason="bad password",
        ),
        AuditOperationLog(
            created_at=stamp,
            actor_id=1,
            actor_name="alice",
            module="用户",
            action="新增",
            method="POST",
            path="/api/users",
            success=True,
            duration_ms=12,
        ),
        AuditDataChangeLog(
            created_at=stamp,
            table_name="sys_user",
            row_id="1",
            action="update",
            actor_id=1,
            actor_name="alice",
            summary="改名",
        ),
    ]


def _llm_rows() -> list[object]:
    stamp = _at(_OLD_DAY)
    return [
        LlmCallLog(
            created_at=stamp,
            user_id=1,
            model="model-a",
            success=True,
            prompt_tokens=10,
            completion_tokens=5,
            cached_tokens=2,
            cost=0.01,
            duration_ms=100,
            first_token_ms=20,
        ),
        LlmCallLog(
            created_at=stamp,
            user_id=1,
            model="model-a",
            success=False,
            prompt_tokens=4,
            completion_tokens=0,
            cached_tokens=0,
            duration_ms=50,
        ),
    ]


async def test_rollup_then_batch_delete_is_idempotent(
    maintenance_runtime: SchedulerRuntime,
) -> None:
    """先汇总再分批删除；重复执行不会翻倍，也不会留下明细。"""
    factory = maintenance_runtime.factory
    async with factory() as session:
        session.add_all([*_audit_rows(), *_llm_rows()])
        await session.commit()

    result = await run_maintenance_once(maintenance_runtime, now=_NOW)
    assert result.skipped is False
    assert result.details_deleted == 6
    assert result.summaries_written == 4
    assert result.days_processed == 2

    async with factory() as session:
        login = (
            await session.execute(
                select(AuditDailySummary).where(
                    AuditDailySummary.stat_date == _OLD_DAY,
                    AuditDailySummary.category == "login",
                )
            )
        ).scalar_one()
        assert login.total_count == 2
        assert login.success_count == 1
        assert login.failure_count == 1
        assert login.actor_name == "alice"
        assert login.event == "local"

        operation = (
            await session.execute(
                select(AuditDailySummary).where(
                    AuditDailySummary.stat_date == _OLD_DAY,
                    AuditDailySummary.category == "operation",
                )
            )
        ).scalar_one()
        assert operation.total_count == 1
        assert operation.duration_ms_sum == 12
        assert operation.event == "用户:新增"

        usage = (
            await session.execute(
                select(LlmUsageDaily).where(
                    LlmUsageDaily.stat_date == _OLD_DAY,
                    LlmUsageDaily.model == "model-a",
                )
            )
        ).scalar_one()
        assert usage.calls == 2
        assert usage.success_calls == 1
        assert usage.failure_calls == 1
        assert usage.prompt_tokens == 14
        assert usage.completion_tokens == 5
        assert usage.cached_tokens == 2
        assert usage.cost == pytest.approx(0.01)
        assert usage.first_token_count == 1
        assert usage.first_token_ms_sum == 20

    again = await run_maintenance_once(maintenance_runtime, now=_NOW)
    assert again.details_deleted == 0
    assert again.summaries_written == 0

    async with factory() as session:
        count = int(
            (
                await session.execute(
                    select(func.count())
                    .select_from(AuditLoginLog)
                    .where(
                        AuditLoginLog.created_at >= _at(_OLD_DAY, 0),
                        AuditLoginLog.created_at
                        < _at(_OLD_DAY, 0) + timedelta(days=1),
                    )
                )
            ).scalar_one()
        )
        assert count == 0
        usage_again = (
            await session.execute(
                select(LlmUsageDaily).where(
                    LlmUsageDaily.stat_date == _OLD_DAY,
                    LlmUsageDaily.model == "model-a",
                )
            )
        ).scalar_one()
        assert usage_again.calls == 2


async def test_lock_prevents_duplicate_execution(
    maintenance_runtime: SchedulerRuntime,
) -> None:
    """另一个进程持有锁时，本次直接跳过，不写汇总也不删明细。"""
    factory = maintenance_runtime.factory
    async with factory() as session:
        session.add(_audit_rows()[0])
        await session.commit()

    redis_client = maintenance_runtime.redis_client
    assert redis_client is not None
    async with redis_module.distributed_lock(
        redis_client,
        "scheduler:daily-maintenance",
        30,
    ):
        result = await run_maintenance_once(maintenance_runtime, now=_NOW)

    assert result.skipped is True
    async with factory() as session:
        count = int(
            (
                await session.execute(
                    select(func.count())
                    .select_from(AuditLoginLog)
                    .where(
                        AuditLoginLog.created_at >= _at(_OLD_DAY, 0),
                        AuditLoginLog.created_at
                        < _at(_OLD_DAY, 0) + timedelta(days=1),
                    )
                )
            ).scalar_one()
        )
        assert count == 1


async def test_retention_days_read_from_system_config(
    maintenance_runtime: SchedulerRuntime,
) -> None:
    """保留天数取 system_config：30 天时 19 天前的数据不清理。"""
    factory = maintenance_runtime.factory
    async with factory() as session:
        session.add(
            AuditLoginLog(
                created_at=_at(_RECENT_DAY),
                username="bob",
                user_id=2,
                method="local",
                success=True,
            )
        )
        await session.commit()

    config = maintenance_runtime.config
    await config.set_value("audit.retention_days", 30, actor_id=None)
    kept = await run_maintenance_once(maintenance_runtime, now=_NOW)
    assert kept.details_deleted == 0

    await config.set_value("audit.retention_days", 7, actor_id=None)
    removed = await run_maintenance_once(maintenance_runtime, now=_NOW)
    assert removed.details_deleted == 1


def test_scheduler_disabled_does_not_require_database() -> None:
    settings = make_settings()
    settings.scheduler.enabled = False
    validate_scheduler_settings(settings)


def test_scheduler_enabled_requires_database_config() -> None:
    settings = make_settings()
    settings.scheduler.enabled = True
    settings.db.enabled = False
    with pytest.raises(capability.CapabilityConfigError, match="DB_ENABLED"):
        validate_scheduler_settings(settings)


def test_scheduler_enabled_requires_db_fields() -> None:
    settings = make_settings()
    settings.scheduler.enabled = True
    settings.db.enabled = True
    settings.db.host = ""
    with pytest.raises(capability.CapabilityConfigError, match="DB_HOST"):
        validate_scheduler_settings(settings)


def test_scheduler_redis_missing_host_fails() -> None:
    settings = make_settings()
    settings.scheduler.enabled = True
    settings.db.enabled = True
    settings.db.host = "127.0.0.1"
    settings.db.user = "u"
    settings.db.name = "n"
    settings.redis.enabled = True
    settings.redis.host = ""
    with pytest.raises(capability.CapabilityConfigError, match="REDIS_HOST"):
        validate_scheduler_settings(settings)
