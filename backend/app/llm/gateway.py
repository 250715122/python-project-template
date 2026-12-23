"""大模型统一入口：别名路由、主备切换、熔断与流式输出。"""

import asyncio
from collections.abc import AsyncIterator
from collections.abc import Awaitable
from collections.abc import Callable
from dataclasses import dataclass
import time
from typing import Any

import httpx2
from loguru import logger
from openai import AsyncOpenAI

from app.core import context
from app.core import exceptions
from app.llm import errors
from app.llm import ssrf
from app.llm.circuit import CircuitBreaker
from app.llm.config_store import LlmConfigStore
from app.llm.log_writer import CallLogEvent
from app.llm.log_writer import LlmLogWriter
from app.llm.types import EndpointConfig
from app.llm.types import LlmRuntimeConfig

DisconnectCheck = Callable[[], Awaitable[bool]]


@dataclass
class ChatResult:
    """非流式对话结果。"""

    content: str
    reasoning_content: str
    role: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    cached_tokens: int


class LlmGateway:
    """业务侧只通过它调用模型。"""

    def __init__(
        self,
        store: LlmConfigStore,
        circuit: CircuitBreaker,
        writer: LlmLogWriter | None,
        transport: httpx2.AsyncBaseTransport | None = None,
    ) -> None:
        """绑定配置、熔断与日志。

        Args:
            store: 配置存储。
            circuit: 熔断器。
            writer: 调用日志写入器，可空。
            transport: 测试用的 HTTP 传输层。
        """
        self._store = store
        self._circuit = circuit
        self._writer = writer
        self._transport = transport

    async def chat(
        self,
        *,
        messages: list[dict[str, str]],
        model: str = "chat-default",
        user_id: int | None = None,
        purpose: str = "chat",
    ) -> ChatResult:
        """非流式对话。

        Args:
            messages: 对话消息。
            model: 业务别名或具体路由目标。
            user_id: 当前用户，透传给网关并写入日志。
            purpose: 用途标记。

        Returns:
            完整回复与用量。
        """
        chunks: list[str] = []
        reasoning: list[str] = []
        result_role = ""
        result_model = ""
        usage = {"prompt": 0, "completion": 0, "cached": 0}
        async for event in self.stream(
            messages=messages,
            model=model,
            user_id=user_id,
            purpose=purpose,
        ):
            if event["type"] == "delta":
                chunks.append(str(event.get("content") or ""))
                extra = str(event.get("reasoning_content") or "")
                if extra:
                    reasoning.append(extra)
            elif event["type"] == "done":
                result_role = str(event.get("role") or "")
                result_model = str(event.get("model") or "")
                usage = {
                    "prompt": int(event.get("prompt_tokens") or 0),
                    "completion": int(event.get("completion_tokens") or 0),
                    "cached": int(event.get("cached_tokens") or 0),
                }
        return ChatResult(
            content="".join(chunks),
            reasoning_content="".join(reasoning),
            role=result_role,
            model=result_model,
            prompt_tokens=usage["prompt"],
            completion_tokens=usage["completion"],
            cached_tokens=usage["cached"],
        )

    async def stream(
        self,
        *,
        messages: list[dict[str, str]],
        model: str = "chat-default",
        user_id: int | None = None,
        purpose: str = "chat",
        is_disconnected: DisconnectCheck | None = None,
    ) -> AsyncIterator[dict[str, Any]]:
        """流式对话。已经输出文字后不再切换端点。

        Args:
            messages: 对话消息。
            model: 业务别名。
            user_id: 当前用户。
            purpose: 用途标记。
            is_disconnected: 客户端是否已断开。

        Yields:
            ``delta`` 或 ``done`` 事件。

        Raises:
            BizException: 没有可用端点，或全部尝试失败。
        """
        cfg = await self._store.load()
        order = await self._order(cfg, model)
        if not order:
            raise exceptions.BizException(
                exceptions.ErrorCode.LLM_ERROR,
                "没有可用的大模型端点",
                http_status=503,
            )
        started = time.perf_counter()
        emitted = False
        last_error = errors.ClassifiedError("error", "调用失败", False)
        attempts = 0
        prompt_text = _prompt_text(messages)
        for role, endpoint, model_name in order:
            attempts += 1
            try:
                async for event in self._stream_one(
                    endpoint,
                    model_name,
                    messages,
                    user_id,
                    is_disconnected,
                ):
                    if event["type"] == "delta" and (
                        event.get("content") or event.get("reasoning_content")
                    ):
                        emitted = True
                    if event["type"] == "done":
                        event["role"] = role
                        event["model"] = model_name
                        if role == "primary":
                            await self._circuit.record_success()
                        self._log(
                            user_id=user_id,
                            purpose=purpose,
                            alias=model,
                            role=role,
                            model_name=model_name,
                            attempts=attempts,
                            success=True,
                            error_kind="",
                            http_status=None,
                            first_token_ms=event.get("first_token_ms"),
                            started=started,
                            usage=event,
                            prompt_text=prompt_text,
                            response_text=str(event.get("content") or ""),
                            endpoint=endpoint,
                        )
                    yield event
                return
            except exceptions.BizException:
                raise
            except _CallFailed as exc:
                last_error = exc.error
                if role == "primary":
                    await self._circuit.record_failure(cfg.fail_threshold)
                logger.warning(
                    "大模型调用失败: role={} kind={}", role, last_error.kind
                )
                if emitted or not last_error.retryable:
                    break
                continue
        self._log(
            user_id=user_id,
            purpose=purpose,
            alias=model,
            role="",
            model_name="",
            attempts=attempts,
            success=False,
            error_kind=last_error.kind,
            http_status=last_error.http_status,
            first_token_ms=None,
            started=started,
            usage={},
            prompt_text=prompt_text,
            response_text="",
            endpoint=None,
        )
        raise exceptions.BizException(
            exceptions.ErrorCode.LLM_ERROR,
            last_error.message,
            http_status=502,
        )

    async def probe_enabled(self, cfg: LlmRuntimeConfig) -> None:
        """保存前探测已启用且配置完整的端点，失败则不覆盖当前配置。

        Args:
            cfg: 待保存的运行时配置。

        Raises:
            BizException: 探测失败。
        """
        targets: list[tuple[str, EndpointConfig]] = [("primary", cfg.primary)]
        if cfg.fallback.enabled:
            targets.append(("fallback", cfg.fallback))
        for role, endpoint in targets:
            if not (endpoint.base_url and endpoint.api_key and endpoint.model):
                continue
            await self._probe_one(endpoint, role)

    async def _probe_one(self, endpoint: EndpointConfig, role: str) -> None:
        messages = [{"role": "user", "content": "ping"}]
        try:
            async for event in self._stream_one(
                endpoint, endpoint.model, messages, None, None
            ):
                if event["type"] == "done":
                    break
        except _CallFailed as exc:
            label = "备用" if role == "fallback" else "主用"
            raise exceptions.BizException(
                exceptions.ErrorCode.LLM_ERROR,
                f"{label}测试连接失败：{exc.error.message}",
                http_status=502,
            ) from exc

    async def test_endpoint(
        self, role: str, draft: dict[str, Any] | None = None
    ) -> None:
        """对指定角色做一次最短对话，成功则标记 tested。

        Args:
            role: ``primary`` 或 ``fallback``。
            draft: 尚未保存的端点字段；为空则测当前已保存配置。

        Raises:
            BizException: 配置不完整或调用失败。
        """
        chosen = "fallback" if role == "fallback" else "primary"
        endpoint, allow_insecure = await self._store.preview_endpoint(
            chosen, draft
        )
        if not endpoint.base_url or not endpoint.api_key or not endpoint.model:
            raise exceptions.BizException(
                exceptions.ErrorCode.VALIDATION_ERROR,
                "端点配置不完整",
            )
        if endpoint.base_url:
            await ssrf.validate_base_url(
                endpoint.base_url, allow_insecure=allow_insecure
            )
        await self._probe_one(endpoint, chosen)
        await self._store.persist_tested(chosen, endpoint)

    async def status(self) -> dict[str, Any]:
        """当前模式、熔断与端点就绪状态。"""
        cfg = await self._store.load()
        snap = await self._circuit.snapshot(cfg.open_seconds)
        return {
            "mode": cfg.mode,
            "circuit": snap,
            "primary_ready": cfg.primary.usable(),
            "fallback_ready": cfg.fallback.usable() and cfg.fallback.tested,
            "primary_model": cfg.primary.model,
            "fallback_model": cfg.fallback.model,
        }

    async def _order(
        self, cfg: LlmRuntimeConfig, alias: str
    ) -> list[tuple[str, EndpointConfig, str]]:
        target = cfg.aliases.get(alias, alias)
        selected = _select_target(cfg, target)
        if selected is not None:
            return selected
        return await self._chain_order(cfg)

    async def _chain_order(
        self, cfg: LlmRuntimeConfig
    ) -> list[tuple[str, EndpointConfig, str]]:
        primary_ok = cfg.primary.usable()
        fallback_ok = cfg.fallback.usable() and cfg.fallback.tested
        if primary_ok and fallback_ok:
            state = await self._circuit.state(cfg.open_seconds)
            if state == "open":
                return [_item("fallback", cfg.fallback)]
            return [
                _item("primary", cfg.primary),
                _item("fallback", cfg.fallback),
            ]
        if primary_ok:
            return [_item("primary", cfg.primary)]
        if fallback_ok:
            return [_item("fallback", cfg.fallback)]
        return []

    async def _stream_one(
        self,
        endpoint: EndpointConfig,
        model_name: str,
        messages: list[dict[str, str]],
        user_id: int | None,
        is_disconnected: DisconnectCheck | None,
    ) -> AsyncIterator[dict[str, Any]]:
        http_client, sdk = self._open_client(endpoint)
        stream: Any = None
        try:
            stream = await sdk.chat.completions.create(
                **_create_kwargs(endpoint, model_name, messages, user_id)
            )
            async for event in _read_stream(stream, endpoint, is_disconnected):
                yield event
        except exceptions.BizException:
            raise
        except _CallFailed:
            raise
        except asyncio.CancelledError:
            if stream is not None:
                await stream.close()
            raise
        except Exception as exc:
            raise _CallFailed(errors.classify_exception(exc)) from exc
        finally:
            await sdk.close()
            await http_client.aclose()

    def _open_client(
        self, endpoint: EndpointConfig
    ) -> tuple[httpx2.AsyncClient, AsyncOpenAI]:
        timeout = httpx2.Timeout(
            endpoint.read_timeout,
            connect=endpoint.connect_timeout,
        )
        client_kwargs: dict[str, Any] = {"timeout": timeout}
        if self._transport is not None:
            client_kwargs["transport"] = self._transport
        http_client = httpx2.AsyncClient(**client_kwargs)
        sdk = AsyncOpenAI(
            api_key=endpoint.api_key,
            base_url=endpoint.base_url,
            http_client=http_client,
            max_retries=0,
        )
        return http_client, sdk

    def _log(
        self,
        *,
        user_id: int | None,
        purpose: str,
        alias: str,
        role: str,
        model_name: str,
        attempts: int,
        success: bool,
        error_kind: str,
        http_status: int | None,
        first_token_ms: object,
        started: float,
        usage: dict[str, Any],
        prompt_text: str,
        response_text: str,
        endpoint: EndpointConfig | None,
    ) -> None:
        if self._writer is None:
            return
        prompt_tokens = int(usage.get("prompt_tokens") or 0)
        completion_tokens = int(usage.get("completion_tokens") or 0)
        cached_tokens = int(usage.get("cached_tokens") or 0)
        cost = None
        if endpoint is not None:
            cost = (
                prompt_tokens * endpoint.input_price
                + completion_tokens * endpoint.output_price
                + cached_tokens * endpoint.cache_price
            ) / 1000
        first_ms = (
            int(first_token_ms) if isinstance(first_token_ms, int) else None
        )
        self._writer.enqueue(
            CallLogEvent(
                user_id=user_id,
                purpose=purpose,
                alias=alias,
                role=role,
                model=model_name,
                attempts=attempts,
                success=success,
                error_kind=error_kind,
                http_status=http_status,
                first_token_ms=first_ms,
                duration_ms=int((time.perf_counter() - started) * 1000),
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                cached_tokens=cached_tokens,
                cost=cost,
                prompt_text=prompt_text,
                response_text=response_text,
                request_id=context.get_request_id(),
            )
        )


