"""定时任务运行时：校验配置、分布式锁、APScheduler 独立进程。"""

import asyncio
from dataclasses import dataclass
from datetime import UTC
from datetime import datetime
import signal
from types import FrameType

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from loguru import logger
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core import capability
from app.core import config as config_module
from app.core import redis as redis_module
from app.db import session as db_session
from app.modules.system.config_service import ConfigService
from app.tasks.maintenance import DailyMaintenanceService
from app.tasks.maintenance import MaintenanceResult

_LOCK_NAME = "scheduler:daily-maintenance"
_JOB_ID = "daily-maintenance"


@dataclass
class SchedulerRuntime:
    """定时任务进程持有的资源。"""

    engine: AsyncEngine
    factory: async_sessionmaker[AsyncSession]
    redis_client: Redis | None
    config: ConfigService
    service: DailyMaintenanceService
    lock_ttl_seconds: int

    async def close(self) -> None:
        """释放数据库与 Redis 连接。"""
        if self.redis_client is not None:
            await self.redis_client.aclose()
        await self.engine.dispose()


def validate_scheduler_settings(settings: config_module.Settings) -> None:
    """校验调度进程的启动配置。

    Raises:
        CapabilityConfigError: 启用但数据库配置不全，或启用了 Redis
            却没有地址。
    """
    scheduler = settings.scheduler
    if not scheduler.enabled:
        return
    if not settings.db.enabled:
        raise capability.CapabilityConfigError(
            "定时任务已启用但 PostgreSQL 未启用"
            "（请设置 DB_ENABLED=true，或设置 SCHEDULER_ENABLED=false）"
        )
    db = settings.db
    missing = [
        name
        for name, value in (
            ("DB_HOST", db.host),
            ("DB_USER", db.user),
            ("DB_NAME", db.name),
        )
        if not value.strip()
    ]
    if missing:
        raise capability.CapabilityConfigError(
            "定时任务已启用但缺少数据库配置: "
            + ", ".join(missing)
            + "（不需要定时任务时请设置 SCHEDULER_ENABLED=false）"
        )
    if settings.redis.enabled and not settings.redis.host.strip():
        raise capability.CapabilityConfigError(
            "定时任务已启用 Redis 分布式锁但缺少配置: REDIS_HOST"
            "（不需要 Redis 时请设置 REDIS_ENABLED=false）"
        )


async def build_runtime(
    settings: config_module.Settings,
) -> SchedulerRuntime:
    """创建调度进程所需的引擎、Redis、配置服务与任务服务。"""
    validate_scheduler_settings(settings)
    engine = db_session.create_engine(settings.db)
    factory = db_session.create_session_factory(engine)
    redis_client: Redis | None = None
    try:
        if settings.redis.enabled:
            redis_client = redis_module.create_redis(settings.redis)
            try:
                await redis_module.check_redis(redis_client)
            except Exception as exc:  # noqa: BLE001
                raise capability.CapabilityConfigError(
                    "定时任务已启用 Redis 分布式锁，但 Redis 不可用"
                    "（请检查 REDIS_HOST，或设置 REDIS_ENABLED=false）"
                ) from exc
        else:
            logger.warning(
                "定时任务未启用 Redis 分布式锁，只允许单实例运行；"
                "多实例部署请设置 REDIS_ENABLED=true"
            )

        config_service = ConfigService(factory, settings)
        await config_service.seed_missing()
        service = DailyMaintenanceService(
            factory,
            config_service,
            batch_size=settings.scheduler.batch_size,
        )
        return SchedulerRuntime(
            engine=engine,
            factory=factory,
            redis_client=redis_client,
            config=config_service,
            service=service,
            lock_ttl_seconds=settings.scheduler.lock_ttl_seconds,
        )
    except BaseException:
        if redis_client is not None:
            await redis_client.aclose()
        await engine.dispose()
        raise


async def run_maintenance_once(
    runtime: SchedulerRuntime, *, now: datetime | None = None
) -> MaintenanceResult:
    """执行一次清理；有 Redis 时用分布式锁保证多实例只跑一次。"""
    if runtime.redis_client is None:
        return await runtime.service.run(now=now)
    try:
        async with redis_module.distributed_lock(
            runtime.redis_client,
            _LOCK_NAME,
            runtime.lock_ttl_seconds,
        ):
            return await runtime.service.run(now=now)
    except redis_module.LockNotAcquiredError:
        logger.info("定时清理未执行: 另一个实例持有锁")
        return MaintenanceResult(retention_days=0, skipped=True)


async def run_forever(
    settings: config_module.Settings, runtime: SchedulerRuntime
) -> None:
    """按配置的 UTC 时间每天执行一次，直到收到停止信号。"""
    scheduler = AsyncIOScheduler(timezone=UTC)
    scheduler.add_job(
        run_maintenance_once,
        trigger=CronTrigger(
            hour=settings.scheduler.hour,
            minute=settings.scheduler.minute,
            timezone=UTC,
        ),
        kwargs={"runtime": runtime},
        id=_JOB_ID,
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=3600,
    )
    scheduler.start()
    logger.info(
        "定时任务已启动: hour={} minute={} timezone=UTC lock={}",
        settings.scheduler.hour,
        settings.scheduler.minute,
        "redis" if runtime.redis_client is not None else "single-instance",
    )
    stop = asyncio.Event()
    _install_stop_handlers(stop)
    try:
        await stop.wait()
    finally:
        scheduler.shutdown(wait=True)
        logger.info("定时任务已停止")


def _install_stop_handlers(stop: asyncio.Event) -> None:
    """注册 SIGINT / SIGTERM；Windows 事件循环不支持时退回 signal。"""
    loop = asyncio.get_running_loop()

    def _stop(_signum: int, _frame: FrameType | None) -> None:
        loop.call_soon_threadsafe(stop.set)

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop.set)
        except (NotImplementedError, RuntimeError):
            signal.signal(sig, _stop)
