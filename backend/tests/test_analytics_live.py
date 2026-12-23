"""只读数据源集成测试：未配置 StarRocks 时跳过。"""

import pytest

from app.analytics.engine import check_engine
from app.analytics.engine import create_engine
from app.analytics.repository import AnalyticsRepository
from app.core import config as config_module
from app.core import exceptions

pytestmark = pytest.mark.integration


def _analytics_settings() -> config_module.Settings:
    settings = config_module.load_settings()
    db = settings.analytics_db
    if not (db.host and db.user and db.name):
        pytest.skip("未配置 ANALYTICS_DB_*，跳过只读数据源集成测试")
    return settings


async def test_parameterized_select_against_readonly_source() -> None:
    settings = _analytics_settings()
    engine = create_engine(settings.analytics_db, settings.analytics)
    try:
        await check_engine(engine)
        repo = AnalyticsRepository(engine, settings.analytics)
        row = await repo.query_one("SELECT :n AS n", {"n": 1})
        assert row is not None
        assert int(row["n"]) == 1
        with pytest.raises(exceptions.BizException) as exc:
            await repo.query("DELETE FROM not_a_real_table")
        assert exc.value.code == exceptions.ErrorCode.ANALYTICS_READONLY
    finally:
        await engine.dispose()