def _item(
    role: str, endpoint: EndpointConfig, model: str | None = None
) -> tuple[str, EndpointConfig, str]:
    return (role, endpoint, model or endpoint.model)


def _select_target(
    cfg: LlmRuntimeConfig, target: str
) -> list[tuple[str, EndpointConfig, str]] | None:
    result: list[tuple[str, EndpointConfig, str]] | None
    if target not in {"chain", "primary", "fallback"}:
        result = (
            [_item("primary", cfg.primary, target)]
            if cfg.primary.usable()
            else []
        )
    elif target == "primary" or cfg.mode == "primary":
        result = [_item("primary", cfg.primary)] if cfg.primary.usable() else []
    elif target == "fallback" or cfg.mode == "fallback":
        ready = cfg.fallback.usable() and cfg.fallback.tested
        result = [_item("fallback", cfg.fallback)] if ready else []
    else:
        result = None
    return result


def _create_kwargs(
    endpoint: EndpointConfig,
    model_name: str,
    messages: list[dict[str, str]],
    user_id: int | None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "model": model_name,
        "messages": messages,
        "stream": True,
    }
    if user_id is not None:
        payload["user"] = str(user_id)
    extra = dict(endpoint.extra_body) if endpoint.extra_body else {}
    extra.setdefault("stream_options", {"include_usage": True})
    payload["extra_body"] = extra
    return payload


