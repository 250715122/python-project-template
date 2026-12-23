"""系统参数与审计日志集成测试。"""

from collections.abc import AsyncIterator

from fastapi import FastAPI
import httpx
from pydantic import SecretStr
import pytest
import pytest_asyncio

from app.core import config as config_module
from app.main import create_app
from app.modules.auth import password as password_module
from app.modules.auth.repository import UserRepository

pytestmark = pytest.mark.integration

_INIT_PASSWORD = "InitAdmin-Pass1"
_NEW_PASSWORD = "Changed-Pass-99"


@pytest_asyncio.fixture
async def admin_app(
    integration_settings: config_module.Settings,
    migrated_test_db: str,
    test_redis: object,
) -> AsyncIterator[FastAPI]:
    _ = test_redis
    settings = integration_settings.model_copy(deep=True)
    settings.db.enabled = True
    settings.db.name = migrated_test_db
    settings.redis.enabled = True
    settings.redis.db = settings.redis.test_db
    settings.auth.enabled = True
    settings.auth.provider = "local"
    settings.auth.session_backend = "redis"
    settings.auth.admin_init_username = "admin"
    settings.auth.admin_init_password = SecretStr(_INIT_PASSWORD)
    settings.llm.enabled = False
    settings.log.dir = ""
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        factory = app.state.db_session_factory
        async with factory() as session:
            repo = UserRepository(session)
            admin = await repo.get_by_username("admin")
            if admin is not None:
                admin.password_hash = await password_module.hash_password(
                    _INIT_PASSWORD
                )
                admin.must_change_password = False
                admin.is_active = True
                await session.commit()
        await app.state.config_service.seed_missing(overwrite=True)
        yield app


@pytest_asyncio.fixture
async def admin_client(
    admin_app: FastAPI,
) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=admin_app, raise_app_exceptions=False)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://test"
    ) as client:
        yield client


async def _login_admin(client: httpx.AsyncClient) -> str:
    resp = await client.post(
        "/api/auth/login",
        json={"username": "admin", "password": _INIT_PASSWORD},
    )
    assert resp.status_code == 200, resp.text
    return str(resp.json()["data"]["csrf_token"])


async def test_login_and_config_change_are_audited(
    admin_app: FastAPI, admin_client: httpx.AsyncClient
) -> None:
    csrf = await _login_admin(admin_client)
    writer = admin_app.state.audit_writer
    await writer.drain()

    logs = await admin_client.get("/api/audit/login-logs")
    assert logs.status_code == 200
    items = logs.json()["data"]["items"]
    assert any(
        item["username"] == "admin" and item["success"] is True
        for item in items
    )
    dumped = str(logs.json())
    assert _INIT_PASSWORD not in dumped

    updated = await admin_client.patch(
        "/api/system/configs/site.announcement",
        json={"value": "今晚维护"},
        headers={"X-CSRF-Token": csrf},
    )
    assert updated.status_code == 200, updated.text
    await writer.drain()

    ops = await admin_client.get(
        "/api/audit/operation-logs", params={"module": "系统参数"}
    )
    assert ops.status_code == 200
    op_items = ops.json()["data"]["items"]
    assert any(item["action"] == "修改参数" for item in op_items)
    assert "今晚维护" in str(ops.json())

    changes = await admin_client.get(
        "/api/audit/data-changes", params={"table_name": "system_config"}
    )
    assert changes.status_code == 200
    change_items = changes.json()["data"]["items"]
    assert change_items
    detail = await admin_client.get(
        f"/api/audit/data-changes/{change_items[0]['id']}"
    )
    assert detail.status_code == 200
    await writer.drain()
    read_ops = await admin_client.get(
        "/api/audit/operation-logs", params={"module": "审计"}
    )
    actions = [item["action"] for item in read_ops.json()["data"]["items"]]
    assert "读取审计" in actions


async def test_config_validation_and_runtime_effect(
    admin_client: httpx.AsyncClient,
) -> None:
    csrf = await _login_admin(admin_client)
    bad = await admin_client.patch(
        "/api/system/configs/audit.retention_days",
        json={"value": 0},
        headers={"X-CSRF-Token": csrf},
    )
    assert bad.status_code == 400

    ok = await admin_client.patch(
        "/api/system/configs/site.title",
        json={"value": "测试站点"},
        headers={"X-CSRF-Token": csrf},
    )
    assert ok.status_code == 200
    site = await admin_client.get("/api/system/site")
    assert site.json()["data"]["title"] == "测试站点"

    overview = await admin_client.get("/api/system/overview")
    assert overview.status_code == 200
    names = [item["name"] for item in overview.json()["data"]["capabilities"]]
    assert "system" in names
    listed = await admin_client.get("/api/system/configs")
    assert listed.status_code == 200
    title = next(
        item for item in listed.json()["data"] if item["key"] == "site.title"
    )
    assert title["source"] == "database"
    assert title["requires_restart"] is False


