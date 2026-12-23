"""大模型配置存取：``system_config`` 中的 JSON，密钥加密。"""

import json
import time
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core import config as config_module
from app.core import context
from app.core import exceptions
from app.llm import crypto
from app.llm import ssrf
from app.llm.types import EndpointConfig
from app.llm.types import LlmRuntimeConfig
from app.modules.system.models import SystemConfig
from app.modules.system.models import SystemConfigHistory

_KEY = "llm.runtime"
_LAST_GOOD_KEY = "llm.last_good"
_CACHE_TTL = 15.0


class LlmConfigStore:
    """读写运行时大模型配置。"""

    def __init__(
        self,
        factory: async_sessionmaker[AsyncSession],
        settings: config_module.Settings,
    ) -> None:
        """绑定会话工厂与环境配置。"""
        self._factory = factory
        self._settings = settings
        self._cached: LlmRuntimeConfig | None = None
        self._loaded_at = 0.0

    def invalidate(self) -> None:
        """丢弃缓存。"""
        self._cached = None
        self._loaded_at = 0.0

    async def ensure_from_env(self) -> None:
        """库中没有配置时，把 ``LLM_*`` 加密迁入。"""
        async with self._factory() as session:
            payload = self._env_payload()
            stmt = (
                insert(SystemConfig)
                .values(
                    key=_KEY,
                    value=json.dumps(payload, ensure_ascii=False),
                    value_type="json",
                    group_name="大模型",
                    label="运行时配置",
                    description="主备端点、切换策略与别名",
                )
                .on_conflict_do_nothing(index_elements=["key"])
            )
            await session.execute(stmt)
            await session.commit()
        self.invalidate()

    async def load(self) -> LlmRuntimeConfig:
        """读取配置。数据库不可用时回退环境变量。"""
        now = time.monotonic()
        if self._cached is not None and now - self._loaded_at < _CACHE_TTL:
            return self._cached
        try:
            async with self._factory() as session:
                row = await self._get_row(session)
        except Exception:  # noqa: BLE001
            return self._from_payload(self._env_payload())
        if row is None:
            cfg = self._from_payload(self._env_payload())
        else:
            cfg = self._from_payload(json.loads(row.value))
        self._cached = cfg
        self._loaded_at = now
        return cfg

    async def preview(self, payload: dict[str, Any]) -> LlmRuntimeConfig:
        """合并并校验待保存配置，不写库。"""
        current = await self.load()
        merged = self._merge(current, payload)
        await self._validate(merged)
        return merged

    async def save(
        self, payload: dict[str, Any], *, actor_id: int | None
    ) -> LlmRuntimeConfig:
        """保存配置。备用启用前必须已测试通过。

        Args:
            payload: 后台提交的配置，密钥为空表示保持原值。
            actor_id: 操作人。

        Returns:
            保存后的运行时配置。
        """
        merged = await self.preview(payload)
        await self._write_runtime(merged, actor_id=actor_id, action="update")
        return await self.load()

    async def remember_last_good(self) -> None:
        """把当前运行时配置记为上次可用配置。"""
        cfg = await self.load()
        stored = self._to_payload(cfg)
        text = json.dumps(stored, ensure_ascii=False)
        async with self._factory() as session:
            row = await self._get_named_row(session, _LAST_GOOD_KEY)
            if row is None:
                session.add(
                    SystemConfig(
                        key=_LAST_GOOD_KEY,
                        value=text,
                        value_type="json",
                        group_name="大模型",
                        label="上次可用配置",
                        description="最近一次保存并探测成功的配置",
                    )
                )
            else:
                row.value = text
            await session.commit()

    async def has_last_good(self) -> bool:
        """是否存在可恢复的上次可用配置。"""
        async with self._factory() as session:
            row = await self._get_named_row(session, _LAST_GOOD_KEY)
            return row is not None and bool(row.value)

    async def restore_last_good(
        self, *, actor_id: int | None
    ) -> LlmRuntimeConfig:
        """恢复上次可用配置。

        Args:
            actor_id: 操作人。

        Returns:
            恢复后的运行时配置。

        Raises:
            BizException: 还没有可用快照。
        """
        async with self._factory() as session:
            row = await self._get_named_row(session, _LAST_GOOD_KEY)
            if row is None or not row.value:
                raise exceptions.BizException(
                    exceptions.ErrorCode.NOT_FOUND,
                    "还没有可恢复的上次可用配置",
                    http_status=404,
                )
            payload = json.loads(row.value)
        cfg = self._from_payload(payload)
        await self._validate(cfg)
        await self._write_runtime(cfg, actor_id=actor_id, action="rollback")
        return await self.load()

    async def reveal_secret(self, role: str) -> str:
        """返回指定端点的明文密钥，调用方必须记读取审计。"""
        cfg = await self.load()
        endpoint = cfg.fallback if role == "fallback" else cfg.primary
        return endpoint.api_key

    async def preview_endpoint(
        self, role: str, draft: dict[str, Any] | None
    ) -> tuple[EndpointConfig, bool]:
        """合并草稿与已保存端点，不写库。

        Args:
            role: ``primary`` 或 ``fallback``。
            draft: 待测试字段；密钥留空表示沿用已保存值。

        Returns:
            ``(待探测端点, 是否允许不安全地址)``。
        """
        cfg = await self.load()
        current = cfg.fallback if role == "fallback" else cfg.primary
        raw = dict(draft or {})
        allow = bool(raw.pop("allow_insecure_url", cfg.allow_insecure_url))
        endpoint = self._merge_endpoint(current, raw)
        return endpoint, allow

    async def mark_tested(self, role: str) -> None:
        """标记某个端点已通过测试连接。"""
        cfg = await self.load()
        endpoint = cfg.fallback if role == "fallback" else cfg.primary
        await self.persist_tested(role, endpoint)

    async def persist_tested(self, role: str, endpoint: EndpointConfig) -> None:
        """把已探测通过的端点写回，并标记 tested。

        Args:
            role: ``primary`` 或 ``fallback``。
            endpoint: 探测时使用的端点（含明文密钥）。
        """
        cfg = await self.load()
        tested = EndpointConfig(
            base_url=endpoint.base_url,
            api_key=endpoint.api_key,
            model=endpoint.model,
            enabled=(
                cfg.fallback.enabled
                if role == "fallback"
                else cfg.primary.enabled
            ),
            tested=True,
            extra_body=endpoint.extra_body,
            connect_timeout=endpoint.connect_timeout,
            first_token_timeout=endpoint.first_token_timeout,
            read_timeout=endpoint.read_timeout,
            input_price=endpoint.input_price,
            output_price=endpoint.output_price,
            cache_price=endpoint.cache_price,
        )
        if role == "fallback":
            cfg.fallback = tested
        else:
            cfg.primary = tested
        await self._write_runtime(cfg, actor_id=None, action="update")

    def public_view(
        self, cfg: LlmRuntimeConfig, *, last_good: bool = False
    ) -> dict[str, Any]:
        """后台展示，密钥只给掩码。"""
        return {
            "mode": cfg.mode,
            "fail_threshold": cfg.fail_threshold,
            "open_seconds": cfg.open_seconds,
            "allow_insecure_url": cfg.allow_insecure_url,
            "aliases": cfg.aliases,
            "last_good_available": last_good,
            "primary": self._public_endpoint(cfg.primary),
            "fallback": self._public_endpoint(cfg.fallback),
        }

    def _public_endpoint(self, endpoint: EndpointConfig) -> dict[str, Any]:
        return {
            "base_url": endpoint.base_url,
            "api_key_mask": crypto.mask_secret(endpoint.api_key),
            "model": endpoint.model,
            "enabled": endpoint.enabled,
            "tested": endpoint.tested,
            "extra_body": endpoint.extra_body,
            "connect_timeout": endpoint.connect_timeout,
            "first_token_timeout": endpoint.first_token_timeout,
            "read_timeout": endpoint.read_timeout,
            "input_price": endpoint.input_price,
            "output_price": endpoint.output_price,
            "cache_price": endpoint.cache_price,
        }

    def _secret(self) -> str:
        secret = self._settings.app.secret_key.get_secret_value()
        if not secret:
            raise exceptions.BizException(
                exceptions.ErrorCode.INTERNAL_ERROR,
                "启用大模型前必须配置 APP_SECRET_KEY",
                http_status=500,
            )
        return secret

    def _env_payload(self) -> dict[str, Any]:
        llm = self._settings.llm
        key = llm.api_key.get_secret_value()
        encrypted = crypto.encrypt_secret(self._secret(), key) if key else ""
        endpoint = {
            "base_url": llm.base_url,
            "api_key": encrypted,
            "model": llm.primary_model,
            "enabled": True,
            "tested": False,
            "extra_body": {},
            "connect_timeout": 10,
            "first_token_timeout": 30,
            "read_timeout": 60,
            "input_price": 0,
            "output_price": 0,
            "cache_price": 0,
        }
        fallback = dict(endpoint)
        fallback["model"] = llm.fallback_model
        fallback["enabled"] = False
        return {
            "mode": "auto",
            "fail_threshold": 3,
            "open_seconds": 300,
            "allow_insecure_url": llm.allow_insecure_url,
            "aliases": {"chat-default": "chain"},
            "primary": endpoint,
            "fallback": fallback,
        }

    def _from_payload(self, payload: dict[str, Any]) -> LlmRuntimeConfig:
        secret = self._secret()
        return LlmRuntimeConfig(
            primary=self._endpoint_from(payload.get("primary") or {}, secret),
            fallback=self._endpoint_from(payload.get("fallback") or {}, secret),
            mode=payload.get("mode") or "auto",
            fail_threshold=int(payload.get("fail_threshold") or 3),
            open_seconds=int(payload.get("open_seconds") or 300),
            allow_insecure_url=bool(payload.get("allow_insecure_url")),
            aliases=dict(payload.get("aliases") or {"chat-default": "chain"}),
        )

    def _endpoint_from(
        self, raw: dict[str, Any], secret: str
    ) -> EndpointConfig:
        token = str(raw.get("api_key") or "")
        plain = crypto.decrypt_secret(secret, token) if token else ""
        extra = raw.get("extra_body") or {}
        if not isinstance(extra, dict):
            extra = {}
        return EndpointConfig(
            base_url=str(raw.get("base_url") or ""),
            api_key=plain,
            model=str(raw.get("model") or ""),
            enabled=bool(raw.get("enabled", True)),
            tested=bool(raw.get("tested")),
            extra_body=extra,
            connect_timeout=float(raw.get("connect_timeout") or 10),
            first_token_timeout=float(raw.get("first_token_timeout") or 30),
            read_timeout=float(raw.get("read_timeout") or 60),
            input_price=float(raw.get("input_price") or 0),
            output_price=float(raw.get("output_price") or 0),
            cache_price=float(raw.get("cache_price") or 0),
        )

    def _to_payload(self, cfg: LlmRuntimeConfig) -> dict[str, Any]:
        secret = self._secret()
        return {
            "mode": cfg.mode,
            "fail_threshold": cfg.fail_threshold,
            "open_seconds": cfg.open_seconds,
            "allow_insecure_url": cfg.allow_insecure_url,
            "aliases": cfg.aliases,
            "primary": self._store_endpoint(cfg.primary, secret),
            "fallback": self._store_endpoint(cfg.fallback, secret),
        }

    def _store_endpoint(
        self, endpoint: EndpointConfig, secret: str
    ) -> dict[str, Any]:
        encrypted = (
            crypto.encrypt_secret(secret, endpoint.api_key)
            if endpoint.api_key
            else ""
        )
        data = self._public_endpoint(endpoint)
        data.pop("api_key_mask", None)
        data["api_key"] = encrypted
        return data

    def _merge(
        self, current: LlmRuntimeConfig, payload: dict[str, Any]
    ) -> LlmRuntimeConfig:
        primary = self._merge_endpoint(
            current.primary, payload.get("primary") or {}
        )
        fallback = self._merge_endpoint(
            current.fallback, payload.get("fallback") or {}
        )
        mode = str(payload.get("mode") or current.mode)
        if mode not in {"auto", "primary", "fallback"}:
            raise exceptions.BizException(
                exceptions.ErrorCode.VALIDATION_ERROR, "切换模式不合法"
            )
        aliases = payload.get("aliases")
        if aliases is None:
            aliases = current.aliases
        if not isinstance(aliases, dict):
            raise exceptions.BizException(
                exceptions.ErrorCode.VALIDATION_ERROR, "别名必须是对象"
            )
        return LlmRuntimeConfig(
            primary=primary,
            fallback=fallback,
            mode=mode,  # type: ignore[arg-type]
            fail_threshold=int(
                payload.get("fail_threshold") or current.fail_threshold
            ),
            open_seconds=int(
                payload.get("open_seconds") or current.open_seconds
            ),
            allow_insecure_url=bool(
                payload.get("allow_insecure_url", current.allow_insecure_url)
            ),
            aliases={str(key): str(value) for key, value in aliases.items()},
        )

    def _merge_endpoint(
        self, current: EndpointConfig, raw: dict[str, Any]
    ) -> EndpointConfig:
        api_key = str(raw.get("api_key") or "").strip()
        if not api_key or api_key.startswith("****"):
            api_key = current.api_key
        extra = raw.get("extra_body", current.extra_body)
        if extra is None:
            extra = {}
        if not isinstance(extra, dict):
            raise exceptions.BizException(
                exceptions.ErrorCode.VALIDATION_ERROR,
                "extra_body 必须是对象",
            )
        enabled = bool(raw.get("enabled", current.enabled))
        tested = current.tested
        if (
            str(raw.get("base_url") or current.base_url) != current.base_url
            or str(raw.get("model") or current.model) != current.model
            or api_key != current.api_key
        ):
            tested = False
        return EndpointConfig(
            base_url=str(raw.get("base_url") or current.base_url),
            api_key=api_key,
            model=str(raw.get("model") or current.model),
            enabled=enabled,
            tested=tested,
            extra_body=extra,
            connect_timeout=float(
                raw.get("connect_timeout") or current.connect_timeout
            ),
            first_token_timeout=float(
                raw.get("first_token_timeout") or current.first_token_timeout
            ),
            read_timeout=float(raw.get("read_timeout") or current.read_timeout),
            input_price=float(raw.get("input_price") or current.input_price),
            output_price=float(raw.get("output_price") or current.output_price),
            cache_price=float(raw.get("cache_price") or current.cache_price),
        )

    async def _validate(self, cfg: LlmRuntimeConfig) -> None:
        if cfg.fail_threshold < 1 or cfg.open_seconds < 1:
            raise exceptions.BizException(
                exceptions.ErrorCode.VALIDATION_ERROR,
                "熔断阈值与打开时长必须大于 0",
            )
        if cfg.primary.base_url:
            await ssrf.validate_base_url(
                cfg.primary.base_url, allow_insecure=cfg.allow_insecure_url
            )
        if cfg.fallback.base_url:
            await ssrf.validate_base_url(
                cfg.fallback.base_url, allow_insecure=cfg.allow_insecure_url
            )
        if cfg.fallback.enabled and not cfg.fallback.tested:
            raise exceptions.BizException(
                exceptions.ErrorCode.VALIDATION_ERROR,
                "备用模型需先测试连接通过才能启用",
            )
        same = (
            cfg.primary.base_url == cfg.fallback.base_url
            and cfg.primary.model == cfg.fallback.model
            and cfg.primary.api_key == cfg.fallback.api_key
        )
        if cfg.fallback.enabled and same:
            raise exceptions.BizException(
                exceptions.ErrorCode.VALIDATION_ERROR,
                "主用与备用不能完全相同",
            )

    async def _write_runtime(
        self,
        cfg: LlmRuntimeConfig,
        *,
        actor_id: int | None,
        action: str,
    ) -> None:
        stored = self._to_payload(cfg)
        text = json.dumps(stored, ensure_ascii=False)
        async with self._factory() as session:
            row = await self._get_row(session)
            old = "" if row is None else row.value
            if row is None:
                session.add(
                    SystemConfig(
                        key=_KEY,
                        value=text,
                        value_type="json",
                        group_name="大模型",
                        label="运行时配置",
                        description="主备端点、切换策略与别名",
                        created_by=actor_id,
                        updated_by=actor_id,
                    )
                )
            else:
                row.value = text
                row.updated_by = actor_id
            if old != text:
                session.add(
                    SystemConfigHistory(
                        key=_KEY,
                        old_value=old,
                        new_value=text,
                        action=action,
                        actor_id=actor_id,
                        actor_name=context.get_actor_name(),
                    )
                )
            await session.commit()
        self.invalidate()

    async def _get_row(self, session: AsyncSession) -> SystemConfig | None:
        return await self._get_named_row(session, _KEY)

    async def _get_named_row(
        self, session: AsyncSession, key: str
    ) -> SystemConfig | None:
        stmt = select(SystemConfig).where(
            SystemConfig.key == key,
            SystemConfig.is_deleted.is_(False),
        )
        return (await session.execute(stmt)).scalar_one_or_none()
