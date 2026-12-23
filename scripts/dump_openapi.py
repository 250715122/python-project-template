"""导出 OpenAPI 文档，供前端生成 TypeScript 类型。

用法：在仓库根目录执行
``uv run --project backend python scripts/dump_openapi.py frontend/.openapi.json``。
文档包含全部内置路由，不依赖能力开关，这样前端类型在能力默认关闭时也完整。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

# 脚本在 scripts/ 下，需要把 backend/ 加入搜索路径才能导入 app 包。
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from fastapi import FastAPI  # noqa: E402

from app.analytics.router import router as analytics_router  # noqa: E402
from app.audit.router import router as audit_router  # noqa: E402
from app.llm.router import router as llm_router  # noqa: E402
from app.modules.auth.router import router as auth_router  # noqa: E402
from app.modules.auth.users_router import router as users_router  # noqa: E402
from app.modules.system import health  # noqa: E402
from app.modules.system.router import router as system_router  # noqa: E402

_DEFAULT_OUT = Path("openapi.json")


def build_schema_app() -> FastAPI:
    """组装只用于导出文档的应用，不连接任何外部服务。"""
    app = FastAPI(title="python-project-template")
    app.include_router(health.router)
    app.include_router(auth_router)
    app.include_router(users_router)
    app.include_router(system_router)
    app.include_router(audit_router)
    app.include_router(llm_router)
    app.include_router(analytics_router)
    return app


def main() -> None:
    """把 OpenAPI JSON 写到指定路径。"""
    dest = Path(sys.argv[1]) if len(sys.argv) > 1 else _DEFAULT_OUT
    dest.parent.mkdir(parents=True, exist_ok=True)
    payload = build_schema_app().openapi()
    dest.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