async def test_bootstrap_history_rollback_and_snapshot(
    admin_client: httpx.AsyncClient,
) -> None:
    csrf = await _login_admin(admin_client)
    headers = {"X-CSRF-Token": csrf}
    boot = await admin_client.get("/api/system/bootstrap-configs")
    assert boot.status_code == 200
    dumped = str(boot.json())
    assert "DB_PASSWORD" in dumped
    for item in boot.json()["data"]:
        assert item["editable"] is False
        assert item["requires_restart"] is True
        if item["sensitive"]:
            assert item["value"] in {"已配置", "未配置"}

    first = await admin_client.patch(
        "/api/system/configs/site.announcement",
        json={"value": "第一次公告"},
        headers=headers,
    )
    assert first.status_code == 200, first.text
    second = await admin_client.patch(
        "/api/system/configs/site.announcement",
        json={"value": "第二次公告"},
        headers=headers,
    )
    assert second.status_code == 200, second.text
    history = await admin_client.get(
        "/api/system/configs/site.announcement/history"
    )
    assert history.status_code == 200
    rows = history.json()["data"]
    assert rows
    latest = rows[0]
    assert latest["old_value"] == "第一次公告"
    assert latest["new_value"] == "第二次公告"
    rolled = await admin_client.post(
        f"/api/system/config-history/{latest['id']}/rollback",
        headers=headers,
    )
    assert rolled.status_code == 200, rolled.text
    site = await admin_client.get("/api/system/site")
    assert site.json()["data"]["announcement"] == "第一次公告"

    exported = await admin_client.get("/api/system/configs/export")
    assert exported.status_code == 200, exported.text
    token = exported.json()["data"]["ciphertext"]
    assert token
    assert "第一次公告" not in token
    changed = await admin_client.patch(
        "/api/system/configs/site.announcement",
        json={"value": "导入前"},
        headers=headers,
    )
    assert changed.status_code == 200
    imported = await admin_client.post(
        "/api/system/configs/import",
        json={"ciphertext": token},
        headers=headers,
    )
    assert imported.status_code == 200, imported.text
    restored = await admin_client.get("/api/system/site")
    assert restored.json()["data"]["announcement"] == "第一次公告"


async def test_user_role_change_writes_operation_log(
    admin_app: FastAPI, admin_client: httpx.AsyncClient
) -> None:
    factory = admin_app.state.db_session_factory
    async with factory() as session:
        repo = UserRepository(session)
        user = await repo.get_by_username("carol")
        if user is None:
            hashed = await password_module.hash_password("Carol-Pass-1")
            user = await repo.add(
                {
                    "username": "carol",
                    "display_name": "Carol",
                    "role": "user",
                    "password_hash": hashed,
                    "must_change_password": False,
                }
            )
            await session.commit()
        user_id = user.id

    csrf = await _login_admin(admin_client)
    changed = await admin_client.patch(
        f"/api/users/{user_id}/role",
        json={"role": "admin"},
        headers={"X-CSRF-Token": csrf},
    )
    assert changed.status_code == 200, changed.text
    await admin_app.state.audit_writer.drain()
    ops = await admin_client.get(
        "/api/audit/operation-logs", params={"module": "用户管理"}
    )
    assert any(
        item["action"] == "修改角色" for item in ops.json()["data"]["items"]
    )
    # 还原，避免影响后续用例里“最后一个管理员”的判断。
    restore = await admin_client.patch(
        f"/api/users/{user_id}/role",
        json={"role": "user"},
        headers={"X-CSRF-Token": csrf},
    )
    assert restore.status_code == 200


async def test_normal_user_cannot_read_audit(
    admin_app: FastAPI, admin_client: httpx.AsyncClient
) -> None:
    factory = admin_app.state.db_session_factory
    async with factory() as session:
        repo = UserRepository(session)
        if await repo.get_by_username("dave") is None:
            hashed = await password_module.hash_password("Dave-Pass-12")
            await repo.add(
                {
                    "username": "dave",
                    "display_name": "Dave",
                    "role": "user",
                    "password_hash": hashed,
                    "must_change_password": False,
                }
            )
            await session.commit()
    login = await admin_client.post(
        "/api/auth/login",
        json={"username": "dave", "password": "Dave-Pass-12"},
    )
    assert login.status_code == 200
    denied = await admin_client.get("/api/audit/login-logs")
    assert denied.status_code == 403
    configs = await admin_client.get("/api/system/configs")
    assert configs.status_code == 403


async def test_audit_write_failure_does_not_break_login(
    admin_app: FastAPI, admin_client: httpx.AsyncClient
) -> None:
    writer = admin_app.state.audit_writer

    async def boom(unused_event: object) -> None:
        raise RuntimeError("disk full")

    writer._write = boom  # noqa: SLF001
    resp = await admin_client.post(
        "/api/auth/login",
        json={"username": "admin", "password": _INIT_PASSWORD},
    )
    assert resp.status_code == 200
    await writer.drain()
