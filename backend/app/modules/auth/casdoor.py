"""Casdoor OIDC 客户端：发现、授权 URL、换 Token、校验 ID Token、用户信息。

全部 HTTP 使用 ``httpx.AsyncClient``。TLS 默认校验；配置了
``CASDOOR_CA_BUNDLE`` 时使用该证书。禁止 ``verify=False``。
"""

import base64
from dataclasses import dataclass
import json
from typing import Any
from typing import cast
from urllib.parse import urlencode

import httpx
from joserfc import jwt as jose_jwt
from joserfc.errors import BadSignatureError
from joserfc.errors import JoseError
from joserfc.jwk import KeySet
from joserfc.jwk import KeySetSerialization
from joserfc.jwt import JWTClaimsRegistry
from loguru import logger

from app.core import config as config_module
from app.core import exceptions

_HTTP_ERROR = 400
# 允许少量时钟偏差，避免 IdP 的 iat / nbf 略快于本机时误判。
_TOKEN_LEEWAY_SECONDS = 60
# ID Token 只用非对称算法，避免 HS256 与 JWKS 公钥混用。
_ID_TOKEN_ALGS = (
    "RS256",
    "RS384",
    "RS512",
    "ES256",
    "ES384",
    "ES512",
    "PS256",
    "PS384",
    "PS512",
)


@dataclass
class CasdoorMetadata:
    """OIDC 发现文档中用到的端点。"""

    issuer: str
    authorization_endpoint: str
    token_endpoint: str
    jwks_uri: str
    userinfo_endpoint: str
    end_session_endpoint: str | None


def _http_verify(settings: config_module.CasdoorSettings) -> str | bool:
    """TLS 校验参数：有私有 CA 则用其路径，否则用系统证书。"""
    bundle = settings.ca_bundle.strip()
    return bundle if bundle else True


def _normalize_jwt(token: str) -> str:
    """去掉空白与段尾填充，兼容严格的 base64url 校验。"""
    parts = [part.rstrip("=") for part in token.strip().split(".")]
    return ".".join(parts)


def _unverified_segment(token: str, index: int) -> dict[str, Any]:
    """只解析 JWT 某一段 JSON，不校验签名，也不记录令牌本身。"""
    try:
        segment = token.split(".")[index]
        padded = segment + "=" * (-len(segment) % 4)
        data = json.loads(base64.urlsafe_b64decode(padded))
    except (IndexError, ValueError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _jose_detail(exc: BaseException) -> str:
    """取出 JoseError 的 error / description，便于排查且不含令牌。"""
    error = str(getattr(exc, "error", "") or "")
    description = str(getattr(exc, "description", "") or "")
    parts = [type(exc).__name__]
    if error:
        parts.append(error)
    if description and description != error:
        parts.append(description[:160])
    elif not error:
        text = str(exc).strip()
        if text:
            parts.append(text[:160])
    return " ".join(parts)


def _coerce_numeric_times(claims: dict[str, Any]) -> None:
    """把字符串形式的 exp / nbf / iat 转成数字，兼容非标准编码。"""
    for name in ("exp", "nbf", "iat"):
        value = claims.get(name)
        if isinstance(value, str):
            try:
                claims[name] = float(value) if "." in value else int(value)
            except ValueError:
                continue


def _decode_id_token(id_token: str, jwks: dict[str, Any]) -> dict[str, Any]:
    """用 JWKS 校验签名并检查时间声明。"""
    key_set = KeySet.import_key_set(cast(KeySetSerialization, jwks))
    decoded = jose_jwt.decode(
        id_token, key_set, algorithms=list(_ID_TOKEN_ALGS)
    )
    claims = dict(decoded.claims)
    _coerce_numeric_times(claims)
    JWTClaimsRegistry(leeway=_TOKEN_LEEWAY_SECONDS).validate(claims)
    return claims


def _client(
    settings: config_module.CasdoorSettings,
    transport: httpx.AsyncBaseTransport | None = None,
) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        timeout=10.0,
        verify=_http_verify(settings),
        follow_redirects=False,
        transport=transport,
    )


