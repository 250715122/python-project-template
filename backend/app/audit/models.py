"""审计日志表。明细只追加、不修改、不软删除；日汇总由定时任务维护。"""

from datetime import date
from datetime import datetime

from sqlalchemy import BigInteger
from sqlalchemy import Boolean
from sqlalchemy import Date
from sqlalchemy import DateTime
from sqlalchemy import Integer
from sqlalchemy import String
from sqlalchemy import Text
from sqlalchemy import UniqueConstraint
from sqlalchemy import func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped
from sqlalchemy.orm import mapped_column

from app.db.base import Base


class AuditLoginLog(Base):
    """登录日志。

    Attributes:
        username: 尝试登录的用户名。
        user_id: 匹配到的用户 ID，失败时可能为空。
        method: 登录方式：``local`` / ``casdoor``。
        ip: 客户端 IP。
        user_agent: 浏览器标识。
        success: 是否成功。
        fail_reason: 失败原因，成功时为空。
        request_id: 请求追踪 ID。
    """

    __tablename__ = "audit_login_log"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
    username: Mapped[str] = mapped_column(String(64), default="", index=True)
    user_id: Mapped[int | None] = mapped_column(BigInteger, default=None)
    method: Mapped[str] = mapped_column(String(16), default="local")
    ip: Mapped[str] = mapped_column(String(64), default="")
    user_agent: Mapped[str] = mapped_column(String(300), default="")
    success: Mapped[bool] = mapped_column(Boolean, default=False)
    fail_reason: Mapped[str] = mapped_column(String(100), default="")
    request_id: Mapped[str] = mapped_column(String(64), default="")


class AuditOperationLog(Base):
    """操作日志。

    Attributes:
        actor_id: 操作人 ID。
        actor_name: 操作人用户名。
        module: 模块名。
        action: 操作类型。
        method: HTTP 方法。
        path: 请求路径。
        params: 脱敏后的请求参数。
        success: 是否成功。
        error_msg: 失败信息。
        duration_ms: 耗时毫秒。
        request_id: 请求追踪 ID。
        ip: 客户端 IP。
    """

    __tablename__ = "audit_operation_log"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
    actor_id: Mapped[int | None] = mapped_column(BigInteger, default=None)
    actor_name: Mapped[str] = mapped_column(String(64), default="")
    module: Mapped[str] = mapped_column(String(50), default="", index=True)
    action: Mapped[str] = mapped_column(String(50), default="")
    method: Mapped[str] = mapped_column(String(16), default="")
    path: Mapped[str] = mapped_column(String(200), default="")
    params: Mapped[dict[str, object]] = mapped_column(JSONB, default=dict)
    success: Mapped[bool] = mapped_column(Boolean, default=True)
    error_msg: Mapped[str] = mapped_column(String(200), default="")
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    request_id: Mapped[str] = mapped_column(String(64), default="")
    ip: Mapped[str] = mapped_column(String(64), default="")


class AuditDataChangeLog(Base):
    """数据变更日志。

    Attributes:
        table_name: 表名。
        row_id: 行主键。
        action: ``insert`` / ``update`` / ``delete``。
        actor_id: 操作人 ID。
        actor_name: 操作人用户名。
        before_data: 变更前字段。
        after_data: 变更后字段。
        request_id: 请求追踪 ID。
    """

    __tablename__ = "audit_data_change_log"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
    table_name: Mapped[str] = mapped_column(String(64), default="", index=True)
    row_id: Mapped[str] = mapped_column(String(64), default="")
    action: Mapped[str] = mapped_column(String(16), default="update")
    actor_id: Mapped[int | None] = mapped_column(BigInteger, default=None)
    actor_name: Mapped[str] = mapped_column(String(64), default="")
    before_data: Mapped[dict[str, object] | None] = mapped_column(
        JSONB, default=None
    )
    after_data: Mapped[dict[str, object] | None] = mapped_column(
        JSONB, default=None
    )
    request_id: Mapped[str] = mapped_column(String(64), default="")
    # 预留文本，便于后台直接展示摘要，避免前端再拼 JSON。
    summary: Mapped[str] = mapped_column(Text, default="")


class AuditDailySummary(Base):
    """审计日汇总：按“天 × 用户 × 事件”聚合。

    明细超过保留期后由定时任务先写入本表再删除；重复执行使用
    ``GREATEST`` 更新计数，不会翻倍，也能在分批删除中断后继续。
    """

    __tablename__ = "audit_daily_summary"
    __table_args__ = (
        UniqueConstraint(
            "stat_date",
            "category",
            "user_id",
            "event",
            name="uq_audit_daily_summary_dim",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    stat_date: Mapped[date] = mapped_column(Date, index=True)
    category: Mapped[str] = mapped_column(String(20), index=True)
    # 0 表示匿名（登录失败等尚未匹配到用户的记录）。
    user_id: Mapped[int] = mapped_column(BigInteger, default=0, index=True)
    actor_name: Mapped[str] = mapped_column(String(64), default="")
    event: Mapped[str] = mapped_column(String(120), default="")
    total_count: Mapped[int] = mapped_column(BigInteger, default=0)
    success_count: Mapped[int] = mapped_column(BigInteger, default=0)
    failure_count: Mapped[int] = mapped_column(BigInteger, default=0)
    duration_ms_sum: Mapped[int] = mapped_column(BigInteger, default=0)
    duration_ms_max: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
    )
