"""审计与大模型明细的日汇总、按批清理。

执行顺序对每个自然日固定为：先汇总，再分批删除该日明细。
汇总使用 ``INSERT ... ON CONFLICT DO UPDATE``，计数取 ``GREATEST``，
因此重复执行不会翻倍；如果删除中途退出，下一次会保留已有汇总并
继续删除剩余明细。
"""

from dataclasses import dataclass
from datetime import UTC
from datetime import date
from datetime import datetime
from datetime import time
from datetime import timedelta
from typing import Any
from typing import cast

from loguru import logger
from sqlalchemy import Date
from sqlalchemy import Select
from sqlalchemy import case
from sqlalchemy import delete
from sqlalchemy import func
from sqlalchemy import literal
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.audit.models import AuditDailySummary
from app.audit.models import AuditDataChangeLog
from app.audit.models import AuditLoginLog
from app.audit.models import AuditOperationLog
from app.llm.models import LlmCallLog
from app.llm.models import LlmUsageDaily
from app.modules.system.config_service import ConfigService

type AuditLogModel = (
    type[AuditLoginLog] | type[AuditOperationLog] | type[AuditDataChangeLog]
)
type DetailModel = AuditLogModel | type[LlmCallLog]

_RETENTION_KEY = "audit.retention_days"


@dataclass(frozen=True)
class MaintenanceResult:
    """一次清理任务的执行结果。

    Attributes:
        retention_days: 本次使用的保留天数。
        days_processed: 处理过的自然日数量（审计与 LLM 分开计数）。
        summaries_written: 写入或更新的日汇总行数。
        details_deleted: 删除的明细行数。
        skipped: 是否因未拿到分布式锁而跳过。
    """

    retention_days: int
    days_processed: int = 0
    summaries_written: int = 0
    details_deleted: int = 0
    skipped: bool = False


class DailyMaintenanceService:
    """按保留期汇总并删除审计 / 大模型明细。"""

    def __init__(
        self,
        factory: async_sessionmaker[AsyncSession],
        config_service: ConfigService,
        *,
        batch_size: int = 1000,
    ) -> None:
        """绑定会话工厂、配置服务与批大小。"""
        self._factory = factory
        self._config = config_service
        self._batch_size = batch_size

    async def run(self, *, now: datetime | None = None) -> MaintenanceResult:
        """执行一次清理。

        Args:
            now: 当前时间，测试可注入；默认取 UTC 当前时间。

        Returns:
            执行结果。
        """
        retention = await self._config.get_int(_RETENTION_KEY)
        current = now or datetime.now(UTC)
        cutoff = current - timedelta(days=retention)
        days = 0
        summaries = 0
        deleted = 0

        audit_models: tuple[AuditLogModel, ...] = (
            AuditLoginLog,
            AuditOperationLog,
            AuditDataChangeLog,
        )
        audit_days: set[date] = set()
        for model in audit_models:
            audit_days.update(await self._expired_days(model, cutoff))
        for day in sorted(audit_days):
            if _day_bounds(day)[1] > cutoff:
                # 该日仍有部分时间在保留期内，等完整过期后再处理。
                continue
            summaries += await self._summarize_audit_day(day)
            for model in audit_models:
                deleted += await self._delete_day(model, day)
            days += 1

        for day in await self._expired_days(LlmCallLog, cutoff):
            if _day_bounds(day)[1] > cutoff:
                continue
            summaries += await self._summarize_llm_day(day)
            deleted += await self._delete_day(LlmCallLog, day)
            days += 1

        result = MaintenanceResult(
            retention_days=retention,
            days_processed=days,
            summaries_written=summaries,
            details_deleted=deleted,
        )
        logger.info(
            "明细清理完成: retention_days={} days={} summaries={} deleted={}",
            retention,
            days,
            summaries,
            deleted,
        )
        return result

    async def _expired_days(
        self, model: DetailModel, cutoff: datetime
    ) -> list[date]:
        """返回存在早于 cut-off 明细的自然日（UTC）。"""
        day_expr = func.date(func.timezone("UTC", model.created_at))
        stmt = (
            select(day_expr)
            .where(model.created_at < cutoff)
            .group_by(day_expr)
            .order_by(day_expr)
        )
        async with self._factory() as session:
            rows = (await session.execute(stmt)).scalars().all()
        return [row for row in rows if isinstance(row, date)]

    async def _summarize_audit_day(self, day: date) -> int:
        """写入某一天的审计汇总，返回写入/更新的行数。"""
        async with self._factory() as session:
            written = 0
            written += await _upsert_audit(session, _login_select(day))
            written += await _upsert_audit(session, _operation_select(day))
            written += await _upsert_audit(session, _change_select(day))
            await session.commit()
        return written

    async def _summarize_llm_day(self, day: date) -> int:
        """写入某一天的大模型用量汇总。"""
        async with self._factory() as session:
            written = await _upsert_llm(session, _llm_select(day))
            await session.commit()
        return written

    async def _delete_day(self, model: DetailModel, day: date) -> int:
        """分批删除某一天的全部明细，每批独立事务。"""
        start, end = _day_bounds(day)
        deleted = 0
        while True:
            async with self._factory() as session:
                subquery = (
                    select(model.id)
                    .where(
                        model.created_at >= start,
                        model.created_at < end,
                    )
                    .order_by(model.id)
                    .limit(self._batch_size)
                    .scalar_subquery()
                )
                stmt = (
                    delete(model)
                    .where(model.id.in_(subquery))
                    .execution_options(synchronize_session=False)
                )
                result = await session.execute(stmt)
                await session.commit()
                cursor = cast(CursorResult[Any], result)
                count = int(cursor.rowcount or 0)
            deleted += count
            if count < self._batch_size:
                return deleted


