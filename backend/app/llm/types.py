"""大模型运行时配置结构。"""

from dataclasses import dataclass
from dataclasses import field
from typing import Any
from typing import Literal

SwitchMode = Literal["auto", "primary", "fallback"]


@dataclass
class EndpointConfig:
    """单个调用端点。

    Attributes:
        base_url: OpenAI 兼容地址。
        api_key: 明文密钥，只在内存中使用。
        model: 模型名。
        enabled: 是否启用。
        tested: 是否已通过测试连接。
        extra_body: 透传给网关的额外字段。
        connect_timeout: 连接超时秒。
        first_token_timeout: 首字超时秒。
        read_timeout: 读超时秒。
        input_price: 每千输入 Token 单价。
        output_price: 每千输出 Token 单价。
        cache_price: 每千缓存 Token 单价。
    """

    base_url: str = ""
    api_key: str = ""
    model: str = ""
    enabled: bool = True
    tested: bool = False
    extra_body: dict[str, Any] = field(default_factory=dict)
    connect_timeout: float = 10.0
    first_token_timeout: float = 30.0
    read_timeout: float = 60.0
    input_price: float = 0.0
    output_price: float = 0.0
    cache_price: float = 0.0

    def usable(self) -> bool:
        """地址、密钥、模型都具备才可调用。"""
        return bool(
            self.enabled and self.base_url and self.api_key and self.model
        )


@dataclass
class LlmRuntimeConfig:
    """一份完整的运行时配置。"""

    primary: EndpointConfig
    fallback: EndpointConfig
    mode: SwitchMode = "auto"
    fail_threshold: int = 3
    open_seconds: int = 300
    allow_insecure_url: bool = False
    aliases: dict[str, str] = field(
        default_factory=lambda: {"chat-default": "chain"}
    )
