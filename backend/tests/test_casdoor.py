"""Casdoor OIDC：用 MockTransport 模拟发现、换 Token、JWKS。"""

from collections.abc import AsyncIterator
import time
from typing import Any
from urllib.parse import parse_qs
from urllib.parse import urlparse

from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI
import httpx
from joserfc import jwt as jose_jwt
from joserfc.jwk import RSAKey
from pydantic import SecretStr
import pytest
import pytest_asyncio

from app.core import config as config_module
from app.main import create_app
from app.modules.auth.casdoor import CasdoorClient
from app.modules.auth.models import Role
from app.modules.auth.repository import UserRepository

pytestmark = pytest.mark.integration

_ISSUER = "https://casdoor.test"
_CLIENT_ID = "app-client"


def _rsa_pair() -> tuple[Any, dict[str, Any]]:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public = RSAKey.import_key(key.public_key(), {"kid": "k1"})
    jwk = public.as_dict()
    jwk["kid"] = "k1"
    return key, {"keys": [jwk]}


def _id_token(
    private_key: Any,
    *,
    nonce: str,
    sub: str = "u-1",
    kid: str = "k1",
    iat_skew: int = 0,
) -> str:
    now = int(time.time())
    payload = {
        "iss": _ISSUER,
        "aud": [_CLIENT_ID],
        "sub": sub,
        "nonce": nonce,
        "exp": now + 300,
        "iat": now + iat_skew,
        "nbf": now + iat_skew,
        "name": "alice",
        "preferred_username": "sso_alice",
    }
    header = {"alg": "RS256", "kid": kid}
    signing_key = RSAKey.import_key(private_key, {"kid": kid})
    return jose_jwt.encode(header, payload, signing_key)


class FakeCasdoor:
    """最小 OIDC 假服务。"""

    def __init__(self) -> None:
        self.private_key, self.jwks = _rsa_pair()
        self.last_nonce = ""
        self.fail_sig = False
        self.fail_nonce = False
        self.iat_skew = 0
        self.pad_token = False

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/.well-known/openid-configuration"):
            return httpx.Response(
                200,
                json={
                    "issuer": _ISSUER,
                    "authorization_endpoint": (
                        f"{_ISSUER}/login/oauth/authorize"
                    ),
                    "token_endpoint": f"{_ISSUER}/api/login/oauth/access_token",
                    "jwks_uri": f"{_ISSUER}/.well-known/jwks",
                    "userinfo_endpoint": f"{_ISSUER}/api/userinfo",
                    "end_session_endpoint": f"{_ISSUER}/api/logout",
                },
            )
        if path.endswith("/.well-known/jwks"):
            return httpx.Response(200, json=self.jwks)
        if path.endswith("/api/login/oauth/access_token"):
            nonce = "bad-nonce" if self.fail_nonce else self.last_nonce
            key = (
                rsa.generate_private_key(public_exponent=65537, key_size=2048)
                if self.fail_sig
                else self.private_key
            )
            token = _id_token(key, nonce=nonce, iat_skew=self.iat_skew)
            if self.pad_token:
                token = ".".join(f"{part}=" for part in token.split("."))
            return httpx.Response(
                200,
                json={
                    "id_token": token,
                    "access_token": "atk",
                    "token_type": "Bearer",
                },
            )
        if path.endswith("/api/userinfo"):
            return httpx.Response(
                200,
                json={
                    "sub": "u-1",
                    "name": "sso_alice",
                    "email": "alice@example.com",
                    "picture": "https://example.com/a.png",
                },
            )
        return httpx.Response(404, json={"error": path})


@pytest_asyncio.fixture
async def casdoor_app(
    integration_settings: config_module.Settings,
    migrated_test_db: str,
    test_redis: object,
) -> AsyncIterator[tuple[FastAPI, FakeCasdoor]]:
    _ = test_redis
    fake = FakeCasdoor()
    settings = integration_settings.model_copy(deep=True)
    settings.db.enabled = True
    settings.db.name = migrated_test_db
    settings.redis.enabled = True
    settings.redis.db = settings.redis.test_db
    settings.auth.enabled = True
    settings.auth.provider = "casdoor"
    settings.auth.session_backend = "redis"
    settings.auth.admin_init_username = ""
    settings.auth.admin_init_password = SecretStr("")
    settings.casdoor.endpoint = _ISSUER
    settings.casdoor.client_id = _CLIENT_ID
    settings.casdoor.client_secret = SecretStr("secret")
    settings.casdoor.redirect_uri = "http://test/api/auth/callback"
    settings.app.frontend_url = ""
    settings.llm.enabled = False
    settings.log.dir = ""
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        app.state.casdoor_client = CasdoorClient(
            settings.casdoor, transport=httpx.MockTransport(fake.handler)
        )
        factory = app.state.db_session_factory
        async with factory() as session:
            repo = UserRepository(session)
            existing = await repo.get_by_casdoor_id("u-1")
            if existing is not None:
                existing.role = Role.USER.value
                existing.is_active = True
                await session.commit()
        await app.state.config_service.seed_missing(overwrite=True)
        yield app, fake


