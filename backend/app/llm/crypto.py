"""大模型 API Key 的 Fernet 加解密。"""

import base64
import hashlib

from cryptography.fernet import Fernet
from cryptography.fernet import InvalidToken

from app.core import exceptions


def _fernet(secret: str) -> Fernet:
    digest = hashlib.sha256(secret.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_secret(secret: str, plain: str) -> str:
    """加密明文密钥。

    Args:
        secret: ``APP_SECRET_KEY``。
        plain: 明文 API Key。

    Returns:
        Fernet 密文。
    """
    return _fernet(secret).encrypt(plain.encode("utf-8")).decode("ascii")


def decrypt_secret(secret: str, token: str) -> str:
    """解密 API Key。

    Args:
        secret: ``APP_SECRET_KEY``。
        token: Fernet 密文。

    Returns:
        明文 API Key。

    Raises:
        BizException: 密文无法解密。
    """
    try:
        return _fernet(secret).decrypt(token.encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError) as exc:
        raise exceptions.BizException(
            exceptions.ErrorCode.INTERNAL_ERROR,
            "大模型密钥无法解密，请检查 APP_SECRET_KEY",
            http_status=500,
        ) from exc


_MASK_KEEP = 4


def mask_secret(plain: str) -> str:
    """后台展示用的掩码，只保留末尾 4 位。"""
    if not plain:
        return ""
    if len(plain) <= _MASK_KEEP:
        return "****"
    return f"****{plain[-_MASK_KEEP:]}"
