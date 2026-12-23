"""应用配置：全部来自环境变量，按功能前缀分组。

代码中不写真实地址、账号与密钥。默认值要么为空，要么是无害的开发值。
后续阶段新增的分组在对应阶段加入。
"""

from typing import Annotated
from typing import Literal

from pydantic import BaseModel
from pydantic import Field
from pydantic import SecretStr
from pydantic import field_validator
from pydantic import model_validator
from pydantic_settings import BaseSettings
from pydantic_settings import NoDecode
from pydantic_settings import SettingsConfigDict
from sqlalchemy import URL

# 从 backend/ 启动时读取上一级的 .env；后者覆盖前者。
_ENV_FILES = (".env", "../.env")
_MIN_PROD_SECRET_LENGTH = 32


def _group_config(prefix: str) -> SettingsConfigDict:
    return SettingsConfigDict(
        env_prefix=prefix,
        env_file=_ENV_FILES,
        env_file_encoding="utf-8",
        extra="ignore",
    )


class AppSettings(BaseSettings):
    """应用基础配置（``APP_*``）。"""

    model_config = _group_config("APP_")

    env: Literal["dev", "test", "prod"] = "dev"
    name: str = "python-project-template"
    secret_key: SecretStr = SecretStr("")
    cors_origins: Annotated[list[str], NoDecode] = Field(default_factory=list)
    # 开发时前端地址，Casdoor 回调成功后跳回这里；留空则跳 ``/``。
    frontend_url: str = ""

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        """支持逗号分隔的字符串，并禁止通配符。"""
        if isinstance(value, str):
            value = [item.strip() for item in value.split(",")]
        if isinstance(value, list):
            value = [item for item in value if item]
            if "*" in value:
                raise ValueError(
                    "APP_CORS_ORIGINS 不允许使用 *，请列出具体来源"
                )
        return value

    @property
    def is_prod(self) -> bool:
        """是否生产环境。"""
        return self.env == "prod"


class LogSettings(BaseSettings):
    """日志配置（``LOG_*``）。"""

    model_config = _group_config("LOG_")

    level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    # 为空表示不写文件，只输出到控制台。
    dir: str = "logs"
    json_format: bool = Field(default=False, validation_alias="LOG_JSON")
    retention_days: int = Field(default=30, ge=1)


class DatabaseSettings(BaseSettings):
    """主库 PostgreSQL 配置（``DB_*``）。"""

    model_config = _group_config("DB_")

    # PostgreSQL 是模板固定的数据库，默认开启；仅在只想运行内核
    # （配置、日志、健康检查）时才关闭。关闭后不创建引擎、不探测。
    enabled: bool = True
    host: str = ""
    port: int = 5432
    user: str = ""
    password: SecretStr = SecretStr("")
    name: str = ""
    test_name: str = ""
    pool_size: int = Field(default=10, ge=1)
    max_overflow: int = Field(default=10, ge=0)

    @field_validator("test_name")
    @classmethod
    def _test_name_must_look_like_test(cls, value: str) -> str:
        """测试库名必须含 test，防止测试误连业务库。"""
        if value and "test" not in value.lower():
            raise ValueError("DB_TEST_NAME 必须包含 test，拒绝使用该库名")
        return value

    def url(self, database: str | None = None) -> URL:
        """构造异步连接地址。

        用 ``URL.create`` 而不是拼字符串，密码里的特殊字符无需转义，
        也不会因为 repr 而泄露（``URL`` 的 repr 会隐藏密码）。

        Args:
            database: 库名；为空时用 ``DB_NAME``。测试传 ``test_name``。

        Returns:
            ``postgresql+asyncpg`` 的连接地址。
        """
        return URL.create(
            "postgresql+asyncpg",
            username=self.user or None,
            password=self.password.get_secret_value() or None,
            host=self.host or None,
            port=self.port,
            database=(database if database is not None else self.name) or None,
        )


class RedisSettings(BaseSettings):
    """Redis 配置（``REDIS_*``）。"""

    model_config = _group_config("REDIS_")

    # 默认关闭：只有启用了需要 Redis 的能力（会话、限流、分布式锁、
    # 页面数据热缓存）才需要打开。关闭时不创建连接，也不参与 /ready。
    enabled: bool = False
    host: str = ""
    port: int = 6379
    password: SecretStr = SecretStr("")
    db: int = Field(default=0, ge=0)
    test_db: int = Field(default=15, ge=0)
    # 页面数据默认过期秒数；0 表示启用 Redis 但不写入热缓存。
    cache_ttl: int = Field(default=60, ge=0, le=86400)
    # 超时要短：/ready 探测不能被一个挂掉的 Redis 长时间拖住。
    connect_timeout: float = Field(default=3.0, gt=0)
    socket_timeout: float = Field(default=3.0, gt=0)


class AuthSettings(BaseSettings):
    """认证配置（``AUTH_*`` 与 ``ADMIN_INIT_*``）。

    认证是可选能力，默认关闭。``provider`` 选 ``local`` 时零外部依赖；
    ``session_backend`` 选 ``redis`` 时需要同时启用 Redis 能力。
    """

    model_config = _group_config("AUTH_")

    enabled: bool = False
    provider: Literal["local", "casdoor"] = "local"
    # memory 仅限单进程开发与测试；多进程、多实例必须用 redis。
    session_backend: Literal["memory", "redis"] = "memory"
    # 接入 Casdoor 后，是否仍保留本地账号作为应急入口。
    local_login_enabled: bool = True
    session_ttl_seconds: int = Field(default=8 * 3600, ge=60)
    cookie_name: str = "session_id"
    # 登录失败锁定：同一账号或同一 IP 连续失败达到次数后锁定一段时间。
    max_login_failures: int = Field(default=5, ge=1)
    lock_seconds: int = Field(default=900, ge=1)
    # 首个管理员：启动时若不存在则创建，首次登录强制改密。
    admin_init_username: str = Field(
        default="", validation_alias="ADMIN_INIT_USERNAME"
    )
    admin_init_password: SecretStr = Field(
        default=SecretStr(""), validation_alias="ADMIN_INIT_PASSWORD"
    )


