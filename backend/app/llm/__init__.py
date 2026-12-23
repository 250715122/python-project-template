"""大模型适配层：通道、别名路由、降级与调用日志。

业务代码通过应用状态中的 ``llm_gateway`` 调用，不直接依赖厂商 SDK。
"""

from app.llm.gateway import LlmGateway

__all__ = ["LlmGateway"]