def _day_bounds(day: date) -> tuple[datetime, datetime]:
    """返回 UTC 自然日的起止时间。"""
    start = datetime.combine(day, time.min, tzinfo=UTC)
    return start, start + timedelta(days=1)


def _login_select(day: date) -> Select[tuple[Any, ...]]:
    start, end = _day_bounds(day)
    stmt = (
        select(
            literal(day, Date).label("stat_date"),
            literal("login").label("category"),
            func.coalesce(AuditLoginLog.user_id, 0).label("user_id"),
            func.coalesce(func.max(AuditLoginLog.username), "").label(
                "actor_name"
            ),
            AuditLoginLog.method.label("event"),
            func.count().label("total_count"),
            func.coalesce(
                func.sum(case((AuditLoginLog.success.is_(True), 1), else_=0)),
                0,
            ).label("success_count"),
            func.coalesce(
                func.sum(case((AuditLoginLog.success.is_(False), 1), else_=0)),
                0,
            ).label("failure_count"),
            literal(0).label("duration_ms_sum"),
            literal(0).label("duration_ms_max"),
        )
        .where(
            AuditLoginLog.created_at >= start,
            AuditLoginLog.created_at < end,
        )
        .group_by(AuditLoginLog.user_id, AuditLoginLog.method)
    )
    return cast(Select[tuple[Any, ...]], stmt)


def _operation_select(day: date) -> Select[tuple[Any, ...]]:
    start, end = _day_bounds(day)
    stmt = (
        select(
            literal(day, Date).label("stat_date"),
            literal("operation").label("category"),
            func.coalesce(AuditOperationLog.actor_id, 0).label("user_id"),
            func.coalesce(func.max(AuditOperationLog.actor_name), "").label(
                "actor_name"
            ),
            func.concat(
                AuditOperationLog.module,
                ":",
                AuditOperationLog.action,
            ).label("event"),
            func.count().label("total_count"),
            func.coalesce(
                func.sum(
                    case((AuditOperationLog.success.is_(True), 1), else_=0)
                ),
                0,
            ).label("success_count"),
            func.coalesce(
                func.sum(
                    case((AuditOperationLog.success.is_(False), 1), else_=0)
                ),
                0,
            ).label("failure_count"),
            func.coalesce(func.sum(AuditOperationLog.duration_ms), 0).label(
                "duration_ms_sum"
            ),
            func.coalesce(func.max(AuditOperationLog.duration_ms), 0).label(
                "duration_ms_max"
            ),
        )
        .where(
            AuditOperationLog.created_at >= start,
            AuditOperationLog.created_at < end,
        )
        .group_by(
            AuditOperationLog.actor_id,
            AuditOperationLog.module,
            AuditOperationLog.action,
        )
    )
    return cast(Select[tuple[Any, ...]], stmt)


def _change_select(day: date) -> Select[tuple[Any, ...]]:
    start, end = _day_bounds(day)
    stmt = (
        select(
            literal(day, Date).label("stat_date"),
            literal("change").label("category"),
            func.coalesce(AuditDataChangeLog.actor_id, 0).label("user_id"),
            func.coalesce(func.max(AuditDataChangeLog.actor_name), "").label(
                "actor_name"
            ),
            func.concat(
                AuditDataChangeLog.table_name,
                ":",
                AuditDataChangeLog.action,
            ).label("event"),
            func.count().label("total_count"),
            func.count().label("success_count"),
            literal(0).label("failure_count"),
            literal(0).label("duration_ms_sum"),
            literal(0).label("duration_ms_max"),
        )
        .where(
            AuditDataChangeLog.created_at >= start,
            AuditDataChangeLog.created_at < end,
        )
        .group_by(
            AuditDataChangeLog.actor_id,
            AuditDataChangeLog.table_name,
            AuditDataChangeLog.action,
        )
    )
    return cast(Select[tuple[Any, ...]], stmt)


