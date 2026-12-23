"""认证与用户管理集成测试。"""

from collections.abc import AsyncIterator

from fastapi import FastAPI
import httpx
from pydantic import SecretStr
import pytest
import pytest_asyncio

from app.core import config as config_module
from app.main import create_app
from app.modules.auth import password as password_module
from app.modules.auth.models import Role
from app.modules.auth.repository import UserRepository

pytestmark = pytest.mark.integration

_INIT_PASSWORD = "InitAdmin-Pass1"
_NEW_PASSWORD = "Changed-Pass-99"


@pytest_asyncio.fixture
async def auth_app(
    integration_settings: config_module.Settings,
    migrated_test_db: str,
    test_redis: object,
) -> AsyncIterator[FastAPI]:
    """启用认证的应用，会话走 Redis。"""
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
    settings.auth.max_login_failures = 3
    settings.auth.lock_seconds = 60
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
                admin.must_change_password = True
                admin.is_active = True
                await session.commit()
        await app.state.config_service.seed_missing(overwrite=True)
        yield app


@pytest_asyncio.fixture
async def auth_client(
    auth_app: FastAPI,
) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=auth_app, raise_app_exceptions=False)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://test"
    ) as client:
        yield client


async def _login(
    client: httpx.AsyncClient,
    username: str = "admin",
    password: str = _INIT_PASSWORD,
) -> httpx.Response:
    return await client.post(
        "/api/auth/login",
        json={"username": username, "password": password},
    )


