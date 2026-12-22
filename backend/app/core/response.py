"""统一响应结构：``{code, msg, data, request_id}``。"""

from pydantic import BaseModel
from pydantic import Field

from app.core import context

SUCCESS_CODE = 0


class Resp[T](BaseModel):
    """所有接口的统一返回体。

    Attributes:
        code: 0 表示成功，其余见 ``app.core.exceptions.ErrorCode``。
        msg: 面向用户的提示。
        data: 业务数据。
        request_id: 本次请求的追踪 ID，便于排查日志。
    """

    code: int = SUCCESS_CODE
    msg: str = "ok"
    data: T | None = None
    request_id: str = Field(default_factory=context.get_request_id)


def ok[T](data: T | None = None, msg: str = "ok") -> Resp[T]:
    """构造成功响应。"""
    return Resp[T](code=SUCCESS_CODE, msg=msg, data=data)
