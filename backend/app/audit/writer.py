"""审计异步写入：队列 + 后台任务，失败不影响主请求。"""

import asyncio
from dataclasses import dataclass
from typing import Any

from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.audit.models import AuditDataChangeLog
from app.audit.models import AuditLoginLog
from app.audit.models import AuditOperationLog

_QUEUE_SIZE = 1000


@dataclass(frozen=True)
class LoginEvent:
    """待写入的登录日志。"""

    username: str
    user_id: int | None
    method: str
    ip: str
    user_agent: str
    success: bool
    fail_reason: str
    request_id: str


@dataclass(frozen=True)
class OperationEvent:
    """待写入的操作日志。"""

    actor_id: int | None
    actor_name: str
    module: str
    action: str
    method: str
    path: str
    params: dict[str, Any]
    success: bool
    error_msg: str
    duration_ms: int
    request_id: str
    ip: str


@dataclass(frozen=True)
class DataChangeEvent:
    """待写入的数据变更日志。"""

    table_name: str
    row_id: str
    action: str
    actor_id: int | None
    actor_name: str
    before_data: dict[str, Any] | None
    after_data: dict[str, Any] | None
    request_id: str
    summary: str


type AuditEvent = LoginEvent | OperationEvent | DataChangeEvent


class AuditWriter:
    """把审计事件放入队列，由后台任务落库。"""

    def __init__(self, factory: async_sessionmaker[AsyncSession]) -> None:
        """绑定会话工厂。"""
        self._factory = factory
        self._queue: asyncio.Queue[AuditEvent | None] = asyncio.Queue(
            maxsize=_QUEUE_SIZE
        )
        self._task: asyncio.Task[None] | None = None
        self._pending = 0
        self._idle = asyncio.Event()
        self._idle.set()

    def start(self) -> None:
        """启动后台写入任务。"""
        if self._task is None:
            self._task = asyncio.create_task(self._run(), name="audit-writer")

    async def stop(self) -> None:
        """排空队列并停止后台任务。"""
        if self._task is None:
            return
        await self.drain()
        await self._queue.put(None)
        await self._task
        self._task = None

    def enqueue(self, event: AuditEvent) -> None:
        """非阻塞入队。队列满时丢弃并记警告，不影响主请求。"""
        try:
            self._queue.put_nowait(event)
        except asyncio.QueueFull:
            logger.warning("审计队列已满，丢弃一条日志")
            return
        self._pending += 1
        self._idle.clear()

    async def drain(self, wait_seconds: float = 5.0) -> None:
        """等待已入队事件写完。测试用来断言日志已落库。

        Args:
            wait_seconds: 最长等待秒数。
        """
        try:
            async with asyncio.timeout(wait_seconds):
                await self._idle.wait()
        except TimeoutError:
            logger.warning("等待审计写入超时: pending={}", self._pending)

    async def _run(self) -> None:
        while True:
            event = await self._queue.get()
            if event is None:
                self._queue.task_done()
                break
            try:
                await self._write(event)
            except Exception as exc:  # noqa: BLE001
                logger.warning("审计写入失败: error={}", type(exc).__name__)
                logger.opt(exception=exc).debug("审计写入失败详情")
            finally:
                self._pending -= 1
                if self._pending <= 0:
                    self._pending = 0
                    self._idle.set()
                self._queue.task_done()

    async def _write(self, event: AuditEvent) -> None:
        async with self._factory() as session:
            session.add(_to_row(event))
            await session.commit()


def _to_row(
    event: AuditEvent,
) -> AuditLoginLog | AuditOperationLog | AuditDataChangeLog:
    if isinstance(event, LoginEvent):
        return AuditLoginLog(
            username=event.username[:64],
            user_id=event.user_id,
            method=event.method[:16],
            ip=event.ip[:64],
            user_agent=event.user_agent[:300],
            success=event.success,
            fail_reason=event.fail_reason[:100],
            request_id=event.request_id[:64],
        )
    if isinstance(event, OperationEvent):
        return AuditOperationLog(
            actor_id=event.actor_id,
            actor_name=event.actor_name[:64],
            module=event.module[:50],
            action=event.action[:50],
            method=event.method[:16],
            path=event.path[:200],
            params=event.params,
            success=event.success,
            error_msg=event.error_msg[:200],
            duration_ms=event.duration_ms,
            request_id=event.request_id[:64],
            ip=event.ip[:64],
        )
    return AuditDataChangeLog(
        table_name=event.table_name[:64],
        row_id=event.row_id[:64],
        action=event.action[:16],
        actor_id=event.actor_id,
        actor_name=event.actor_name[:64],
        before_data=event.before_data,
        after_data=event.after_data,
        request_id=event.request_id[:64],
        summary=event.summary[:500],
    )
