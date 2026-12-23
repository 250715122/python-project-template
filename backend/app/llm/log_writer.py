"""大模型调用日志异步落库。"""

import asyncio
from dataclasses import dataclass

from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.llm.models import LlmCallLog

_QUEUE_SIZE = 1000


@dataclass(frozen=True)
class CallLogEvent:
    """待写入的调用日志。"""

    user_id: int | None
    purpose: str
    alias: str
    role: str
    model: str
    attempts: int
    success: bool
    error_kind: str
    http_status: int | None
    first_token_ms: int | None
    duration_ms: int
    prompt_tokens: int
    completion_tokens: int
    cached_tokens: int
    cost: float | None
    prompt_text: str
    response_text: str
    request_id: str


class LlmLogWriter:
    """队列写入调用日志，满了就丢弃。"""

    def __init__(self, factory: async_sessionmaker[AsyncSession]) -> None:
        """绑定会话工厂。"""
        self._factory = factory
        self._queue: asyncio.Queue[CallLogEvent | None] = asyncio.Queue(
            maxsize=_QUEUE_SIZE
        )
        self._task: asyncio.Task[None] | None = None
        self._pending = 0
        self._idle = asyncio.Event()
        self._idle.set()

    def start(self) -> None:
        """启动后台任务。"""
        if self._task is None:
            self._task = asyncio.create_task(self._run(), name="llm-log-writer")

    async def stop(self) -> None:
        """排空并停止。"""
        if self._task is None:
            return
        await self.drain()
        await self._queue.put(None)
        await self._task
        self._task = None

    def enqueue(self, event: CallLogEvent) -> None:
        """非阻塞入队。"""
        try:
            self._queue.put_nowait(event)
        except asyncio.QueueFull:
            logger.warning("大模型调用日志队列已满，丢弃一条")
            return
        self._pending += 1
        self._idle.clear()

    async def drain(self, wait_seconds: float = 5.0) -> None:
        """等待已入队日志写完。"""
        try:
            async with asyncio.timeout(wait_seconds):
                await self._idle.wait()
        except TimeoutError:
            logger.warning("等待调用日志写入超时: pending={}", self._pending)

    async def _run(self) -> None:
        while True:
            event = await self._queue.get()
            if event is None:
                self._queue.task_done()
                break
            try:
                await self._write(event)
            except Exception as exc:  # noqa: BLE001
                logger.warning("调用日志写入失败: error={}", type(exc).__name__)
            finally:
                self._pending -= 1
                if self._pending <= 0:
                    self._pending = 0
                    self._idle.set()
                self._queue.task_done()

    async def _write(self, event: CallLogEvent) -> None:
        async with self._factory() as session:
            session.add(
                LlmCallLog(
                    user_id=event.user_id,
                    purpose=event.purpose[:50],
                    alias=event.alias[:50],
                    role=event.role[:16],
                    model=event.model[:100],
                    attempts=event.attempts,
                    success=event.success,
                    error_kind=event.error_kind[:32],
                    http_status=event.http_status,
                    first_token_ms=event.first_token_ms,
                    duration_ms=event.duration_ms,
                    prompt_tokens=event.prompt_tokens,
                    completion_tokens=event.completion_tokens,
                    cached_tokens=event.cached_tokens,
                    cost=event.cost,
                    prompt_text=event.prompt_text[:4000],
                    response_text=event.response_text[:4000],
                    request_id=event.request_id[:64],
                )
            )
            await session.commit()
