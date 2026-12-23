"""OpenAPI 导出脚本应包含全部内置路由。"""

import importlib.util
from pathlib import Path
from types import ModuleType


def _load_dump_module() -> ModuleType:
    path = Path(__file__).resolve().parents[2] / "scripts" / "dump_openapi.py"
    spec = importlib.util.spec_from_file_location("dump_openapi", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_schema_app_includes_analytics_routes() -> None:
    module = _load_dump_module()
    paths = module.build_schema_app().openapi()["paths"]
    assert "/api/analytics/status" in paths
    assert "/api/analytics/ping" in paths
    assert "/api/users/{user_id}/password" in paths