async def _read_stream(
    stream: Any,
    endpoint: EndpointConfig,
    is_disconnected: DisconnectCheck | None,
) -> AsyncIterator[dict[str, Any]]:
    started = time.perf_counter()
    first_token_ms: int | None = None
    content_parts: list[str] = []
    reasoning_parts: list[str] = []
    usage = {"prompt": 0, "completion": 0, "cached": 0}
    iterator = stream.__aiter__()
    while True:
        if is_disconnected is not None and await is_disconnected():
            await stream.close()
            raise exceptions.BizException(
                exceptions.ErrorCode.BAD_REQUEST,
                "客户端已断开",
            )
        chunk = await _next_chunk(
            iterator,
            first_token_ms is None,
            endpoint.first_token_timeout,
            started,
        )
        if chunk is None:
            break
        content, reasoning = _delta_text(chunk)
        if content or reasoning:
            if first_token_ms is None:
                first_token_ms = int((time.perf_counter() - started) * 1000)
            content_parts.append(content)
            reasoning_parts.append(reasoning)
            yield {
                "type": "delta",
                "content": content,
                "reasoning_content": reasoning,
            }
        if chunk.usage is not None:
            usage = _usage_of(chunk.usage)
    text = "".join(content_parts)
    reasoning_text = "".join(reasoning_parts)
    if not text and not reasoning_text:
        raise _CallFailed(errors.empty_response())
    yield {
        "type": "done",
        "content": text,
        "reasoning_content": reasoning_text,
        "first_token_ms": first_token_ms,
        "prompt_tokens": usage["prompt"],
        "completion_tokens": usage["completion"],
        "cached_tokens": usage["cached"],
    }


