"""大模型调用日志与日用量汇总。"""

from datetime import date
from datetime import datetime

from sqlalchemy import BigInteger
from sqlalchemy import Boolean
from sqlalchemy import Date
from sqlalchemy import DateTime
from sqlalchemy import Float
from sqlalchemy import Integer
from sqlalchemy import String
from sqlalchemy import Text
from sqlalchemy import UniqueConstraint
from sqlalchemy import func
from sqlalchemy.orm import Mapped
from sqlalchemy.orm import mapped_column

from app.db.base import Base


class LlmCallLog(Base):
    """一次大模型调用记录。

    Attributes:
        user_id: 调用人。
        purpose: 用途。
        alias: 业务别名。
        role: 实际使用的角色：primary / fallback。
        model: 实际模型名。
        attempts: 尝试次数。
        success: 是否成功。
        error_kind: 错误类型。
        http_status: HTTP 状态。
        first_token_ms: 首字耗时。
        duration_ms: 总耗时。
        prompt_tokens: 输入 Token。
        completion_tokens: 输出 Token。
        cached_tokens: 缓存命中 Token。
        cost: 费用估算。
        prompt_text: 提问原文，管理端查看需记读取审计。
        response_text: 回复原文。
        request_id: 请求追踪 ID。
    """

    __tablename__ = "llm_call_log"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
    user_id: Mapped[int | None] = mapped_column(BigInteger, default=None)
    purpose: Mapped[str] = mapped_column(String(50), default="chat")
    alias: Mapped[str] = mapped_column(String(50), default="chat-default")
    role: Mapped[str] = mapped_column(String(16), default="")
    model: Mapped[str] = mapped_column(String(100), default="")
    attempts: Mapped[int] = mapped_column(Integer, default=1)
    success: Mapped[bool] = mapped_column(Boolean, default=False)
    error_kind: Mapped[str] = mapped_column(String(32), default="")
    http_status: Mapped[int | None] = mapped_column(Integer, default=None)
    first_token_ms: Mapped[int | None] = mapped_column(Integer, default=None)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cached_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cost: Mapped[float | None] = mapped_column(Float, default=None)
    prompt_text: Mapped[str] = mapped_column(Text, default="")
    response_text: Mapped[str] = mapped_column(Text, default="")
    request_id: Mapped[str] = mapped_column(String(64), default="")


class LlmUsageDaily(Base):
    """大模型日用量：按“天 × 用户 × 模型”聚合。

    明细清理前由定时任务写入；计数使用 ``GREATEST`` 更新，重复执行
    不会翻倍，长期 Token 与费用统计不会随明细删除而丢失。
    """

    __tablename__ = "llm_usage_daily"
    __table_args__ = (
        UniqueConstraint(
            "stat_date",
            "user_id",
            "model",
            name="uq_llm_usage_daily_dim",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    stat_date: Mapped[date] = mapped_column(Date, index=True)
    # 0 表示匿名或系统调用。
    user_id: Mapped[int] = mapped_column(BigInteger, default=0, index=True)
    model: Mapped[str] = mapped_column(String(100), default="", index=True)
    calls: Mapped[int] = mapped_column(BigInteger, default=0)
    success_calls: Mapped[int] = mapped_column(BigInteger, default=0)
    failure_calls: Mapped[int] = mapped_column(BigInteger, default=0)
    prompt_tokens: Mapped[int] = mapped_column(BigInteger, default=0)
    completion_tokens: Mapped[int] = mapped_column(BigInteger, default=0)
    cached_tokens: Mapped[int] = mapped_column(BigInteger, default=0)
    cost: Mapped[float] = mapped_column(Float, default=0.0)
    duration_ms_sum: Mapped[int] = mapped_column(BigInteger, default=0)
    first_token_ms_sum: Mapped[int] = mapped_column(BigInteger, default=0)
    first_token_count: Mapped[int] = mapped_column(BigInteger, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
    )
