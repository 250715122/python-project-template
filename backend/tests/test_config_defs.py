"""系统参数校验与脱敏的单元测试。"""

from pydantic import SecretStr
import pytest

from app.audit import mask
from app.modules.system import bootstrap
from app.modules.system import config_defs
from app.modules.system import snapshot
from tests.conftest import make_settings


def test_int_range() -> None:
    defn = config_defs.CONFIG_BY_KEY["audit.retention_days"]
    assert config_defs.normalize_value(defn, 7) == "7"
    with pytest.raises(ValueError, match="不能小于"):
        config_defs.normalize_value(defn, 0)
    with pytest.raises(ValueError, match="不能大于"):
        config_defs.normalize_value(defn, 400)


def test_bool_and_enum() -> None:
    flag = config_defs.CONFIG_BY_KEY["auth.local_login_enabled"]
    assert config_defs.normalize_value(flag, True) == "true"
    assert config_defs.normalize_value(flag, "false") == "false"
    role = config_defs.CONFIG_BY_KEY["auth.default_role"]
    assert config_defs.normalize_value(role, "user") == "user"
    with pytest.raises(ValueError, match="只允许"):
        config_defs.normalize_value(role, "root")


def test_mask_sensitive_fields() -> None:
    masked = mask.mask_mapping(
        {
            "username": "admin",
            "password": "secret-value",
            "csrf_token": "abc",
            "nested": {"api_key": "k"},
        }
    )
    assert masked is not None
    assert masked["username"] == "admin"
    assert masked["password"] == "***"
    assert masked["csrf_token"] == "***"
    nested = masked["nested"]
    assert isinstance(nested, dict)
    assert nested["api_key"] == "***"


def test_snapshot_roundtrip() -> None:
    secret = "x" * 32
    token = snapshot.dump_snapshot(
        secret, {"configs": {"site.title": "demo"}, "llm_runtime": None}
    )
    loaded = snapshot.load_snapshot(secret, token)
    assert loaded["configs"]["site.title"] == "demo"
    with pytest.raises(ValueError, match="无法解密"):
        snapshot.load_snapshot("y" * 32, token)


def test_bootstrap_hides_secrets() -> None:
    settings = make_settings()
    settings.app.secret_key = SecretStr("top-secret")
    rows = bootstrap.list_bootstrap(settings)
    dumped = str(rows)
    assert "top-secret" not in dumped
    secret = next(item for item in rows if item["key"] == "APP_SECRET_KEY")
    assert secret["value"] == "已配置"
    assert secret["requires_restart"] is True
    analytics_flag = next(
        item for item in rows if item["key"] == "ANALYTICS_ENABLED"
    )
    assert analytics_flag["value"] == "false"
