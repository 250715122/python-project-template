"""审计查询的响应模型。"""

from datetime import date
from datetime import datetime

from pydantic import BaseModel
from pydantic import Field


class LoginLogOut(BaseModel):
    """登录日志。"""

    id: int
    created_at: datetime
    username: str
    user_id: int | None
    method: str
    ip: str
    user_agent: str
    success: bool
    fail_reason: str
    request_id: str

    model_config = {"from_attributes": True}


class OperationLogOut(BaseModel):
    """操作日志。"""

    id: int
    created_at: datetime
    actor_id: int | None
    actor_name: str
    module: str
    action: str
    method: str
    path: str
    params: dict[str, object] = Field(default_factory=dict)
    success: bool
    error_msg: str
    duration_ms: int
    request_id: str
    ip: str

    model_config = {"from_attributes": True}


class DataChangeLogOut(BaseModel):
    """数据变更日志。"""

    id: int
    created_at: datetime
    table_name: str
    row_id: str
    action: str
    actor_id: int | None
    actor_name: str
    before_data: dict[str, object] | None
    after_data: dict[str, object] | None
    request_id: str
    summary: str

    model_config = {"from_attributes": True}


class AuditDailySummaryOut(BaseModel):
    """审计日汇总。"""

    id: int
    stat_date: date
    category: str
    user_id: int
    actor_name: str
    event: str
    total_count: int
    success_count: int
    failure_count: int
    duration_ms_sum: int
    duration_ms_max: int

    model_config = {"from_attributes": True}
