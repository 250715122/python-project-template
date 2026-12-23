"""大模型测试用的模拟 OpenAI 兼容网关。"""

from collections.abc import Callable
import json

import httpx2


def sse_chunk(
    content: str = "",
    reasoning: str = "",
    *,
    usage: dict[str, int] | None = None,
) -> str:
    """构造一条流式增量。"""
    delta: dict[str, str] = {}
    if content:
        delta["content"] = content
    if reasoning:
        delta["reasoning_content"] = reasoning
    payload: dict[str, object] = {
        "id": "chatcmpl-test",
        "object": "chat.completion.chunk",
        "created": 1,
        "model": "mock",
        "choices": [
            {
                "index": 0,
                "delta": delta,
                "finish_reason": None,
            }
        ],
    }
    if usage is not None:
        payload["usage"] = usage
        payload["choices"] = [
            {"index": 0, "delta": {}, "finish_reason": "stop"}
        ]
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


def sse_ok(text: str, reasoning: str = "") -> str:
    """一次成功流式回复。"""
    body = sse_chunk(content=text, reasoning=reasoning)
    body += sse_chunk(
        usage={"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 5}
    )
    body += "data: [DONE]\n\n"
    return body


def mock_transport(
    handler: Callable[[httpx2.Request], httpx2.Response],
) -> httpx2.MockTransport:
    """包装同步处理函数。"""
    return httpx2.MockTransport(handler)


def json_body(request: httpx2.Request) -> dict[str, object]:
    """解析请求 JSON。"""
    raw = request.content.decode("utf-8") or "{}"
    data = json.loads(raw)
    if not isinstance(data, dict):
        return {}
    return data
