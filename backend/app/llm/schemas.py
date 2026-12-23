"""大模型接口的请求 / 响应模型。"""

from datetime import date
from datetime import datetime
from typing import Any

from pydantic import BaseModel
from pydantic import Field


class ChatMessage(BaseModel):
    """一条对话消息。"""

    role: str = Field(min_length=1, max_length=20)
    content: str = Field(min_length=1, max_length=20000)


class ChatRequest(BaseModel):
    """对话请求。"""

    messages: list[ChatMessage] = Field(min_length=1, max_length=50)
    model: str = "chat-default"
    purpose: str = "chat"


class ChatResponse(BaseModel):
    """非流式对话结果。"""

    content: str
    reasoning_content: str
    role: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    cached_tokens: int


class EndpointUpdate(BaseModel):
    """端点更新。密钥留空表示不改。"""

    base_url: str | None = None
    api_key: str | None = None
    model: str | None = None
    enabled: bool | None = None
    extra_body: dict[str, Any] | None = None
    connect_timeout: float | None = None
    first_token_timeout: float | None = None
    read_timeout: float | None = None
    input_price: float | None = None
    output_price: float | None = None
    cache_price: float | None = None


class LlmConfigUpdate(BaseModel):
    """后台保存大模型配置。"""

    mode: str | None = None
    fail_threshold: int | None = None
    open_seconds: int | None = None
    allow_insecure_url: bool | None = None
    aliases: dict[str, str] | None = None
    primary: EndpointUpdate | None = None
    fallback: EndpointUpdate | None = None


class TestRequest(BaseModel):
    """测试连接。可带上尚未保存的端点草稿。"""

    role: str = "primary"
    base_url: str | None = None
    api_key: str | None = None
    model: str | None = None
    allow_insecure_url: bool | None = None
    connect_timeout: float | None = None
    first_token_timeout: float | None = None
    read_timeout: float | None = None


class SecretOut(BaseModel):
    """管理员读取的端点密钥原文。"""

    role: str
    api_key: str


class CallLogOut(BaseModel):
    """调用日志列表项，不含原文。"""

    id: int
    created_at: datetime
    user_id: int | None
    purpose: str
    alias: str
    role: str
    model: str
    attempts: int
    success: bool
    error_kind: str
    http_status: int | None
    first_token_ms: int | None
    duration_ms: int
    prompt_tokens: int
    completion_tokens: int
    cached_tokens: int
    cost: float | None
    request_id: str

    model_config = {"from_attributes": True}


class CallLogDetail(CallLogOut):
    """调用日志详情，含提问与回复原文。"""

    prompt_text: str
    response_text: str


class UsageDailyOut(BaseModel):
    """大模型日用量汇总。"""

    id: int
    stat_date: date
    user_id: int
    model: str
    calls: int
    success_calls: int
    failure_calls: int
    prompt_tokens: int
    completion_tokens: int
    cached_tokens: int
    cost: float
    duration_ms_sum: int
    first_token_ms_sum: int
    first_token_count: int

    model_config = {"from_attributes": True}
