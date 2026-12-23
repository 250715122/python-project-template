"""大模型网关单元测试：不依赖真实外部服务。"""

import asyncio
from collections.abc import AsyncIterator
import time

import httpx2
from openai import APIStatusError
from openai import APITimeoutError
from openai import AuthenticationError
from openai import RateLimitError
import pytest

from app.core import exceptions
from app.llm import crypto
from app.llm import errors
from app.llm import ssrf
from app.llm.circuit import MemoryCircuitBreaker
from app.llm.gateway import LlmGateway
from app.llm.types import EndpointConfig
from app.llm.types import LlmRuntimeConfig
from tests.llm_support import json_body
from tests.llm_support import mock_transport
from tests.llm_support import sse_chunk
from tests.llm_support import sse_ok


class _FakeStore:
    def __init__(self, cfg: LlmRuntimeConfig) -> None:
        self.cfg = cfg
        self.tested: list[str] = []

    async def load(self) -> LlmRuntimeConfig:
        return self.cfg

    async def mark_tested(self, role: str) -> None:
        self.tested.append(role)
        if role == "fallback":
            self.cfg.fallback.tested = True
        else:
            self.cfg.primary.tested = True

    async def preview_endpoint(
        self, role: str, draft: dict[str, object] | None
    ) -> tuple[object, bool]:
        _ = draft
        endpoint = self.cfg.fallback if role == "fallback" else self.cfg.primary
        return endpoint, self.cfg.allow_insecure_url

    async def persist_tested(self, role: str, endpoint: object) -> None:
        _ = endpoint
        await self.mark_tested(role)


def _endpoint(model: str, *, enabled: bool = True) -> EndpointConfig:
    return EndpointConfig(
        base_url="https://llm.test/v1",
        api_key="sk-test",
        model=model,
        enabled=enabled,
        tested=True,
        first_token_timeout=2,
        read_timeout=5,
    )


def _cfg(**kwargs: object) -> LlmRuntimeConfig:
    cfg = LlmRuntimeConfig(
        primary=_endpoint("primary-model"),
        fallback=_endpoint("fallback-model"),
        fail_threshold=1,
        open_seconds=30,
    )
    for key, value in kwargs.items():
        setattr(cfg, key, value)
    return cfg


def _gateway(
    handler: object, cfg: LlmRuntimeConfig | None = None
) -> LlmGateway:
    store = _FakeStore(cfg or _cfg())
    return LlmGateway(
        store,  # type: ignore[arg-type]
        MemoryCircuitBreaker(),
        None,
        transport=mock_transport(handler),  # type: ignore[arg-type]
    )


def test_crypto_roundtrip_and_mask() -> None:
    token = crypto.encrypt_secret("secret-key-for-test", "sk-live-1234")
    assert crypto.decrypt_secret("secret-key-for-test", token) == "sk-live-1234"
    assert crypto.mask_secret("sk-live-1234") == "****1234"


async def test_ssrf_blocks_metadata_and_http() -> None:
    with pytest.raises(exceptions.BizException, match="https"):
        await ssrf.validate_base_url("http://8.8.8.8/v1", allow_insecure=False)
    with pytest.raises(exceptions.BizException, match="元数据"):
        await ssrf.validate_base_url(
            "https://169.254.169.254/v1", allow_insecure=True
        )
    with pytest.raises(exceptions.BizException, match="回环"):
        await ssrf.validate_base_url(
            "https://127.0.0.1/v1", allow_insecure=False
        )
    await ssrf.validate_base_url("https://127.0.0.1/v1", allow_insecure=True)


def test_error_classification() -> None:
    assert errors.classify_http(429, "").kind == "rate_limit"
    assert errors.classify_http(401, "").kind == "auth"
    assert errors.classify_http(402, "quota").kind == "quota"
    assert errors.classify_http(500, "").kind == "server_5xx"
    assert errors.classify_http(400, "context too long").kind == "too_long"
    timeout = APITimeoutError(
        request=httpx2.Request("POST", "https://llm.test")
    )
    assert errors.classify_exception(timeout).kind == "timeout"
    assert errors.empty_response().retryable is True


async def test_memory_circuit_opens_and_half_opens() -> None:
    breaker = MemoryCircuitBreaker()
    await breaker.record_failure(1)
    assert await breaker.state(30) == "open"
    breaker._opened_at = time.time() - 31
    assert await breaker.state(30) == "half_open"
    await breaker.record_success()
    assert await breaker.state(30) == "closed"


