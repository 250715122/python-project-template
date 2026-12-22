"""按 ``DB_*`` 配置在目标 PostgreSQL 上创建业务库与测试库（已存在则跳过）。

用途：换一台 PostgreSQL（新项目、新环境）后，只改 ``.env`` 再执行
``just db-init``，不需要手工建库。只创建库，不建表；表结构由 Alembic 迁移。

要求 ``DB_USER`` 具备 CREATEDB 权限。库名来自 ``DB_NAME`` / ``DB_TEST_NAME``，
并按标识符安全引用，不做字符串拼接注入。
"""

import asyncio
from pathlib import Path
import sys

# 脚本在 scripts/ 下，需要把 backend/ 加入搜索路径才能导入 app 包。
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from sqlalchemy import text  # noqa: E402
from sqlalchemy.ext.asyncio import create_async_engine  # noqa: E402

from app.core import config as config_module  # noqa: E402

# 连到维护库 postgres 执行 CREATE DATABASE（它不能在事务里执行）。
_MAINTENANCE_DB = "postgres"


def _quote_ident(name: str) -> str:
    """按 PostgreSQL 规则引用标识符。"""
    return '"' + name.replace('"', '""') + '"'


async def _ensure_database(
    settings: config_module.DatabaseSettings, name: str
) -> bool:
    """库不存在则创建，返回是否新建。"""
    engine = create_async_engine(
        settings.url(_MAINTENANCE_DB), isolation_level="AUTOCOMMIT"
    )
    try:
        async with engine.connect() as conn:
            exists = await conn.scalar(
                text("SELECT 1 FROM pg_database WHERE datname = :name"),
                {"name": name},
            )
            if exists:
                return False
            await conn.execute(text(f"CREATE DATABASE {_quote_ident(name)}"))
            return True
    finally:
        await engine.dispose()


async def main() -> int:
    """创建配置中声明的库，返回进程退出码。"""
    settings = config_module.load_settings().db
    if not settings.enabled:
        print("DB_ENABLED=false，无需建库")  # noqa: T201
        return 0
    if not (settings.host and settings.user):
        print("缺少 DB_HOST / DB_USER，无法建库")  # noqa: T201
        return 1
    names = [n for n in (settings.name, settings.test_name) if n]
    if not names:
        print("未配置 DB_NAME / DB_TEST_NAME，无库可建")  # noqa: T201
        return 1
    for name in names:
        created = await _ensure_database(settings, name)
        print(f"{'已创建' if created else '已存在'}: {name}")  # noqa: T201
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
