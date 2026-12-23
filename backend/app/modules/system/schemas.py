"""系统参数与概览的请求 / 响应模型。"""

from datetime import datetime

from pydantic import BaseModel
from pydantic import Field


class SiteInfo(BaseModel):
    """公开的站点信息。"""

    title: str
    announcement: str


class ConfigItem(BaseModel):
    """后台展示的单个系统参数。"""

    key: str
    value: str
    default_value: str = ""
    value_type: str
    group_name: str
    label: str
    description: str
    minimum: int | None = None
    maximum: int | None = None
    max_length: int | None = None
    choices: list[str] = Field(default_factory=list)
    source: str = "env"
    requires_restart: bool = False
    editable: bool = True


class BootstrapConfigItem(BaseModel):
    """只读的部署配置。"""

    key: str
    group_name: str
    label: str
    description: str
    value: str
    sensitive: bool = False
    source: str = "env"
    requires_restart: bool = True
    editable: bool = False


class ConfigUpdateRequest(BaseModel):
    """更新系统参数。"""

    value: str | int | bool


class ConfigHistoryItem(BaseModel):
    """一条配置变更历史。"""

    id: int
    created_at: datetime
    key: str
    old_value: str
    new_value: str
    action: str
    actor_id: int | None
    actor_name: str


class ConfigSnapshotOut(BaseModel):
    """加密后的配置快照。"""

    ciphertext: str
    exported_at: str


class ConfigImportRequest(BaseModel):
    """导入加密快照。"""

    ciphertext: str = Field(min_length=1)


class ConfigImportOut(BaseModel):
    """导入结果。"""

    written: int


class CapabilityStatus(BaseModel):
    """单个能力的启用与就绪状态。"""

    name: str
    enabled: bool
    ready: str


class OverviewOut(BaseModel):
    """管理端概览：站点信息与能力状态。"""

    site: SiteInfo
    capabilities: list[CapabilityStatus]
    auth_provider: str
    local_login_enabled: bool