def _llm_select(day: date) -> Select[tuple[Any, ...]]:
    start, end = _day_bounds(day)
    stmt = (
        select(
            literal(day, Date).label("stat_date"),
            func.coalesce(LlmCallLog.user_id, 0).label("user_id"),
            LlmCallLog.model.label("model"),
            func.count().label("calls"),
            func.coalesce(
                func.sum(case((LlmCallLog.success.is_(True), 1), else_=0)),
                0,
            ).label("success_calls"),
            func.coalesce(
                func.sum(case((LlmCallLog.success.is_(False), 1), else_=0)),
                0,
            ).label("failure_calls"),
            func.coalesce(func.sum(LlmCallLog.prompt_tokens), 0).label(
                "prompt_tokens"
            ),
            func.coalesce(func.sum(LlmCallLog.completion_tokens), 0).label(
                "completion_tokens"
            ),
            func.coalesce(func.sum(LlmCallLog.cached_tokens), 0).label(
                "cached_tokens"
            ),
            func.coalesce(func.sum(LlmCallLog.cost), 0.0).label("cost"),
            func.coalesce(func.sum(LlmCallLog.duration_ms), 0).label(
                "duration_ms_sum"
            ),
            func.coalesce(func.sum(LlmCallLog.first_token_ms), 0).label(
                "first_token_ms_sum"
            ),
            func.count(LlmCallLog.first_token_ms).label("first_token_count"),
        )
        .where(
            LlmCallLog.created_at >= start,
            LlmCallLog.created_at < end,
        )
        .group_by(LlmCallLog.user_id, LlmCallLog.model)
    )
    return cast(Select[tuple[Any, ...]], stmt)


async def _upsert_audit(
    session: AsyncSession, select_stmt: Select[tuple[Any, ...]]
) -> int:
    base = insert(AuditDailySummary).from_select(
        [
            "stat_date",
            "category",
            "user_id",
            "actor_name",
            "event",
            "total_count",
            "success_count",
            "failure_count",
            "duration_ms_sum",
            "duration_ms_max",
        ],
        select_stmt,
    )
    stmt = base.on_conflict_do_update(
        index_elements=["stat_date", "category", "user_id", "event"],
        set_={
            "actor_name": base.excluded.actor_name,
            "total_count": func.greatest(
                AuditDailySummary.total_count, base.excluded.total_count
            ),
            "success_count": func.greatest(
                AuditDailySummary.success_count, base.excluded.success_count
            ),
            "failure_count": func.greatest(
                AuditDailySummary.failure_count, base.excluded.failure_count
            ),
            "duration_ms_sum": func.greatest(
                AuditDailySummary.duration_ms_sum,
                base.excluded.duration_ms_sum,
            ),
            "duration_ms_max": func.greatest(
                AuditDailySummary.duration_ms_max,
                base.excluded.duration_ms_max,
            ),
            "updated_at": func.now(),
        },
    )
    result = await session.execute(stmt)
    return int(cast(CursorResult[Any], result).rowcount or 0)


async def _upsert_llm(
    session: AsyncSession, select_stmt: Select[tuple[Any, ...]]
) -> int:
    base = insert(LlmUsageDaily).from_select(
        [
            "stat_date",
            "user_id",
            "model",
            "calls",
            "success_calls",
            "failure_calls",
            "prompt_tokens",
            "completion_tokens",
            "cached_tokens",
            "cost",
            "duration_ms_sum",
            "first_token_ms_sum",
            "first_token_count",
        ],
        select_stmt,
    )
    stmt = base.on_conflict_do_update(
        index_elements=["stat_date", "user_id", "model"],
        set_={
            "calls": func.greatest(LlmUsageDaily.calls, base.excluded.calls),
            "success_calls": func.greatest(
                LlmUsageDaily.success_calls, base.excluded.success_calls
            ),
            "failure_calls": func.greatest(
                LlmUsageDaily.failure_calls, base.excluded.failure_calls
            ),
            "prompt_tokens": func.greatest(
                LlmUsageDaily.prompt_tokens, base.excluded.prompt_tokens
            ),
            "completion_tokens": func.greatest(
                LlmUsageDaily.completion_tokens,
                base.excluded.completion_tokens,
            ),
            "cached_tokens": func.greatest(
                LlmUsageDaily.cached_tokens, base.excluded.cached_tokens
            ),
            "cost": func.greatest(LlmUsageDaily.cost, base.excluded.cost),
            "duration_ms_sum": func.greatest(
                LlmUsageDaily.duration_ms_sum,
                base.excluded.duration_ms_sum,
            ),
            "first_token_ms_sum": func.greatest(
                LlmUsageDaily.first_token_ms_sum,
                base.excluded.first_token_ms_sum,
            ),
            "first_token_count": func.greatest(
                LlmUsageDaily.first_token_count,
                base.excluded.first_token_count,
            ),
            "updated_at": func.now(),
        },
    )
    result = await session.execute(stmt)
    return int(cast(CursorResult[Any], result).rowcount or 0)
