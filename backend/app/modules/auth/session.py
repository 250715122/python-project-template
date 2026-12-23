"""会话存储：抽象 + 内存 / Redis 两个实现。

``MemorySessionStore`` 仅限单进程开发与测试；多进程、多实例必须用
``RedisSessionStore``。两者行为一致，由同一组测试覆盖。

会话只保存最小信息（用户 ID、创建时间、CSRF Token），用户资料每次从库里
取，这样停用用户、改角色能立刻生效。额外维护“用户 → 会话集合”的索引，
用于停用或改角色后一次性踢下线。
"""

from dataclasses import dataclass
import json
import secrets
import time
from typing import Protocol

from redis.asyncio import Redis

_SESSION_PREFIX = "auth:session:"
_USER_INDEX_PREFIX = "auth:user_sessions:"


@dataclass(frozen=True)
class SessionData:
    """会话内容。

    Attributes:
        user_id: 用户 ID。
        csrf_token: CSRF Token，登录时随机生成。
        idp_hint: Casdoor 登出用的 Token，本地登录为空；不下发给前端。
    """

    user_id: int
    csrf_token: str
    idp_hint: str = ""


def new_session_id() -> str:
    """生成不可猜的会话 ID（256 位随机）。"""
    return secrets.token_urlsafe(32)


def new_csrf_token() -> str:
    """生成 CSRF Token。"""
    return secrets.token_urlsafe(24)


class SessionStore(Protocol):
    """会话存储接口。"""

    async def create(
        self, user_id: int, ttl_seconds: int, *, idp_hint: str = ""
    ) -> tuple[str, SessionData]:
        """创建会话，返回 ``(session_id, 会话内容)``。"""
        ...

    async def get(self, session_id: str) -> SessionData | None:
        """读取会话；不存在或已过期返回 ``None``。"""
        ...

    async def delete(self, session_id: str) -> None:
        """删除单个会话。"""
        ...

    async def delete_user_sessions(self, user_id: int) -> int:
        """删除某用户的全部会话（踢下线），返回删除数量。"""
        ...


class MemorySessionStore:
    """进程内会话存储，重启即丢失，不支持多进程。"""

    def __init__(self) -> None:
        """初始化空存储。"""
        # session_id -> (过期时间戳, 会话内容)
        self._sessions: dict[str, tuple[float, SessionData]] = {}
        self._by_user: dict[int, set[str]] = {}

    def _purge_if_expired(self, session_id: str) -> None:
        item = self._sessions.get(session_id)
        if item is not None and item[0] <= time.monotonic():
            self._remove(session_id)

    def _remove(self, session_id: str) -> None:
        item = self._sessions.pop(session_id, None)
        if item is None:
            return
        ids = self._by_user.get(item[1].user_id)
        if ids is not None:
            ids.discard(session_id)
            if not ids:
                del self._by_user[item[1].user_id]

    async def create(
        self, user_id: int, ttl_seconds: int, *, idp_hint: str = ""
    ) -> tuple[str, SessionData]:
        """创建会话。"""
        session_id = new_session_id()
        data = SessionData(
            user_id=user_id, csrf_token=new_csrf_token(), idp_hint=idp_hint
        )
        self._sessions[session_id] = (time.monotonic() + ttl_seconds, data)
        self._by_user.setdefault(user_id, set()).add(session_id)
        return session_id, data

    async def get(self, session_id: str) -> SessionData | None:
        """读取会话，过期则清理并返回 ``None``。"""
        self._purge_if_expired(session_id)
        item = self._sessions.get(session_id)
        return item[1] if item else None

    async def delete(self, session_id: str) -> None:
        """删除单个会话。"""
        self._remove(session_id)

    async def delete_user_sessions(self, user_id: int) -> int:
        """删除某用户全部会话。"""
        ids = list(self._by_user.get(user_id, ()))
        for session_id in ids:
            self._remove(session_id)
        return len(ids)


class RedisSessionStore:
    """Redis 会话存储，支持多进程与多实例。"""

    def __init__(self, client: Redis) -> None:
        """绑定 Redis 客户端。"""
        self._redis = client

    @staticmethod
    def _key(session_id: str) -> str:
        return f"{_SESSION_PREFIX}{session_id}"

    @staticmethod
    def _index_key(user_id: int) -> str:
        return f"{_USER_INDEX_PREFIX}{user_id}"

    async def create(
        self, user_id: int, ttl_seconds: int, *, idp_hint: str = ""
    ) -> tuple[str, SessionData]:
        """创建会话，并加入用户索引。"""
        session_id = new_session_id()
        data = SessionData(
            user_id=user_id, csrf_token=new_csrf_token(), idp_hint=idp_hint
        )
        payload = json.dumps(
            {
                "user_id": data.user_id,
                "csrf_token": data.csrf_token,
                "idp_hint": data.idp_hint,
            }
        )
        index_key = self._index_key(user_id)
        async with self._redis.pipeline(transaction=True) as pipe:
            pipe.set(self._key(session_id), payload, ex=ttl_seconds)
            pipe.sadd(index_key, session_id)
            # 索引的寿命不短于其中任何会话，避免索引先于会话过期。
            pipe.expire(index_key, ttl_seconds)
            await pipe.execute()
        return session_id, data

    async def get(self, session_id: str) -> SessionData | None:
        """读取会话；格式损坏视为不存在。"""
        raw = await self._redis.get(self._key(session_id))
        if raw is None:
            return None
        try:
            obj = json.loads(raw)
            return SessionData(
                user_id=int(obj["user_id"]),
                csrf_token=str(obj["csrf_token"]),
                idp_hint=str(obj.get("idp_hint") or ""),
            )
        except (ValueError, KeyError, TypeError):
            return None

    async def delete(self, session_id: str) -> None:
        """删除单个会话（索引中的残留项会随 TTL 自然消失）。"""
        await self._redis.delete(self._key(session_id))

    async def delete_user_sessions(self, user_id: int) -> int:
        """删除某用户全部会话。"""
        index_key = self._index_key(user_id)
        ids = await self._redis.smembers(index_key)
        async with self._redis.pipeline(transaction=True) as pipe:
            for session_id in ids:
                pipe.delete(self._key(str(session_id)))
            pipe.delete(index_key)
            await pipe.execute()
        return len(ids)
