"""认证能力启动：会话存储、锁定、首个管理员。"""

from datetime import UTC
from datetime import datetime

from loguru import logger
from redis.asyncio import Redis
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core import config as config_module
from app.modules.auth import password as password_module
from app.modules.auth.lockout import MemoryLoginLockout
from app.modules.auth.lockout import RedisLoginLockout
from app.modules.auth.models import Role
from app.modules.auth.repository import UserRepository
from app.modules.auth.session import MemorySessionStore
from app.modules.auth.session import RedisSessionStore


def build_session_store(
    settings: config_module.Settings, redis_client: object | None
) -> MemorySessionStore | RedisSessionStore:
    """按配置构造会话存储。"""
    if settings.auth.session_backend == "redis":
        assert isinstance(redis_client, Redis)  # noqa: S101
        return RedisSessionStore(redis_client)
    return MemorySessionStore()


def build_lockout(
    settings: config_module.Settings, redis_client: object | None
) -> MemoryLoginLockout | RedisLoginLockout:
    """按会话后端选择锁定实现。"""
    auth = settings.auth
    if auth.session_backend == "redis":
        assert isinstance(redis_client, Redis)  # noqa: S101
        return RedisLoginLockout(
            redis_client, auth.max_login_failures, auth.lock_seconds
        )
    return MemoryLoginLockout(auth.max_login_failures, auth.lock_seconds)


async def ensure_init_admin(
    factory: async_sessionmaker[AsyncSession],
    settings: config_module.Settings,
) -> None:
    """若配置了初始管理员且库中不存在，则创建。"""
    username = settings.auth.admin_init_username.strip()
    password = settings.auth.admin_init_password.get_secret_value()
    if not username or not password:
        logger.warning(
            "未配置 ADMIN_INIT_USERNAME / ADMIN_INIT_PASSWORD，"
            "不会自动创建初始管理员"
        )
        return
    password_module.validate_strength(password)
    async with factory() as session:
        repo = UserRepository(session)
        existing = await repo.get_by_username(username)
        if existing is not None:
            return
        hashed = await password_module.hash_password(password)
        try:
            await repo.add(
                {
                    "username": username,
                    "display_name": username,
                    "role": Role.ADMIN.value,
                    "password_hash": hashed,
                    "must_change_password": True,
                    "last_login_at": datetime.now(UTC),
                }
            )
            await session.commit()
        except IntegrityError:
            await session.rollback()
            logger.info("初始管理员已由其他进程创建: username={}", username)
            return
        logger.info("已创建初始管理员: username={}", username)
