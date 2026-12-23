"""审计日志只读查询接口。没有更新和删除接口。"""

from datetime import date
from typing import Any

from fastapi import APIRouter
from fastapi import Query
from fastapi import Request
from sqlalchemy import func
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import ColumnElement

from app.audit.decorate import audit
from app.audit.models import AuditDailySummary
from app.audit.models import AuditDataChangeLog
from app.audit.models import AuditLoginLog
from app.audit.models import AuditOperationLog
from app.audit.schemas import AuditDailySummaryOut
from app.audit.schemas import DataChangeLogOut
from app.audit.schemas import LoginLogOut
from app.audit.schemas import OperationLogOut
from app.core import exceptions
from app.core import response
from app.db.session import DbSession
from app.deps.auth import AdminUser
from app.deps.pagination import Page
from app.deps.pagination import Pagination

router = APIRouter(prefix="/api/audit", tags=["audit"])


async def _page_query(
    db: AsyncSession,
    model: type[AuditLoginLog]
    | type[AuditOperationLog]
    | type[AuditDataChangeLog],
    params: Pagination,
    filters: list[ColumnElement[bool]],
) -> tuple[list[Any], int]:
    stmt = select(model).where(*filters).order_by(model.id.desc())
    count_stmt = select(func.count()).select_from(
        stmt.order_by(None).subquery()
    )
    total = int((await db.execute(count_stmt)).scalar_one())
    rows = (
        await db.execute(stmt.offset(params.offset).limit(params.page_size))
    ).scalars()
    return list(rows.all()), total


@router.get("/login-logs", response_model=response.Resp[Page[LoginLogOut]])
async def list_login_logs(
    db: DbSession,
    unused_admin: AdminUser,
    params: Pagination,
    username: str = "",
    success: bool | None = Query(default=None),
) -> response.Resp[Page[LoginLogOut]]:
    """登录日志分页查询。"""
    filters: list[ColumnElement[bool]] = []
    if username.strip():
        filters.append(AuditLoginLog.username == username.strip())
    if success is not None:
        filters.append(AuditLoginLog.success.is_(success))
    rows, total = await _page_query(db, AuditLoginLog, params, filters)
    return response.ok(
        Page(
            items=[LoginLogOut.model_validate(row) for row in rows],
            total=total,
            page=params.page,
            page_size=params.page_size,
        )
    )


@router.get(
    "/operation-logs",
    response_model=response.Resp[Page[OperationLogOut]],
)
async def list_operation_logs(
    db: DbSession,
    unused_admin: AdminUser,
    params: Pagination,
    module: str = "",
) -> response.Resp[Page[OperationLogOut]]:
    """操作日志分页查询。"""
    filters: list[ColumnElement[bool]] = []
    if module.strip():
        filters.append(AuditOperationLog.module == module.strip())
    rows, total = await _page_query(db, AuditOperationLog, params, filters)
    return response.ok(
        Page(
            items=[OperationLogOut.model_validate(row) for row in rows],
            total=total,
            page=params.page,
            page_size=params.page_size,
        )
    )


@router.get(
    "/daily-summary",
    response_model=response.Resp[Page[AuditDailySummaryOut]],
)
async def list_daily_summary(
    db: DbSession,
    unused_admin: AdminUser,
    params: Pagination,
    category: str = "",
    start: date | None = None,
    end: date | None = None,
) -> response.Resp[Page[AuditDailySummaryOut]]:
    """审计日汇总分页查询，可按类别与日期范围过滤。"""
    filters: list[ColumnElement[bool]] = []
    if category.strip():
        filters.append(AuditDailySummary.category == category.strip())
    if start is not None:
        filters.append(AuditDailySummary.stat_date >= start)
    if end is not None:
        filters.append(AuditDailySummary.stat_date <= end)
    stmt = (
        select(AuditDailySummary)
        .where(*filters)
        .order_by(
            AuditDailySummary.stat_date.desc(),
            AuditDailySummary.category,
            AuditDailySummary.user_id,
            AuditDailySummary.event,
        )
    )
    count_stmt = select(func.count()).select_from(
        stmt.order_by(None).subquery()
    )
    total = int((await db.execute(count_stmt)).scalar_one())
    rows = (
        await db.execute(stmt.offset(params.offset).limit(params.page_size))
    ).scalars()
    return response.ok(
        Page(
            items=[
                AuditDailySummaryOut.model_validate(row) for row in rows.all()
            ],
            total=total,
            page=params.page,
            page_size=params.page_size,
        )
    )


@router.get(
    "/data-changes",
    response_model=response.Resp[Page[DataChangeLogOut]],
)
async def list_data_changes(
    db: DbSession,
    unused_admin: AdminUser,
    params: Pagination,
    table_name: str = "",
) -> response.Resp[Page[DataChangeLogOut]]:
    """数据变更日志分页查询。"""
    filters: list[ColumnElement[bool]] = []
    if table_name.strip():
        filters.append(AuditDataChangeLog.table_name == table_name.strip())
    rows, total = await _page_query(db, AuditDataChangeLog, params, filters)
    return response.ok(
        Page(
            items=[DataChangeLogOut.model_validate(row) for row in rows],
            total=total,
            page=params.page,
            page_size=params.page_size,
        )
    )


@router.get(
    "/data-changes/{log_id}",
    response_model=response.Resp[DataChangeLogOut],
)
@audit("审计", "读取审计")
async def get_data_change(
    log_id: int,
    request: Request,
    db: DbSession,
    unused_admin: AdminUser,
) -> response.Resp[DataChangeLogOut]:
    """查看单条数据变更详情，并记一条读取审计。"""
    row = await db.get(AuditDataChangeLog, log_id)
    if row is None:
        raise exceptions.BizException(
            exceptions.ErrorCode.NOT_FOUND, "日志不存在", http_status=404
        )
    return response.ok(DataChangeLogOut.model_validate(row))