@pytest_asyncio.fixture
async def casdoor_client(
    casdoor_app: tuple[FastAPI, FakeCasdoor],
) -> AsyncIterator[tuple[httpx.AsyncClient, FakeCasdoor]]:
    app, fake = casdoor_app
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://test",
        follow_redirects=False,
    ) as client:
        yield client, fake


async def _start_login(client: httpx.AsyncClient, fake: FakeCasdoor) -> str:
    resp = await client.get("/api/auth/sso/login")
    assert resp.status_code == 302
    location = resp.headers["location"]
    query = parse_qs(urlparse(location).query)
    state = query["state"][0]
    fake.last_nonce = query["nonce"][0]
    return state


async def test_casdoor_login_success(
    casdoor_client: tuple[httpx.AsyncClient, FakeCasdoor],
) -> None:
    client, fake = casdoor_client
    state = await _start_login(client, fake)
    cb = await client.get(f"/api/auth/callback?code=ok&state={state}")
    assert cb.status_code == 302
    assert cb.headers["location"] == "/"
    assert "session_id" in cb.cookies
    me = await client.get("/api/auth/me")
    assert me.status_code == 200
    body = me.json()["data"]["user"]
    assert body["username"].startswith("sso_alice")
    assert body["role"] == "user"


async def test_casdoor_logout_callback_returns_login(
    casdoor_client: tuple[httpx.AsyncClient, FakeCasdoor],
) -> None:
    client, _fake = casdoor_client
    cb = await client.get("/api/auth/callback")
    assert cb.status_code == 302
    assert cb.headers["location"] == "/login"
    landed = await client.get("/api/auth/callback?state=logout")
    assert landed.status_code == 302
    assert landed.headers["location"] == "/login"


async def test_casdoor_bad_state(
    casdoor_client: tuple[httpx.AsyncClient, FakeCasdoor],
) -> None:
    client, _fake = casdoor_client
    cb = await client.get("/api/auth/callback?code=ok&state=nope")
    assert cb.status_code == 401


async def test_casdoor_nonce_mismatch(
    casdoor_client: tuple[httpx.AsyncClient, FakeCasdoor],
) -> None:
    client, fake = casdoor_client
    fake.fail_nonce = True
    state = await _start_login(client, fake)
    cb = await client.get(f"/api/auth/callback?code=ok&state={state}")
    assert cb.status_code == 401


async def test_casdoor_bad_signature(
    casdoor_client: tuple[httpx.AsyncClient, FakeCasdoor],
) -> None:
    client, fake = casdoor_client
    fake.fail_sig = True
    state = await _start_login(client, fake)
    cb = await client.get(f"/api/auth/callback?code=ok&state={state}")
    assert cb.status_code == 401


async def test_casdoor_accepts_future_iat_within_leeway(
    casdoor_client: tuple[httpx.AsyncClient, FakeCasdoor],
) -> None:
    client, fake = casdoor_client
    fake.iat_skew = 15
    state = await _start_login(client, fake)
    cb = await client.get(f"/api/auth/callback?code=ok&state={state}")
    assert cb.status_code == 302
    assert "session_id" in cb.cookies


async def test_casdoor_accepts_padded_id_token(
    casdoor_client: tuple[httpx.AsyncClient, FakeCasdoor],
) -> None:
    client, fake = casdoor_client
    fake.pad_token = True
    state = await _start_login(client, fake)
    cb = await client.get(f"/api/auth/callback?code=ok&state={state}")
    assert cb.status_code == 302


async def test_casdoor_browser_callback_error_redirects_login(
    casdoor_client: tuple[httpx.AsyncClient, FakeCasdoor],
) -> None:
    client, fake = casdoor_client
    fake.fail_sig = True
    state = await _start_login(client, fake)
    cb = await client.get(
        f"/api/auth/callback?code=ok&state={state}",
        headers={"Accept": "text/html"},
    )
    assert cb.status_code == 302
    assert cb.headers["location"].startswith("/login?error=")