class CasdoorClient:
    """对某一套 Casdoor 的异步访问。发现文档与 JWKS 缓存在实例上。"""

    def __init__(
        self,
        settings: config_module.CasdoorSettings,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        """保存配置。

        Args:
            settings: Casdoor 配置。
            transport: 测试可注入 ``httpx.MockTransport``。
        """
        self._settings = settings
        self._transport = transport
        self._meta: CasdoorMetadata | None = None
        self._jwks: dict[str, Any] | None = None

    def _base(self) -> str:
        return self._settings.endpoint.rstrip("/")

    async def metadata(self) -> CasdoorMetadata:
        """拉取并缓存发现文档；失败时回退到 Casdoor 常用路径。"""
        if self._meta is not None:
            return self._meta
        url = f"{self._base()}/.well-known/openid-configuration"
        try:
            async with _client(self._settings, self._transport) as client:
                resp = await client.get(url)
                resp.raise_for_status()
                data = resp.json()
            self._meta = CasdoorMetadata(
                issuer=str(data.get("issuer") or self._base()),
                authorization_endpoint=str(
                    data.get("authorization_endpoint")
                    or f"{self._base()}/login/oauth/authorize"
                ),
                token_endpoint=str(
                    data.get("token_endpoint")
                    or f"{self._base()}/api/login/oauth/access_token"
                ),
                jwks_uri=str(
                    data.get("jwks_uri") or f"{self._base()}/.well-known/jwks"
                ),
                userinfo_endpoint=str(
                    data.get("userinfo_endpoint")
                    or f"{self._base()}/api/userinfo"
                ),
                end_session_endpoint=(
                    str(data["end_session_endpoint"])
                    if data.get("end_session_endpoint")
                    else f"{self._base()}/api/logout"
                ),
            )
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            logger.warning(
                "Casdoor 发现文档失败，使用默认路径: error={}",
                type(exc).__name__,
            )
            self._meta = CasdoorMetadata(
                issuer=self._base(),
                authorization_endpoint=f"{self._base()}/login/oauth/authorize",
                token_endpoint=f"{self._base()}/api/login/oauth/access_token",
                jwks_uri=f"{self._base()}/.well-known/jwks",
                userinfo_endpoint=f"{self._base()}/api/userinfo",
                end_session_endpoint=f"{self._base()}/api/logout",
            )
        return self._meta

    async def authorization_url(
        self,
        *,
        redirect_uri: str,
        state: str,
        nonce: str,
        code_challenge: str,
    ) -> str:
        """构造授权跳转地址。"""
        meta = await self.metadata()
        query = urlencode(
            {
                "client_id": self._settings.client_id,
                "response_type": "code",
                "redirect_uri": redirect_uri,
                "scope": self._settings.scopes,
                "state": state,
                "nonce": nonce,
                "code_challenge": code_challenge,
                "code_challenge_method": "S256",
            }
        )
        return f"{meta.authorization_endpoint}?{query}"

    async def exchange_code(
        self, *, code: str, redirect_uri: str, code_verifier: str
    ) -> dict[str, Any]:
        """用授权码换 Token。"""
        meta = await self.metadata()
        payload = {
            "grant_type": "authorization_code",
            "client_id": self._settings.client_id,
            "client_secret": self._settings.client_secret.get_secret_value(),
            "code": code,
            "redirect_uri": redirect_uri,
            "code_verifier": code_verifier,
        }
        async with _client(self._settings, self._transport) as client:
            resp = await client.post(meta.token_endpoint, data=payload)
        if resp.status_code >= _HTTP_ERROR:
            raise exceptions.BizException(
                exceptions.ErrorCode.UNAUTHORIZED,
                "Casdoor 换取令牌失败",
                http_status=401,
            )
        data = resp.json()
        if not isinstance(data, dict):
            raise exceptions.BizException(
                exceptions.ErrorCode.UNAUTHORIZED,
                "Casdoor 未返回 ID Token",
                http_status=401,
            )
        id_token = data.get("id_token")
        if not isinstance(id_token, str) or not id_token.strip():
            raise exceptions.BizException(
                exceptions.ErrorCode.UNAUTHORIZED,
                "Casdoor 未返回 ID Token",
                http_status=401,
            )
        return data

    async def _load_jwks(self) -> dict[str, Any]:
        if self._jwks is not None:
            return self._jwks
        meta = await self.metadata()
        async with _client(self._settings, self._transport) as client:
            resp = await client.get(meta.jwks_uri)
            resp.raise_for_status()
            data = resp.json()
        if not isinstance(data, dict):
            raise exceptions.BizException(
                exceptions.ErrorCode.UNAUTHORIZED,
                "无法获取 Casdoor 公钥",
                http_status=401,
            )
        self._jwks = data
        return data

    async def verify_id_token(
        self, id_token: str, *, nonce: str
    ) -> dict[str, Any]:
        """校验 ID Token 签名、受众、颁发者、过期与 nonce。"""
        meta = await self.metadata()
        token = _normalize_jwt(id_token)
        header = _unverified_segment(token, 0)
        payload = _unverified_segment(token, 1)
        claims: dict[str, Any] | None = None
        last_error: Exception | None = None
        jwks: dict[str, Any] = {}
        for refresh in (False, True):
            if refresh:
                # 签名失败或 kid 对不上时刷新 JWKS，避免证书轮换后仍用旧钥。
                if not isinstance(last_error, (BadSignatureError, ValueError)):
                    break
                self._jwks = None
            jwks = await self._load_jwks()
            try:
                claims = _decode_id_token(token, jwks)
                last_error = None
                break
            except (JoseError, ValueError) as exc:
                last_error = exc
                self._log_verify_failure(token, header, payload, jwks, exc)
        if claims is None:
            raise exceptions.BizException(
                exceptions.ErrorCode.UNAUTHORIZED,
                "ID Token 校验失败",
                http_status=401,
            ) from last_error
        if claims.get("nonce") != nonce:
            raise exceptions.BizException(
                exceptions.ErrorCode.UNAUTHORIZED,
                "ID Token nonce 不匹配",
                http_status=401,
            )
        aud = claims.get("aud")
        allowed = {aud} if isinstance(aud, str) else set(aud or [])
        if self._settings.client_id not in allowed:
            raise exceptions.BizException(
                exceptions.ErrorCode.UNAUTHORIZED,
                "ID Token 受众不匹配",
                http_status=401,
            )
        iss = str(claims.get("iss") or "")
        if iss.rstrip("/") != meta.issuer.rstrip("/"):
            raise exceptions.BizException(
                exceptions.ErrorCode.UNAUTHORIZED,
                "ID Token 颁发者不匹配",
                http_status=401,
            )
        return claims

    def _log_verify_failure(
        self,
        id_token: str,
        header: dict[str, Any],
        payload: dict[str, Any],
        jwks: dict[str, Any],
        exc: BaseException,
    ) -> None:
        """记录校验失败原因，不含令牌与用户标识。"""
        keys = jwks.get("keys")
        kids: list[str] = []
        if isinstance(keys, list):
            kids = [
                str(item.get("kid") or "")
                for item in keys
                if isinstance(item, dict)
            ]
        logger.warning(
            "ID Token 校验失败: detail={} alg={} kid={} jwks_kids={} "
            "segments={} length={} iat_type={} nbf_type={} exp_type={}",
            _jose_detail(exc),
            header.get("alg"),
            header.get("kid"),
            ",".join(kids),
            id_token.count(".") + 1,
            len(id_token),
            type(payload.get("iat")).__name__,
            type(payload.get("nbf")).__name__,
            type(payload.get("exp")).__name__,
        )

    async def userinfo(self, access_token: str) -> dict[str, Any]:
        """用 Access Token 拉取用户信息。"""
        meta = await self.metadata()
        async with _client(self._settings, self._transport) as client:
            resp = await client.get(
                meta.userinfo_endpoint,
                headers={"Authorization": f"Bearer {access_token}"},
            )
        if resp.status_code >= _HTTP_ERROR:
            raise exceptions.BizException(
                exceptions.ErrorCode.UNAUTHORIZED,
                "获取 Casdoor 用户信息失败",
                http_status=401,
            )
        data = resp.json()
        if not isinstance(data, dict):
            raise exceptions.BizException(
                exceptions.ErrorCode.UNAUTHORIZED,
                "Casdoor 用户信息格式错误",
                http_status=401,
            )
        return data

    async def logout_url(
        self, post_logout_redirect: str, id_token_hint: str = ""
    ) -> str | None:
        """Casdoor 登出地址；无登出端点则返回 ``None``。

        Casdoor 认 ``post_logout_redirect_uri``，且该地址必须在应用白名单内。
        """
        meta = await self.metadata()
        if not meta.end_session_endpoint:
            return None
        params: dict[str, str] = {
            "post_logout_redirect_uri": post_logout_redirect,
            "state": "logout",
        }
        if id_token_hint:
            params["id_token_hint"] = id_token_hint
        return f"{meta.end_session_endpoint}?" + urlencode(params)

    async def probe(self) -> None:
        """就绪探测：能拉到发现文档或默认路径可访问。"""
        await self.metadata()
        meta = self._meta
        assert meta is not None  # noqa: S101
        async with _client(self._settings, self._transport) as client:
            resp = await client.get(meta.jwks_uri)
            resp.raise_for_status()