async def test_stream_success_and_reasoning() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        assert request.url.path.endswith("/chat/completions")
        body = json_body(request)
        assert body["model"] == "primary-model"
        assert body.get("stream_options") == {"include_usage": True}
        return httpx2.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text=sse_ok("你好", reasoning="先想一步"),
        )

    gateway = _gateway(handler)
    result = await gateway.chat(messages=[{"role": "user", "content": "hi"}])
    assert result.content == "你好"
    assert result.reasoning_content == "先想一步"
    assert result.role == "primary"
    assert result.prompt_tokens == 3


async def test_failover_on_server_error() -> None:
    seen: list[str] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        model = str(json_body(request).get("model") or "")
        seen.append(model)
        if model == "primary-model":
            return httpx2.Response(500, json={"error": {"message": "boom"}})
        return httpx2.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text=sse_ok("备用回复"),
        )

    gateway = _gateway(handler)
    result = await gateway.chat(messages=[{"role": "user", "content": "hi"}])
    assert result.content == "备用回复"
    assert result.role == "fallback"
    assert seen == ["primary-model", "fallback-model"]


async def test_auth_error_does_not_switch() -> None:
    seen: list[str] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(str(json_body(request).get("model") or ""))
        return httpx2.Response(401, json={"error": {"message": "bad key"}})

    gateway = _gateway(handler)
    with pytest.raises(exceptions.BizException, match="鉴权"):
        await gateway.chat(messages=[{"role": "user", "content": "hi"}])
    assert seen == ["primary-model"]


async def test_no_switch_after_first_token() -> None:
    calls = {"n": 0}

    async def stream() -> AsyncIterator[bytes]:
        yield sse_chunk(content="半句").encode("utf-8")
        raise httpx2.ReadError("cut")

    def handler(unused_request: httpx2.Request) -> httpx2.Response:
        calls["n"] += 1
        return httpx2.Response(
            200,
            headers={"content-type": "text/event-stream"},
            content=stream(),
        )

    gateway = _gateway(handler)
    with pytest.raises(exceptions.BizException):
        async for _event in gateway.stream(
            messages=[{"role": "user", "content": "hi"}]
        ):
            pass
    assert calls["n"] == 1


async def test_circuit_open_skips_primary() -> None:
    seen: list[str] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        model = str(json_body(request).get("model") or "")
        seen.append(model)
        if model == "primary-model":
            return httpx2.Response(500, json={"error": {"message": "boom"}})
        return httpx2.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text=sse_ok("ok"),
        )

    gateway = _gateway(handler)
    await gateway.chat(messages=[{"role": "user", "content": "hi"}])
    seen.clear()
    result = await gateway.chat(messages=[{"role": "user", "content": "again"}])
    assert result.role == "fallback"
    assert seen == ["fallback-model"]


async def test_disconnect_stops_upstream() -> None:
    def handler(unused_request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text=sse_ok("hello"),
        )

    gateway = _gateway(handler)

    async def disconnected() -> bool:
        return True

    with pytest.raises(exceptions.BizException, match="断开"):
        async for _event in gateway.stream(
            messages=[{"role": "user", "content": "hi"}],
            is_disconnected=disconnected,
        ):
            pass


async def test_empty_response_is_classified() -> None:
    def handler(unused_request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text="data: [DONE]\n\n",
        )

    gateway = _gateway(handler)
    with pytest.raises(exceptions.BizException, match="为空"):
        await gateway.chat(messages=[{"role": "user", "content": "hi"}])


def test_sdk_error_types_are_classified() -> None:
    request = httpx2.Request("POST", "https://llm.test")
    rate = RateLimitError(
        "slow",
        response=httpx2.Response(429, request=request),
        body=None,
    )
    auth = AuthenticationError(
        "no",
        response=httpx2.Response(401, request=request),
        body=None,
    )
    status = APIStatusError(
        "err",
        response=httpx2.Response(503, request=request),
        body=None,
    )
    assert errors.classify_exception(rate).kind == "rate_limit"
    assert errors.classify_exception(auth).kind == "auth"
    assert errors.classify_exception(status).kind == "server_5xx"


async def test_first_token_timeout() -> None:
    async def slow() -> AsyncIterator[bytes]:
        await asyncio.sleep(1)
        yield sse_ok("late").encode("utf-8")

    def handler(unused_request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            200,
            headers={"content-type": "text/event-stream"},
            content=slow(),
        )

    cfg = _cfg()
    cfg.primary.first_token_timeout = 0.05
    cfg.fallback.enabled = False
    gateway = _gateway(handler, cfg)
    with pytest.raises(exceptions.BizException, match="超时"):
        await gateway.chat(messages=[{"role": "user", "content": "hi"}])
