"""应用配置：全部来自环境变量，按功能前缀分组。

代码中不写真实地址、账号与密钥。默认值要么为空，要么是无害的开发值。
后续阶段新增的分组（``CASDOOR_*``、``LLM_*`` 等）在对应阶段加入。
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

    # 默认关闭：只有启用了需要 Redis 的能力（会话、限流、分布式锁）
    # 才需要打开。关闭时不创建连接，也不参与 /ready。
    enabled: bool = False
    host: str = ""
    port: int = 6379
    password: SecretStr = SecretStr("")
    db: int = Field(default=0, ge=0)
    test_db: int = Field(default=15, ge=0)
    # 超时要短：/ready 探测不能被一个挂掉的 Redis 长时间拖住。
    connect_timeout: float = Field(default=3.0, gt=0)
    socket_timeout: float = Field(default=3.0, gt=0)

    @model_validator(mode="after")
    def _test_db_differs(self) -> "RedisSettings":
        """测试用 DB 编号不得与业务 DB 相同。"""
        if self.test_db == self.db:
            raise ValueError("REDIS_TEST_DB 不能与 REDIS_DB 相同")
        return self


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


class Settings(BaseModel):
    """全部配置的聚合。"""

    app: AppSettings = Field(default_factory=AppSettings)
    log: LogSettings = Field(default_factory=LogSettings)
    db: DatabaseSettings = Field(default_factory=DatabaseSettings)
    redis: RedisSettings = Field(default_factory=RedisSettings)
    auth: AuthSettings = Field(default_factory=AuthSettings)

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
