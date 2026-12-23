"""大模型接口地址校验，防止 SSRF。"""

import asyncio
import ipaddress
from urllib.parse import urlparse

from app.core import exceptions

_METADATA_HOSTS = frozenset(
    {
        "169.254.169.254",
        "metadata.google.internal",
        "metadata.goog",
    }
)


async def validate_base_url(url: str, *, allow_insecure: bool) -> None:
    """校验 OpenAI 兼容接口地址。

    Args:
        url: 待校验地址。
        allow_insecure: 是否允许 http 与回环地址。

    Raises:
        BizException: 地址不合法或解析到危险地址。
    """
    parsed = urlparse(url.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise exceptions.BizException(
            exceptions.ErrorCode.VALIDATION_ERROR,
            "接口地址必须是 http 或 https",
        )
    if parsed.scheme != "https" and not allow_insecure:
        raise exceptions.BizException(
            exceptions.ErrorCode.VALIDATION_ERROR,
            "默认只允许 https，开发联调请打开允许不安全地址",
        )
    host = parsed.hostname.lower()
    if host in _METADATA_HOSTS:
        raise exceptions.BizException(
            exceptions.ErrorCode.VALIDATION_ERROR,
            "禁止访问云元数据地址",
        )
    try:
        literal = ipaddress.ip_address(host)
        _check_ip(literal, allow_insecure=allow_insecure)
        return
    except ValueError:
        pass
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, None)
    except OSError as exc:
        raise exceptions.BizException(
            exceptions.ErrorCode.VALIDATION_ERROR,
            "接口地址无法解析",
        ) from exc
    for info in infos:
        address = info[4][0]
        _check_ip(ipaddress.ip_address(address), allow_insecure=allow_insecure)


def _check_ip(
    address: ipaddress.IPv4Address | ipaddress.IPv6Address,
    *,
    allow_insecure: bool,
) -> None:
    if address.is_link_local or address.is_multicast or address.is_unspecified:
        raise exceptions.BizException(
            exceptions.ErrorCode.VALIDATION_ERROR,
            "禁止访问链路本地或无效地址",
        )
    if str(address) in _METADATA_HOSTS:
        raise exceptions.BizException(
            exceptions.ErrorCode.VALIDATION_ERROR,
            "禁止访问云元数据地址",
        )
    if address.is_loopback and not allow_insecure:
        raise exceptions.BizException(
            exceptions.ErrorCode.VALIDATION_ERROR,
            "回环地址需要显式允许不安全地址",
        )