class _CallFailed(Exception):
    """单端点调用失败。"""

    def __init__(self, error: errors.ClassifiedError) -> None:
        super().__init__(error.message)
        self.error = error


async def _next_chunk(
    iterator: Any,
    waiting_first: bool,
    first_token_timeout: float,
    started: float,
) -> Any:
    """取下一块；等待首字时套上超时。"""
    try:
        if waiting_first:
            remaining = first_token_timeout - (time.perf_counter() - started)
            if remaining <= 0:
                raise TimeoutError
            return await asyncio.wait_for(
                iterator.__anext__(), timeout=remaining
            )
        return await iterator.__anext__()
    except StopAsyncIteration:
        return None
    except TimeoutError as exc:
        raise _CallFailed(
            errors.ClassifiedError("timeout", "等待首字超时", True)
        ) from exc


def _delta_text(chunk: Any) -> tuple[str, str]:
    delta = chunk.choices[0].delta if chunk.choices else None
    if delta is None:
        return "", ""
    content = delta.content or ""
    reasoning = str(getattr(delta, "reasoning_content", "") or "")
    return content, reasoning


def _prompt_text(messages: list[dict[str, str]]) -> str:
    parts = [
        str(item.get("content") or "")
        for item in messages
        if item.get("role") == "user"
    ]
    return "\n".join(parts)[:4000]


def _usage_of(usage: object) -> dict[str, int]:
    prompt = int(getattr(usage, "prompt_tokens", 0) or 0)
    completion = int(getattr(usage, "completion_tokens", 0) or 0)
    details = getattr(usage, "prompt_tokens_details", None)
    cached = int(getattr(details, "cached_tokens", 0) or 0) if details else 0
    return {"prompt": prompt, "completion": completion, "cached": cached}
