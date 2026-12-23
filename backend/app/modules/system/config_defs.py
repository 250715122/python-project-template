"""系统参数定义：键、类型、取值范围与默认值来源。

运行时值存在 ``system_config``。环境变量只作为首次写入的默认值，
之后以后台修改为准。
"""

from dataclasses import dataclass
from typing import Literal

from app.core import config as config_module

ValueType = Literal["int", "bool", "str", "enum"]


@dataclass(frozen=True)
class ConfigDef:
    """单个系统参数的定义。

    Attributes:
        key: 参数键。
        value_type: 值类型。
        group_name: 后台分组。
        label: 显示名。
        description: 说明。
        minimum: 整数最小值，仅 ``int`` 使用。
        maximum: 整数最大值，仅 ``int`` 使用。
        max_length: 字符串最大长度，仅 ``str`` 使用。
        choices: 枚举可选值，仅 ``enum`` 使用。
        requires_restart: 修改后是否需要重启进程。运行时参数默认否。
    """

    key: str
    value_type: ValueType
    group_name: str
    label: str
    description: str
    minimum: int | None = None
    maximum: int | None = None
    max_length: int | None = None
    choices: tuple[str, ...] = ()
    requires_restart: bool = False


CONFIG_DEFS: tuple[ConfigDef, ...] = (
    ConfigDef(
        key="auth.session_ttl_seconds",
        value_type="int",
        group_name="认证",
        label="会话时长（秒）",
        description="新登录会话的有效期，已登录会话不受影响。",
        minimum=60,
        maximum=7 * 24 * 3600,
    ),
    ConfigDef(
        key="auth.max_login_failures",
        value_type="int",
        group_name="认证",
        label="登录失败锁定次数",
        description="同一账号或同一 IP 连续失败达到该次数后锁定。",
        minimum=1,
        maximum=20,
    ),
    ConfigDef(
        key="auth.lock_seconds",
        value_type="int",
        group_name="认证",
        label="登录锁定时长（秒）",
        description="达到失败次数后的锁定时间。",
        minimum=60,
        maximum=24 * 3600,
    ),
    ConfigDef(
        key="auth.local_login_enabled",
        value_type="bool",
        group_name="认证",
        label="开放本地应急账号登录",
        description="接入 Casdoor 后，是否仍允许本地账号登录。",
    ),
    ConfigDef(
        key="auth.default_role",
        value_type="enum",
        group_name="认证",
        label="新用户默认角色",
        description="Casdoor 首次登录自动建用户时使用的角色。",
        choices=("user", "admin"),
    ),
    ConfigDef(
        key="site.title",
        value_type="str",
        group_name="站点",
        label="站点标题",
        description="登录页与浏览器标题。",
        max_length=80,
    ),
    ConfigDef(
        key="site.announcement",
        value_type="str",
        group_name="站点",
        label="站点公告",
        description="展示在概览页，可留空。",
        max_length=500,
    ),
    ConfigDef(
        key="audit.retention_days",
        value_type="int",
        group_name="审计",
        label="审计与大模型明细保留天数",
        description="审计和大模型调用明细的保留天数，清理由定时任务执行。",
        minimum=1,
        maximum=365,
    ),
)

CONFIG_BY_KEY: dict[str, ConfigDef] = {item.key: item for item in CONFIG_DEFS}


def default_values(settings: config_module.Settings) -> dict[str, str]:
    """根据环境配置生成首次写入的默认值。

    Args:
        settings: 应用配置。

    Returns:
        键到字符串值的映射。
    """
    local_login = "true" if settings.auth.local_login_enabled else "false"
    return {
        "auth.session_ttl_seconds": str(settings.auth.session_ttl_seconds),
        "auth.max_login_failures": str(settings.auth.max_login_failures),
        "auth.lock_seconds": str(settings.auth.lock_seconds),
        "auth.local_login_enabled": local_login,
        "auth.default_role": "user",
        "site.title": settings.app.name[:80],
        "site.announcement": "",
        "audit.retention_days": str(settings.audit.retention_days),
    }


def normalize_value(defn: ConfigDef, raw: object) -> str:
    """校验并规范化写入值。

    Args:
        defn: 参数定义。
        raw: 调用方传入的原始值。

    Returns:
        规范化后的字符串值。

    Raises:
        ValueError: 类型不符或超出范围。
    """
    if defn.value_type == "int":
        return _normalize_int(defn, raw)
    if defn.value_type == "bool":
        return _normalize_bool(raw)
    text = "" if raw is None else str(raw).strip()
    if defn.value_type == "enum":
        if text not in defn.choices:
            allowed = " / ".join(defn.choices)
            raise ValueError(f"只允许 {allowed}")
        return text
    limit = defn.max_length or 500
    if len(text) > limit:
        raise ValueError(f"长度不能超过 {limit}")
    return text


def _normalize_int(defn: ConfigDef, raw: object) -> str:
    if isinstance(raw, bool) or not isinstance(raw, (int, str)):
        raise ValueError("必须是整数")
    try:
        number = int(str(raw).strip())
    except ValueError as exc:
        raise ValueError("必须是整数") from exc
    if defn.minimum is not None and number < defn.minimum:
        raise ValueError(f"不能小于 {defn.minimum}")
    if defn.maximum is not None and number > defn.maximum:
        raise ValueError(f"不能大于 {defn.maximum}")
    return str(number)


def _normalize_bool(raw: object) -> str:
    if isinstance(raw, bool):
        return "true" if raw else "false"
    text = str(raw).strip().lower()
    if text in {"true", "1", "yes"}:
        return "true"
    if text in {"false", "0", "no"}:
        return "false"
    raise ValueError("必须是布尔值")
