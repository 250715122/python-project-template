"""大模型管理与对话接口集成测试。"""

from collections.abc import AsyncIterator

from fastapi import FastAPI
import httpx
import httpx2
from pydantic import SecretStr
import pytest
import pytest_asyncio

from app.core import config as config_module
from app.main import create_app
from app.modules.auth import password as password_module
from app.modules.auth.repository import UserRepository
from tests.llm_support import json_body
from tests.llm_support import mock_transport
from tests.llm_support import sse_ok

pytestmark = pytest.mark.integration

_INIT_PASSWORD = "InitAdmin-Pass1"


def _handler(request: httpx2.Request) -> httpx2.Response:
    model = str(json_body(request).get("model") or "")
    text = "pong" if model else "pong"
    return httpx2.Response(
        200,
        headers={"content-type": "text/event-stream"},
        text=sse_ok(text),
    )


@pytest_asyncio.fixture
async def llm_app(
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
    settings.log.dir = ""
    settings.llm.enabled = True
    settings.llm.base_url = "https://127.0.0.1/v1"
    settings.llm.api_key = SecretStr("sk-test-llm")
    settings.llm.primary_model = "primary-model"
    settings.llm.fallback_model = "fallback-model"
    settings.llm.allow_insecure_url = True
    if not settings.app.secret_key.get_secret_value():
        settings.app.secret_key = SecretStr("x" * 32)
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
        app.state.llm_gateway._transport = mock_transport(_handler)
        yield app


@pytest_asyncio.fixture
async def llm_client(llm_app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=llm_app, raise_app_exceptions=False)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://test"
    ) as client:
        yield client


async def _login(client: httpx.AsyncClient) -> str:
    resp = await client.post(
        "/api/auth/login",
        json={"username": "admin", "password": _INIT_PASSWORD},
    )
    assert resp.status_code == 200, resp.text
    return str(resp.json()["data"]["csrf_token"])


async def test_config_masks_key_and_rejects_untested_fallback(
    llm_client: httpx.AsyncClient,
) -> None:
    csrf = await _login(llm_client)
    headers = {"X-CSRF-Token": csrf}
    cfg = await llm_client.get("/api/llm/config")
    assert cfg.status_code == 200
    data = cfg.json()["data"]
    assert "sk-test-llm" not in str(data)
    assert data["primary"]["api_key_mask"].startswith("****")
    bad = await llm_client.put(
        "/api/llm/config",
        headers=headers,
        json={"fallback": {"enabled": True}},
    )
    assert bad.status_code == 400
    assert "测试连接" in bad.json()["msg"]
    tested = await llm_client.post(
        "/api/llm/test",
        headers=headers,
        json={
            "role": "fallback",
            "base_url": "https://127.0.0.1/v1",
            "model": "fallback-model",
            "allow_insecure_url": True,
        },
    )
    assert tested.status_code == 200, tested.text
    enabled = await llm_client.put(
        "/api/llm/config",
        headers=headers,
        json={"fallback": {"enabled": True}},
    )
    assert enabled.status_code == 200, enabled.text
    assert enabled.json()["data"]["fallback"]["tested"] is True


async def test_chat_stream_and_call_log(
    llm_app: FastAPI, llm_client: httpx.AsyncClient
) -> None:
    csrf = await _login(llm_client)
    headers = {"X-CSRF-Token": csrf}
    tested = await llm_client.post(
        "/api/llm/test", headers=headers, json={"role": "primary"}
    )
    assert tested.status_code == 200, tested.text
    chat = await llm_client.post(
        "/api/llm/chat",
        headers=headers,
        json={"messages": [{"role": "user", "content": "你好"}]},
    )
    assert chat.status_code == 200, chat.text
    assert chat.json()["data"]["content"] == "pong"
    stream = await llm_client.post(
        "/api/llm/chat/stream",
        headers=headers,
        json={"messages": [{"role": "user", "content": "你好"}]},
    )
    assert stream.status_code == 200
    assert "pong" in stream.text
    writer = llm_app.state.llm_writer
    await writer.drain()
    logs = await llm_client.get("/api/llm/calls")
    assert logs.status_code == 200
    items = logs.json()["data"]["items"]
    assert items
    assert "prompt_text" not in items[0]
    detail = await llm_client.get(f"/api/llm/calls/{items[0]['id']}")
    assert detail.status_code == 200
    assert detail.json()["data"]["prompt_text"]


async def test_reveal_secret_is_audited(
    llm_app: FastAPI, llm_client: httpx.AsyncClient
) -> None:
    await _login(llm_client)
    revealed = await llm_client.get(
        "/api/llm/config/secret", params={"role": "primary"}
    )
    assert revealed.status_code == 200, revealed.text
    assert revealed.json()["data"]["api_key"] == "sk-test-llm"
    writer = llm_app.state.audit_writer
    await writer.drain()
    ops = await llm_client.get(
        "/api/audit/operation-logs", params={"module": "大模型"}
    )
    actions = [item["action"] for item in ops.json()["data"]["items"]]
    assert "读取审计" in actions
    assert "sk-test-llm" not in str(ops.json())


async def test_save_probe_failure_keeps_current_config(
    llm_app: FastAPI, llm_client: httpx.AsyncClient
) -> None:
    csrf = await _login(llm_client)
    headers = {"X-CSRF-Token": csrf}
    before = await llm_client.get("/api/llm/config")
    old_threshold = before.json()["data"]["fail_threshold"]

    def boom(unused_request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(500, json={"error": {"message": "down"}})

    llm_app.state.llm_gateway._transport = mock_transport(boom)
    failed = await llm_client.put(
        "/api/llm/config",
        headers=headers,
        json={"fail_threshold": old_threshold + 1},
    )
    assert failed.status_code == 502, failed.text
    after = await llm_client.get("/api/llm/config")
    assert after.json()["data"]["fail_threshold"] == old_threshold

    llm_app.state.llm_gateway._transport = mock_transport(_handler)
    saved = await llm_client.put(
        "/api/llm/config",
        headers=headers,
        json={"fail_threshold": old_threshold + 1},
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["data"]["last_good_available"] is True
    restored = await llm_client.post("/api/llm/config/restore", headers=headers)
    assert restored.status_code == 200, restored.text


async def test_ssrf_rejects_metadata_url(
    llm_client: httpx.AsyncClient,
) -> None:
    csrf = await _login(llm_client)
    resp = await llm_client.put(
        "/api/llm/config",
        headers={"X-CSRF-Token": csrf},
        json={
            "allow_insecure_url": True,
            "primary": {"base_url": "https://169.254.169.254/v1"},
        },
    )
    assert resp.status_code == 400
    assert "元数据" in resp.json()["msg"]
