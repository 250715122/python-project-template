"""只读查询仓储：只提供查询，带超时、行数上限和慢查询日志。"""

import asyncio
from collections.abc import Mapping
import time
from typing import Any

from loguru import logger
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.analytics.sql import ensure_readonly
from app.core import cache as cache_module
from app.core import config as config_module
from app.core import exceptions


class AnalyticsRepository:
    """外部只读数据源的查询入口。

    不提供任何写入方法。SQL 必须是参数化的 SELECT / WITH。
    """

    def __init__(
        self,
        engine: Any,
        settings: config_module.AnalyticsSettings,
        cache: cache_module.CacheStore | None = None,
        cache_ttl: int = 0,
    ) -> None:
        """绑定引擎与查询保护参数。

        Args:
            engine: 提供 ``connect()`` 的异步引擎；测试可传入替身。
            settings: 超时、行数上限与慢查询阈值。
            cache: 可选的页面数据热缓存；为空则每次回源。
            cache_ttl: 结果缓存秒数；``0`` 表示不缓存。
        """
        self._engine = engine
        self._timeout = settings.query_timeout
        self._max_rows = settings.max_rows
        self._slow_query_ms = settings.slow_query_ms
        self._cache = cache
        self._cache_ttl = cache_ttl

    async def query(
        self,
        sql: str,
        params: Mapping[str, Any] | None = None,
        *,
        use_cache: bool = True,
    ) -> list[dict[str, Any]]:
        """执行参数化只读查询。

        Args:
            sql: SELECT / WITH 语句，占位符使用 ``:name``。
            params: 绑定参数；为空表示语句不含占位符。
            use_cache: 为假时跳过热缓存，探测连通性时使用。

        Returns:
            行字典列表，列名来自结果集。

        Raises:
            exceptions.BizException: SQL 非只读、超时、超行数或数据源不可用。
        """
        safe_sql = ensure_readonly(sql)
        bound = dict(params or {})
        cache_key = self._cache_key(safe_sql, bound, use_cache)
        cached = await self._read_cache(cache_key)
        if cached is not None:
            return cached
        rows = await self._load(safe_sql, bound)
        await self._write_cache(cache_key, rows)
        return rows

    async def query_one(
        self,
        sql: str,
        params: Mapping[str, Any] | None = None,
        *,
        use_cache: bool = True,
    ) -> dict[str, Any] | None:
        """执行查询并返回第一行；没有结果时返回 ``None``。

        Args:
            sql: SELECT / WITH 语句。
            params: 绑定参数。
            use_cache: 为假时跳过热缓存。

        Returns:
            第一行，或 ``None``。
        """
        rows = await self.query(sql, params, use_cache=use_cache)
        if not rows:
            return None
        return rows[0]

    def _cache_key(
        self, sql: str, params: dict[str, Any], use_cache: bool
    ) -> str | None:
        if not use_cache or self._cache is None or self._cache_ttl <= 0:
            return None
        return cache_module.make_key("analytics", sql, params)

    async def _read_cache(
        self, cache_key: str | None
    ) -> list[dict[str, Any]] | None:
        if cache_key is None or self._cache is None:
            return None
        cached = await self._cache.get_json(cache_key)
        if not isinstance(cached, list):
            return None
        rows: list[dict[str, Any]] = []
        for item in cached:
            if not isinstance(item, dict):
                return None
            rows.append(item)
        return rows

    async def _write_cache(
        self, cache_key: str | None, rows: list[dict[str, Any]]
    ) -> None:
        if cache_key is None or self._cache is None:
            return
        await self._cache.set_json(cache_key, rows, self._cache_ttl)

    async def _load(
        self, sql: str, params: dict[str, Any]
    ) -> list[dict[str, Any]]:
        started = time.perf_counter()
        try:
            rows = await asyncio.wait_for(
                self._fetch(sql, params),
                timeout=self._timeout,
            )
        except TimeoutError as exc:
            logger.warning("只读查询超时: timeout={}", self._timeout)
            raise exceptions.BizException(
                exceptions.ErrorCode.ANALYTICS_TIMEOUT,
                "只读查询超时",
                http_status=504,
            ) from exc
        except SQLAlchemyError as exc:
            logger.warning("只读查询失败: error={}", type(exc).__name__)
            raise exceptions.BizException(
                exceptions.ErrorCode.SERVICE_UNAVAILABLE,
                "只读数据源不可用",
                http_status=503,
            ) from exc
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        if elapsed_ms >= self._slow_query_ms:
            logger.warning(
                "只读慢查询: elapsed_ms={} sql={}",
                elapsed_ms,
                sql,
            )
        if len(rows) > self._max_rows:
            raise exceptions.BizException(
                exceptions.ErrorCode.ANALYTICS_ROW_LIMIT,
                "只读查询结果超过行数上限",
            )
        return rows

    async def _fetch(
        self, sql: str, params: dict[str, Any]
    ) -> list[dict[str, Any]]:
        async with self._engine.connect() as conn:
            result = await conn.execute(text(sql), params)
            fetched = result.mappings().fetchmany(self._max_rows + 1)
        return [dict(row) for row in fetched]
