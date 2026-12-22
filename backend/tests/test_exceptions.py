from collections.abc import Callable

from fastapi import FastAPI
from fastapi import HTTPException
import httpx
from pydantic import BaseModel
import pytest

from app.core import exceptions


def _app_with_error_routes(factory: Callable[..., FastAPI]) -> FastAPI:
    app = factory()

    class Item(BaseModel):
        qty: int

    @app.get("/t/biz")
    async def biz() -> None:
        raise exceptions.BizException(
            exceptions.ErrorCode.CONFLICT, "资源冲突", http_status=409
        )

    @app.get("/t/http")
    async def http_err() -> None:
        raise HTTPException(status_code=403, detail="禁止访问")

    @app.post("/t/validate")
    async def validate(item: Item) -> Item:
        return item

    @app.get("/t/boom")
    async def boom() -> None:
        raise RuntimeError("内部细节 password=hunter2")

    return app


@pytest.fixture
async def err_client(
    app_factory: Callable[..., FastAPI],
) -> httpx.AsyncClient:
    app = _app_with_error_routes(app_factory)
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    return httpx.AsyncClient(transport=transport, base_url="http://test")


def _assert_envelope(body: dict[str, object]) -> None:
    assert set(body) == {"code", "msg", "data", "request_id"}


async def test_biz_exception(err_client: httpx.AsyncClient) -> None:
    resp = await err_client.get("/t/biz")
    body = resp.json()
    _assert_envelope(body)
    assert resp.status_code == 409
    assert body["code"] == exceptions.ErrorCode.CONFLICT
    assert body["msg"] == "资源冲突"


async def test_http_exception(err_client: httpx.AsyncClient) -> None:
    resp = await err_client.get("/t/http")
    body = resp.json()
    _assert_envelope(body)
    assert resp.status_code == 403
    assert body["code"] == exceptions.ErrorCode.FORBIDDEN


async def test_unknown_route_is_enveloped(
    err_client: httpx.AsyncClient,
) -> None:
    resp = await err_client.get("/no-such-route")
    _assert_envelope(resp.json())
    assert resp.status_code == 404
    assert resp.json()["code"] == exceptions.ErrorCode.NOT_FOUND


async def test_validation_error(err_client: httpx.AsyncClient) -> None:
    resp = await err_client.post("/t/validate", json={"qty": "abc"})
    body = resp.json()
    _assert_envelope(body)
    assert resp.status_code == 422
    assert body["code"] == exceptions.ErrorCode.VALIDATION_ERROR
    assert body["data"][0]["field"] == "body.qty"


async def test_unknown_exception_hides_details(
    err_client: httpx.AsyncClient,
) -> None:
    resp = await err_client.get("/t/boom")
    body = resp.json()
    _assert_envelope(body)
    assert resp.status_code == 500
    assert body["code"] == exceptions.ErrorCode.INTERNAL_ERROR
    assert "hunter2" not in resp.text
    assert "Traceback" not in resp.text
    assert resp.headers["x-request-id"] == body["request_id"]
