"""部署配置只读视图。

这些项决定进程怎么启动，只能改 ``.env`` 后重启。接口不返回密钥
原文，只标明是否已配置。
"""

from typing import Any

from app.core import config as config_module

_MASK = "已配置"
_EMPTY = "未配置"


def _secret_flag(value: str) -> str:
    return _MASK if value.strip() else _EMPTY


def _item(
    *,
    key: str,
    group_name: str,
    label: str,
    description: str,
    value: str,
    sensitive: bool = False,
) -> dict[str, Any]:
    return {
        "key": key,
        "group_name": group_name,
        "label": label,
        "description": description,
        "value": _secret_flag(value) if sensitive else value,
        "sensitive": sensitive,
        "source": "env",
        "requires_restart": True,
        "editable": False,
    }


def list_bootstrap(settings: config_module.Settings) -> list[dict[str, Any]]:
    """列出启动期部署配置。

    Args:
        settings: 当前进程配置。

    Returns:
        只读配置项列表。
    """
    app = settings.app
    db = settings.db
    redis = settings.redis
    auth = settings.auth
    casdoor = settings.casdoor
    llm = settings.llm
    scheduler = settings.scheduler
    analytics = settings.analytics
    analytics_db = settings.analytics_db
    items = [
        _item(
            key="APP_ENV",
            group_name="应用",
            label="运行环境",
            description="dev / test / prod。修改后需重启。",
            value=app.env,
        ),
        _item(
            key="APP_NAME",
            group_name="应用",
            label="应用名称",
            description="进程显示名。站点标题可在运行时参数中改。",
            value=app.name,
        ),
        _item(
            key="APP_SECRET_KEY",
            group_name="应用",
            label="根密钥",
            description="签名与加密派生密钥，不能进数据库。",
            value=app.secret_key.get_secret_value(),
            sensitive=True,
        ),
        _item(
            key="DB_ENABLED",
            group_name="数据库",
            label="启用 PostgreSQL",
            description="关闭后只运行内核能力。",
            value="true" if db.enabled else "false",
        ),
        _item(
            key="DB_HOST",
            group_name="数据库",
            label="数据库地址",
            description="PostgreSQL 主机。",
            value=db.host,
        ),
        _item(
            key="DB_PORT",
            group_name="数据库",
            label="数据库端口",
            description="PostgreSQL 端口。",
            value=str(db.port),
        ),
        _item(
            key="DB_USER",
            group_name="数据库",
            label="数据库用户",
            description="连接账号。",
            value=db.user,
        ),
        _item(
            key="DB_PASSWORD",
            group_name="数据库",
            label="数据库密码",
            description="只显示是否已配置。",
            value=db.password.get_secret_value(),
            sensitive=True,
        ),
        _item(
            key="DB_NAME",
            group_name="数据库",
            label="业务库名",
            description="业务数据库名称。",
            value=db.name,
        ),
        _item(
            key="REDIS_ENABLED",
            group_name="Redis",
            label="启用 Redis",
            description="会话、限流、分布式锁、页面数据热缓存需要时打开。",
            value="true" if redis.enabled else "false",
        ),
        _item(
            key="REDIS_HOST",
            group_name="Redis",
            label="Redis 地址",
            description="Redis 主机。",
            value=redis.host,
        ),
        _item(
            key="REDIS_PASSWORD",
            group_name="Redis",
            label="Redis 密码",
            description="只显示是否已配置。",
            value=redis.password.get_secret_value(),
            sensitive=True,
        ),
        _item(
            key="AUTH_ENABLED",
            group_name="认证",
            label="启用认证",
            description="关闭后管理端接口不可用。",
            value="true" if auth.enabled else "false",
        ),
        _item(
            key="AUTH_PROVIDER",
            group_name="认证",
            label="认证实现",
            description="local 或 casdoor。",
            value=auth.provider,
        ),
        _item(
            key="AUTH_SESSION_BACKEND",
            group_name="认证",
            label="会话存储",
            description="redis 或 memory。",
            value=auth.session_backend,
        ),
        _item(
            key="CASDOOR_ENDPOINT",
            group_name="Casdoor",
            label="Casdoor 地址",
            description="仅 AUTH_PROVIDER=casdoor 时需要。",
            value=casdoor.endpoint,
        ),
        _item(
            key="CASDOOR_CLIENT_ID",
            group_name="Casdoor",
            label="Casdoor Client ID",
            description="OIDC 客户端标识。",
            value=casdoor.client_id,
        ),
        _item(
            key="CASDOOR_CLIENT_SECRET",
            group_name="Casdoor",
            label="Casdoor 密钥",
            description="只显示是否已配置。",
            value=casdoor.client_secret.get_secret_value(),
            sensitive=True,
        ),
        _item(
            key="LLM_ENABLED",
            group_name="大模型",
            label="启用大模型",
            description="能力开关。端点与模型在大模型页修改。",
            value="true" if llm.enabled else "false",
        ),
        _item(
            key="LLM_ALLOW_INSECURE_URL",
            group_name="大模型",
            label="允许不安全地址",
            description="安全底线，仅开发联调打开。",
            value="true" if llm.allow_insecure_url else "false",
        ),
        _item(
            key="ANALYTICS_ENABLED",
            group_name="只读数据源",
            label="启用只读数据源",
            description="能力开关。首个实现为 StarRocks，只做查询。",
            value="true" if analytics.enabled else "false",
        ),
        _item(
            key="ANALYTICS_DB_HOST",
            group_name="只读数据源",
            label="只读库地址",
            description="外部只读库主机，改完需重启。",
            value=analytics_db.host,
        ),
        _item(
            key="ANALYTICS_DB_PORT",
            group_name="只读数据源",
            label="只读库端口",
            description="MySQL 协议端口。",
            value=str(analytics_db.port),
        ),
        _item(
            key="ANALYTICS_DB_USER",
            group_name="只读数据源",
            label="只读库账号",
            description="应只授予 SELECT 权限。",
            value=analytics_db.user,
        ),
        _item(
            key="ANALYTICS_DB_PASSWORD",
            group_name="只读数据源",
            label="只读库密码",
            description="只显示是否已配置。",
            value=analytics_db.password.get_secret_value(),
            sensitive=True,
        ),
        _item(
            key="ANALYTICS_DB_NAME",
            group_name="只读数据源",
            label="只读库名",
            description="分析库名称，不纳入 Alembic 迁移。",
            value=analytics_db.name,
        ),
        _item(
            key="SCHEDULER_ENABLED",
            group_name="定时任务",
            label="启用定时任务",
            description="独立进程开关。",
            value="true" if scheduler.enabled else "false",
        ),
        _item(
            key="SCHEDULER_HOUR",
            group_name="定时任务",
            label="执行小时（UTC）",
            description="改完需重启调度进程。",
            value=str(scheduler.hour),
        ),
        _item(
            key="SCHEDULER_MINUTE",
            group_name="定时任务",
            label="执行分钟",
            description="改完需重启调度进程。",
            value=str(scheduler.minute),
        ),
    ]
    return items
