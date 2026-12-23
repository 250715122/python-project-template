"""操作审计装饰器：``@audit("模块", "操作")``。"""

from collections.abc import Callable
from collections.abc import Coroutine
import functools
import inspect
import time
from typing import Any
from typing import ParamSpec
from typing import TypeVar

from fastapi import Request
from pydantic import BaseModel

from app.audit import runtime
from app.core import exceptions

P = ParamSpec("P")
R = TypeVar("R")


def audit(
    module: str, action: str
) -> Callable[
    [Callable[P, Coroutine[Any, Any, R]]],
    Callable[P, Coroutine[Any, Any, R]],
]:
    """标记需要记入操作日志的接口。

    Args:
        module: 模块名。
        action: 操作类型。

    Returns:
        装饰器。被装饰函数必须是协程，且能从参数中找到 ``Request``。
    """

    def decorator(
        func: Callable[P, Coroutine[Any, Any, R]],
    ) -> Callable[P, Coroutine[Any, Any, R]]:
        @functools.wraps(func)
        async def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            request = _find_request(args, kwargs)
            params = _collect_params(kwargs)
            started = time.perf_counter()
            success = True
            error_msg = ""
            try:
                return await func(*args, **kwargs)
            except exceptions.BizException as exc:
                success = False
                error_msg = exc.msg
                raise
            except Exception as exc:
                success = False
                error_msg = type(exc).__name__
                raise
            finally:
                if request is not None:
                    elapsed = int((time.perf_counter() - started) * 1000)
                    runtime.record_operation(
                        request,
                        module=module,
                        action=action,
                        params=params,
                        success=success,
                        error_msg=error_msg,
                        duration_ms=elapsed,
                    )

        wrapper.__signature__ = inspect.signature(func)  # type: ignore[attr-defined]
        return wrapper

    return decorator


def _find_request(
    args: tuple[Any, ...], kwargs: dict[str, Any]
) -> Request | None:
    for value in (*args, *kwargs.values()):
        if isinstance(value, Request):
            return value
    return None


def _collect_params(kwargs: dict[str, Any]) -> dict[str, Any]:
    params: dict[str, Any] = {}
    for key, value in kwargs.items():
        if isinstance(value, BaseModel):
            params[key] = value.model_dump()
        elif isinstance(value, (str, int, float, bool)) or value is None:
            params[key] = value
    return params
