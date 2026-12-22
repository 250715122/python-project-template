import httpx
from loguru import logger

from app.core import context
from app.core import logging as app_logging
from tests.conftest import make_settings


async def test_health_envelope_and_request_id(
    client: httpx.AsyncClient,
) -> None:
    resp = await client.get("/health")
    body = resp.json()
    assert resp.status_code == 200
    assert body["code"] == 0
    assert body["data"] == {"status": "alive"}
    assert body["request_id"] == resp.headers["x-request-id"]
    assert body["request_id"] != context.NO_REQUEST_ID


async def test_request_id_passthrough(client: httpx.AsyncClient) -> None:
    resp = await client.get("/health", headers={"X-Request-ID": "abc-123"})
    assert resp.headers["x-request-id"] == "abc-123"
    assert resp.json()["request_id"] == "abc-123"


async def test_unsafe_request_id_replaced(
    client: httpx.AsyncClient,
) -> None:
    bad = "x\nINJECTED"
    resp = await client.get("/health", headers={"X-Request-ID": bad})
    assert resp.headers["x-request-id"] != bad
    too_long = "a" * 200
    resp = await client.get("/health", headers={"X-Request-ID": too_long})
    assert resp.headers["x-request-id"] != too_long


async def test_ready_placeholder(client: httpx.AsyncClient) -> None:
    resp = await client.get("/ready")
    assert resp.status_code == 200
    assert resp.json()["data"] == {"status": "ready"}


async def test_access_log_has_request_id_and_no_query(
    client: httpx.AsyncClient,
) -> None:
    # ASGITransport 不触发 lifespan，需显式初始化日志（装上 request_id 补丁）。
    app_logging.setup_logging(make_settings().log)
    records: list[str] = []
    sink_id = logger.add(
        lambda msg: records.append(
            f"{msg.record['extra'].get('request_id')}|{msg.record['message']}"
        ),
        format="{message}",
    )
    try:
        await client.get(
            "/health?token=secret-token",
            headers={"X-Request-ID": "rid-42"},
        )
    finally:
        logger.remove(sink_id)

    access = [r for r in records if "GET /health" in r]
    assert access, records
    assert access[0].startswith("rid-42|")
    assert "secret-token" not in access[0]
