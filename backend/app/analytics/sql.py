"""只读 SQL 守卫：只放行单条参数化查询。

写语句、DDL、多语句和锁查询一律拒绝。调用方必须把值放进绑定参数，
不得把用户输入拼进 SQL 文本。
"""

import re

from app.core import exceptions

_BLOCK_COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)
_LINE_COMMENT = re.compile(r"--[^\n]*")
_START = re.compile(r"^(WITH|SELECT)\b", re.IGNORECASE)
_FORBIDDEN = re.compile(
    r"\b("
    r"INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|TRUNCATE|REPLACE|"
    r"GRANT|REVOKE|LOAD|CALL|HANDLER|LOCK|UNLOCK|MERGE|UPSERT|"
    r"OUTFILE|DUMPFILE|INTO|SET|EXECUTE|PREPARE|DEALLOCATE|"
    r"ANALYZE|OPTIMIZE|REPAIR|FLUSH|KILL|SHUTDOWN|SHOW"
    r")\b",
    re.IGNORECASE,
)
_FOR_UPDATE = re.compile(r"\bFOR\s+UPDATE\b", re.IGNORECASE)
_SHARE_LOCK = re.compile(r"\bLOCK\s+IN\s+SHARE\s+MODE\b", re.IGNORECASE)


def _strip_comments(sql: str) -> str:
    without_block = _BLOCK_COMMENT.sub(" ", sql)
    return _LINE_COMMENT.sub(" ", without_block)


def ensure_readonly(sql: str) -> str:
    """校验并返回可执行的只读 SQL。

    Args:
        sql: 原始 SQL 文本，允许首尾空白和末尾一个分号。

    Returns:
        去掉注释与末尾分号后的 SQL。

    Raises:
        exceptions.BizException: 不是单条 SELECT / WITH 查询。
    """
    cleaned = _strip_comments(sql).strip()
    if cleaned.endswith(";"):
        cleaned = cleaned[:-1].rstrip()
    if not cleaned:
        raise exceptions.BizException(
            exceptions.ErrorCode.ANALYTICS_READONLY,
            "只读数据源只接受查询语句",
        )
    if ";" in cleaned:
        raise exceptions.BizException(
            exceptions.ErrorCode.ANALYTICS_READONLY,
            "只读数据源不接受多条语句",
        )
    if _START.match(cleaned) is None:
        raise exceptions.BizException(
            exceptions.ErrorCode.ANALYTICS_READONLY,
            "只读数据源只接受 SELECT 或 WITH 查询",
        )
    if (
        _FORBIDDEN.search(cleaned) is not None
        or _FOR_UPDATE.search(cleaned) is not None
        or _SHARE_LOCK.search(cleaned) is not None
    ):
        raise exceptions.BizException(
            exceptions.ErrorCode.ANALYTICS_READONLY,
            "只读数据源拒绝写语句或锁查询",
        )
    return cleaned