class CasdoorSettings(BaseSettings):
    """Casdoor OIDC 配置（``CASDOOR_*``）。

    仅在 ``AUTH_PROVIDER=casdoor`` 时需要。地址与密钥全部来自环境变量。
    """

    model_config = _group_config("CASDOOR_")

    endpoint: str = ""
    client_id: str = ""
    client_secret: SecretStr = SecretStr("")
    scopes: str = "openid profile email"
    # 生产必须显式配置且在 Casdoor 白名单内；开发留空则按请求地址生成。
    redirect_uri: str = ""
    # 私有 CA 证书路径；留空使用系统证书。禁止关闭 TLS 校验。
    ca_bundle: str = ""


class AuditSettings(BaseSettings):
    """审计配置（``AUDIT_*``）。

    保留天数的运行时值存在 ``system_config``；这里只提供首次写入的默认值。
    """

    model_config = _group_config("AUDIT_")

    retention_days: int = Field(default=7, ge=1, le=365)


class SchedulerSettings(BaseSettings):
    """定时任务配置（``SCHEDULER_*``）。

    定时任务在独立进程运行，不随 Web worker 启动。时间按 UTC 解释，
    避免部署机器时区不同导致执行时间漂移。
    """

    model_config = _group_config("SCHEDULER_")

    enabled: bool = False
    hour: int = Field(default=2, ge=0, le=23)
    minute: int = Field(default=0, ge=0, le=59)
    # 每批删除的行数；越小事务越短，但总耗时略增。
    batch_size: int = Field(default=1000, ge=1, le=100000)
    # 分布式锁过期时间；任务异常退出后最多阻塞这么久。
    lock_ttl_seconds: int = Field(default=1800, ge=60, le=86400)


class LlmSettings(BaseSettings):
    """大模型配置（``LLM_*``）。

    可选能力，默认关闭。启用后地址、密钥和主用模型必填。
    ``base_url`` 指向任意 OpenAI 兼容网关，代码里不写具体厂商地址。
    """

    model_config = _group_config("LLM_")

    enabled: bool = False
    base_url: str = ""
    api_key: SecretStr = SecretStr("")
    primary_model: str = "deepseek-flash"
    fallback_model: str = "deepseek-v4-pro"
    # 开发联调才打开：允许 http 与回环地址。
    allow_insecure_url: bool = False


class AnalyticsSettings(BaseSettings):
    """只读数据源开关与查询保护（``ANALYTICS_*``）。

    可选能力，默认关闭。连接信息在 ``ANALYTICS_DB_*``。
    """

    model_config = _group_config("ANALYTICS_")

    enabled: bool = False
    query_timeout: float = Field(default=10.0, gt=0)
    max_rows: int = Field(default=1000, ge=1, le=100000)
    slow_query_ms: int = Field(default=1000, ge=0)
    pool_size: int = Field(default=5, ge=1)
    max_overflow: int = Field(default=5, ge=0)
    # 查询结果热缓存秒数；0 表示不缓存。Redis 未启用时即使大于 0 也不生效。
    cache_ttl: int = Field(default=60, ge=0, le=86400)


class AnalyticsDbSettings(BaseSettings):
    """只读数据源连接（``ANALYTICS_DB_*``）。

    首个实现走 MySQL 协议（StarRocks 等），与业务主库完全隔离。
    """

    model_config = _group_config("ANALYTICS_DB_")

    host: str = ""
    port: int = 9030
    user: str = ""
    password: SecretStr = SecretStr("")
    name: str = ""

    def url(self) -> URL:
        """构造异步连接地址。

        Returns:
            ``mysql+aiomysql`` 的连接地址。密码中的特殊字符无需转义。
        """
        return URL.create(
            "mysql+aiomysql",
            username=self.user or None,
            password=self.password.get_secret_value() or None,
            host=self.host or None,
            port=self.port,
            database=self.name or None,
            query={"charset": "utf8mb4"},
        )


class Settings(BaseModel):
    """全部配置的聚合。"""

    app: AppSettings = Field(default_factory=AppSettings)
    log: LogSettings = Field(default_factory=LogSettings)
    db: DatabaseSettings = Field(default_factory=DatabaseSettings)
    redis: RedisSettings = Field(default_factory=RedisSettings)
    auth: AuthSettings = Field(default_factory=AuthSettings)
    casdoor: CasdoorSettings = Field(default_factory=CasdoorSettings)
    audit: AuditSettings = Field(default_factory=AuditSettings)
    scheduler: SchedulerSettings = Field(default_factory=SchedulerSettings)
    llm: LlmSettings = Field(default_factory=LlmSettings)
    analytics: AnalyticsSettings = Field(default_factory=AnalyticsSettings)
    analytics_db: AnalyticsDbSettings = Field(
        default_factory=AnalyticsDbSettings
    )

    @model_validator(mode="after")
    def _check_prod(self) -> "Settings":
        """生产环境必须配置足够长的 APP_SECRET_KEY。"""
        if self.app.is_prod:
            secret = self.app.secret_key.get_secret_value()
            if len(secret) < _MIN_PROD_SECRET_LENGTH:
                raise ValueError(
                    "生产环境 APP_SECRET_KEY 至少需要 "
                    f"{_MIN_PROD_SECRET_LENGTH} 个字符"
                )
        return self


def load_settings() -> Settings:
    """从环境变量与 .env 加载配置。"""
    return Settings()
