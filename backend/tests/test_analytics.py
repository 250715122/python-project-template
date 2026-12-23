"""只读数据源单元测试：不连接 StarRocks。"""

import asyncio
from collections.abc import Mapping
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from pydantic import SecretStr
import pytest

from app.analytics.repository import AnalyticsRepository
from app.analytics.sql import ensure_readonly
from app.core import config as config_module
from app.core import exceptions
from app.db import registry
from app.db.base import Base
from app.main import create_app
from tests.conftest import make_settings


class _FakeResult:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self._rows = rows

    def mappings(self) -> "_FakeResult":
        return self

    def fetchmany(self, size: int) -> Sequence[Mapping[str, Any]]:
        return self._rows[:size]


class _FakeConn:
    def __init__(self, owner: "_FakeEngine") -> None:
        self._owner = owner

    async def execute(
        self,
        statement: Any,
        parameters: Mapping[str, Any] | None = None,
    ) -> _FakeResult:
        self._owner.calls.append((str(statement), dict(parameters or {})))
        if self._owner.delay:
            await asyncio.sleep(self._owner.delay)
        return _FakeResult(self._owner.rows)

    async def __aenter__(self) -> "_FakeConn":
        return self

    async def __aexit__(self, *args: object) -> None:
        return None


class _FakeEngine:
    def __init__(
        self,
        rows: list[dict[str, Any]] | None = None,
        delay: float = 0,
    ) -> None:
        self.rows = rows or [{"n": 1}]
        self.delay = delay
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def connect(self) -> _FakeConn:
        return _FakeConn(self)


class _MemoryCache:
    def __init__(self) -> None:
        self.data: dict[str, Any] = {}
        self.writes = 0

    async def get_json(self, key: str) -> Any | None:
        value = self.data.get(key)
        if value is None:
            return None
        return value

    async def set_json(self, key: str, value: Any, ttl_seconds: int) -> None:
        _ = ttl_seconds
        self.writes += 1
        self.data[key] = value


def _repo(
    engine: _FakeEngine,
    cache: _MemoryCache | None = None,
    cache_ttl: int = 0,
    **overrides: Any,
) -> AnalyticsRepository:
    settings = config_module.AnalyticsSettings(
        _env_file=None, enabled=True, **overrides
    )
    return AnalyticsRepository(
        engine, settings, cache=cache, cache_ttl=cache_ttl
    )


def test_select_and_with_are_allowed() -> None:
    assert ensure_readonly("SELECT :n AS n") == "SELECT :n AS n"
    sql = "WITH t AS (SELECT 1 AS n) SELECT n FROM t"
    assert ensure_readonly(sql + ";") == sql


@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO t VALUES (1)",
        "UPDATE t SET a = 1",
        "DELETE FROM t",
        "DROP TABLE t",
        "CREATE TABLE t (id INT)",
        "SELECT 1; DROP TABLE t",
        "SELECT * FROM t FOR UPDATE",
        "TRUNCATE TABLE t",
    ],
)
def test_write_sql_rejected(sql: str) -> None:
    with pytest.raises(exceptions.BizException) as exc:
        ensure_readonly(sql)
    assert exc.value.code == exceptions.ErrorCode.ANALYTICS_READONLY


def test_comment_cannot_hide_write() -> None:
    with pytest.raises(exceptions.BizException):
        ensure_readonly("SELECT 1 -- x\n; DELETE FROM t")


async def test_parameterized_query_binds_params() -> None:
    engine = _FakeEngine(rows=[{"n": 7}])
    rows = await _repo(engine).query("SELECT :n AS n", {"n": 7})
    assert rows == [{"n": 7}]
    assert engine.calls[0][1] == {"n": 7}


async def test_repository_rejects_write_without_executing() -> None:
    engine = _FakeEngine()
    with pytest.raises(exceptions.BizException) as exc:
        await _repo(engine).query("DELETE FROM t")
    assert exc.value.code == exceptions.ErrorCode.ANALYTICS_READONLY
    assert engine.calls == []


async def test_row_limit_enforced() -> None:
    engine = _FakeEngine(rows=[{"n": 1}, {"n": 2}, {"n": 3}])
    with pytest.raises(exceptions.BizException) as exc:
        await _repo(engine, max_rows=2).query("SELECT n FROM t")
    assert exc.value.code == exceptions.ErrorCode.ANALYTICS_ROW_LIMIT


async def test_query_timeout() -> None:
    engine = _FakeEngine(delay=0.2)
    with pytest.raises(exceptions.BizException) as exc:
        await _repo(engine, query_timeout=0.05).query("SELECT 1 AS n")
    assert exc.value.code == exceptions.ErrorCode.ANALYTICS_TIMEOUT


def test_analytics_url_hides_password() -> None:
    db = config_module.AnalyticsDbSettings(
        _env_file=None,
        host="sr.example",
        user="reader",
        password=SecretStr("s3cret"),
        name="ads",
    )
    rendered = db.url().render_as_string(hide_password=True)
    assert "s3cret" not in rendered
    assert "s3cret" not in repr(db.url())


def test_analytics_not_in_orm_metadata() -> None:
    registry.import_all_models()
    names = set(Base.metadata.tables)
    assert not any("analytic" in name for name in names)
    assert "app.analytics.models" not in registry._MODEL_MODULES


def test_analytics_not_in_alembic_revisions() -> None:
    versions = Path("migrations/versions")
    for path in versions.glob("*.py"):
        text = path.read_text(encoding="utf-8").lower()
        assert "starrocks" not in text
        assert "analytics_db" not in text


async def test_query_result_is_cached() -> None:
    engine = _FakeEngine(rows=[{"n": 7}])
    cache = _MemoryCache()
    repo = _repo(engine, cache=cache, cache_ttl=30)
    first = await repo.query("SELECT :n AS n", {"n": 7})
    second = await repo.query("SELECT :n AS n", {"n": 7})
    assert first == [{"n": 7}]
    assert second == [{"n": 7}]
    assert len(engine.calls) == 1
    assert cache.writes == 1


async def test_query_can_skip_cache() -> None:
    engine = _FakeEngine(rows=[{"n": 1}])
    cache = _MemoryCache()
    repo = _repo(engine, cache=cache, cache_ttl=30)
    await repo.query("SELECT :n AS n", {"n": 1}, use_cache=False)
    await repo.query("SELECT :n AS n", {"n": 1}, use_cache=False)
    assert len(engine.calls) == 2
    assert cache.writes == 0


def test_enabled_analytics_mounts_admin_routes() -> None:
    settings = make_settings()
    settings.db.enabled = True
    settings.db.host = "db.example"
    settings.db.user = "u"
    settings.db.name = "app"
    settings.auth.enabled = True
    settings.auth.session_backend = "memory"
    settings.analytics.enabled = True
    settings.analytics_db.host = "sr.example"
    settings.analytics_db.user = "reader"
    settings.analytics_db.name = "ads"
    app = create_app(settings)
    paths = app.openapi()["paths"]
    assert "/api/analytics/status" in paths
    assert "/api/analytics/ping" in paths