async def _ready_admin(client: httpx.AsyncClient) -> str:
    """登录并完成首次改密，返回 CSRF Token。"""
    resp = await _login(client)
    assert resp.status_code == 200, resp.text
    csrf = resp.json()["data"]["csrf_token"]
    changed = await client.post(
        "/api/auth/change-password",
        json={
            "old_password": _INIT_PASSWORD,
            "new_password": _NEW_PASSWORD,
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert changed.status_code == 200, changed.text
    me = await client.get("/api/auth/me")
    return str(me.json()["data"]["csrf_token"])


async def test_login_me_logout(auth_client: httpx.AsyncClient) -> None:
    bad = await _login(auth_client, password="wrong-password")
    assert bad.status_code == 401
    assert bad.json()["msg"] == "用户名或密码错误"

    ok = await _login(auth_client)
    assert ok.status_code == 200
    assert "session_id" in ok.cookies
    me = await auth_client.get("/api/auth/me")
    assert me.status_code == 200
    assert me.json()["data"]["user"]["username"] == "admin"

    csrf = me.json()["data"]["csrf_token"]
    no_csrf = await auth_client.post("/api/auth/logout")
    assert no_csrf.status_code == 403

    out = await auth_client.post(
        "/api/auth/logout", headers={"X-CSRF-Token": csrf}
    )
    assert out.status_code == 200
    me2 = await auth_client.get("/api/auth/me")
    assert me2.status_code == 401


async def test_must_change_password_blocks_admin_api(
    auth_client: httpx.AsyncClient,
) -> None:
    await _login(auth_client)
    blocked = await auth_client.get("/api/users")
    assert blocked.status_code == 403
    assert blocked.json()["code"] == 2005
    csrf = (await auth_client.get("/api/auth/me")).json()["data"]["csrf_token"]
    changed = await auth_client.post(
        "/api/auth/change-password",
        json={
            "old_password": _INIT_PASSWORD,
            "new_password": _NEW_PASSWORD,
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert changed.status_code == 200
    listed = await auth_client.get("/api/users")
    assert listed.status_code == 200


async def test_csrf_required_for_role_change(
    auth_client: httpx.AsyncClient,
) -> None:
    csrf = await _ready_admin(auth_client)
    listed = await auth_client.get("/api/users")
    assert listed.status_code == 200
    items = listed.json()["data"]["items"]
    admin_id = next(item["id"] for item in items if item["username"] == "admin")
    denied = await auth_client.patch(
        f"/api/users/{admin_id}/role", json={"role": "admin"}
    )
    assert denied.status_code == 403
    ok = await auth_client.patch(
        f"/api/users/{admin_id}/role",
        json={"role": "admin"},
        headers={"X-CSRF-Token": csrf},
    )
    assert ok.status_code == 200


async def test_lockout_after_failures(
    auth_client: httpx.AsyncClient,
) -> None:
    for _ in range(3):
        resp = await _login(auth_client, username="nobody", password="x")
        assert resp.status_code == 401
    locked = await _login(auth_client, username="nobody", password="x")
    assert locked.status_code == 429


async def test_normal_user_cannot_list_users(
    auth_app: FastAPI, auth_client: httpx.AsyncClient
) -> None:
    factory = auth_app.state.db_session_factory
    async with factory() as session:
        repo = UserRepository(session)
        existing = await repo.get_by_username("alice")
        if existing is None:
            hashed = await password_module.hash_password("Alice-Password1")
            await repo.add(
                {
                    "username": "alice",
                    "display_name": "Alice",
                    "role": Role.USER.value,
                    "password_hash": hashed,
                    "must_change_password": False,
                }
            )
            await session.commit()
    login = await _login(
        auth_client, username="alice", password="Alice-Password1"
    )
    assert login.status_code == 200
    listed = await auth_client.get("/api/users")
    assert listed.status_code == 403


async def test_disable_user_kills_session(
    auth_app: FastAPI, auth_client: httpx.AsyncClient
) -> None:
    factory = auth_app.state.db_session_factory
    async with factory() as session:
        repo = UserRepository(session)
        user = await repo.get_by_username("bob")
        if user is None:
            hashed = await password_module.hash_password("Bob-Password-1")
            user = await repo.add(
                {
                    "username": "bob",
                    "display_name": "Bob",
                    "role": Role.USER.value,
                    "password_hash": hashed,
                    "must_change_password": False,
                    "is_active": True,
                }
            )
            await session.commit()
            user_id = user.id
        else:
            user.is_active = True
            await session.commit()
            user_id = user.id

    bob = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=auth_app, raise_app_exceptions=False),
        base_url="http://test",
    )
    async with bob:
        login = await _login(bob, username="bob", password="Bob-Password-1")
        assert login.status_code == 200
        csrf = await _ready_admin(auth_client)
        disabled = await auth_client.patch(
            f"/api/users/{user_id}/active",
            json={"is_active": False},
            headers={"X-CSRF-Token": csrf},
        )
        assert disabled.status_code == 200
        me = await bob.get("/api/auth/me")
        assert me.status_code == 401


async def test_admin_reset_password_forces_change(
    auth_app: FastAPI, auth_client: httpx.AsyncClient
) -> None:
    factory = auth_app.state.db_session_factory
    async with factory() as session:
        repo = UserRepository(session)
        user = await repo.get_by_username("carol")
        if user is None:
            hashed = await password_module.hash_password("Carol-Password1")
            user = await repo.add(
                {
                    "username": "carol",
                    "display_name": "Carol",
                    "role": Role.USER.value,
                    "password_hash": hashed,
                    "must_change_password": False,
                    "is_active": True,
                }
            )
            await session.commit()
        user_id = user.id

    csrf = await _ready_admin(auth_client)
    reset = await auth_client.patch(
        f"/api/users/{user_id}/password",
        json={"new_password": "Carol-Reset-99"},
        headers={"X-CSRF-Token": csrf},
    )
    assert reset.status_code == 200, reset.text
    assert reset.json()["data"]["must_change_password"] is True

    carol = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=auth_app, raise_app_exceptions=False),
        base_url="http://test",
    )
    async with carol:
        old = await _login(carol, username="carol", password="Carol-Password1")
        assert old.status_code == 401
        ok = await _login(carol, username="carol", password="Carol-Reset-99")
        assert ok.status_code == 200
        me = await carol.get("/api/auth/me")
        assert me.json()["data"]["user"]["must_change_password"] is True
