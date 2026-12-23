"""大模型对话与管理接口。"""

from collections.abc import AsyncIterator
from datetime import date
import json

from fastapi import APIRouter
from fastapi import Request
from fastapi.responses import StreamingResponse
from sqlalchemy import func
from sqlalchemy import select

from app.audit.decorate import audit
from app.core import exceptions
from app.core import response
from app.db.session import DbSession
from app.deps.auth import AdminUser
from app.deps.auth import CsrfProtect
from app.deps.auth import CurrentUser
from app.deps.pagination import Page
from app.deps.pagination import Pagination
from app.llm.config_store import LlmConfigStore
from app.llm.gateway import LlmGateway
from app.llm.models import LlmCallLog
from app.llm.models import LlmUsageDaily
from app.llm.schemas import CallLogDetail
from app.llm.schemas import CallLogOut
from app.llm.schemas import ChatRequest
from app.llm.schemas import ChatResponse
from app.llm.schemas import LlmConfigUpdate
from app.llm.schemas import SecretOut
from app.llm.schemas import TestRequest
from app.llm.schemas import UsageDailyOut

router = APIRouter(prefix="/api/llm", tags=["llm"])


def _gateway(request: Request) -> LlmGateway:
    gateway = getattr(request.app.state, "llm_gateway", None)
    if not isinstance(gateway, LlmGateway):
        raise exceptions.BizException(
            exceptions.ErrorCode.SERVICE_UNAVAILABLE,
            "大模型能力未启用",
            http_status=503,
        )
    return gateway


def _store(request: Request) -> LlmConfigStore:
    store = getattr(request.app.state, "llm_store", None)
    if not isinstance(store, LlmConfigStore):
        raise exceptions.BizException(
            exceptions.ErrorCode.SERVICE_UNAVAILABLE,
            "大模型能力未启用",
            http_status=503,
        )
    return store


@router.post("/chat", response_model=response.Resp[ChatResponse])
async def chat(
    payload: ChatRequest,
    request: Request,
    user: CurrentUser,
    _csrf: CsrfProtect,
) -> response.Resp[ChatResponse]:
    """非流式对话。"""
    result = await _gateway(request).chat(
        messages=[item.model_dump() for item in payload.messages],
        model=payload.model,
        user_id=user.id,
        purpose=payload.purpose,
    )
    return response.ok(
        ChatResponse(
            content=result.content,
            reasoning_content=result.reasoning_content,
            role=result.role,
            model=result.model,
            prompt_tokens=result.prompt_tokens,
            completion_tokens=result.completion_tokens,
            cached_tokens=result.cached_tokens,
        )
    )


@router.post("/chat/stream")
async def chat_stream(
    payload: ChatRequest,
    request: Request,
    user: CurrentUser,
    _csrf: CsrfProtect,
) -> StreamingResponse:
    """SSE 流式对话。"""
    gateway = _gateway(request)

    async def events() -> AsyncIterator[str]:
        try:
            async for event in gateway.stream(
                messages=[item.model_dump() for item in payload.messages],
                model=payload.model,
                user_id=user.id,
                purpose=payload.purpose,
                is_disconnected=request.is_disconnected,
            ):
                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
            yield "data: [DONE]\n\n"
        except exceptions.BizException as exc:
            body = {"type": "error", "message": exc.msg}
            yield f"data: {json.dumps(body, ensure_ascii=False)}\n\n"

    return StreamingResponse(events(), media_type="text/event-stream")


@router.get("/status", response_model=response.Resp[dict[str, object]])
async def llm_status(
    request: Request, unused_user: CurrentUser
) -> response.Resp[dict[str, object]]:
    """当前大模型运行状态。"""
    data = await _gateway(request).status()
    return response.ok(data)


@router.get("/config", response_model=response.Resp[dict[str, object]])
async def get_config(
    request: Request, unused_admin: AdminUser
) -> response.Resp[dict[str, object]]:
    """管理员查看配置，密钥为掩码。"""
    store = _store(request)
    cfg = await store.load()
    last_good = await store.has_last_good()
    return response.ok(store.public_view(cfg, last_good=last_good))


@router.put("/config", response_model=response.Resp[dict[str, object]])
@audit("大模型", "保存配置")
async def save_config(
    payload: LlmConfigUpdate,
    request: Request,
    admin: AdminUser,
    _csrf: CsrfProtect,
) -> response.Resp[dict[str, object]]:
    """保存配置。先探测已启用端点，失败则保留当前可用配置。"""
    store = _store(request)
    body = payload.model_dump(exclude_none=True)
    proposed = await store.preview(body)
    await _gateway(request).probe_enabled(proposed)
    cfg = await store.save(body, actor_id=admin.id)
    await store.remember_last_good()
    last_good = await store.has_last_good()
    return response.ok(store.public_view(cfg, last_good=last_good))


@router.get("/config/secret", response_model=response.Resp[SecretOut])
@audit("大模型", "读取审计")
async def reveal_secret(
    request: Request,
    unused_admin: AdminUser,
    role: str = "primary",
) -> response.Resp[SecretOut]:
    """查看端点密钥原文，并记读取审计。"""
    chosen = "fallback" if role == "fallback" else "primary"
    secret = await _store(request).reveal_secret(chosen)
    return response.ok(SecretOut(role=chosen, api_key=secret))


@router.post(
    "/config/restore",
    response_model=response.Resp[dict[str, object]],
)
@audit("大模型", "恢复配置")
async def restore_config(
    request: Request,
    admin: AdminUser,
    _csrf: CsrfProtect,
) -> response.Resp[dict[str, object]]:
    """恢复上次保存并探测成功的配置。"""
    store = _store(request)
    cfg = await store.restore_last_good(actor_id=admin.id)
    last_good = await store.has_last_good()
    return response.ok(store.public_view(cfg, last_good=last_good))


@router.post("/test", response_model=response.Resp[dict[str, str]])
@audit("大模型", "测试连接")
async def test_connection(
    payload: TestRequest,
    request: Request,
    unused_admin: AdminUser,
    _csrf: CsrfProtect,
) -> response.Resp[dict[str, str]]:
    """测试指定端点。可提交尚未保存的草稿；备用通过后才能启用。"""
    role = "fallback" if payload.role == "fallback" else "primary"
    draft = payload.model_dump(exclude={"role"}, exclude_none=True)
    await _gateway(request).test_endpoint(role, draft or None)
    return response.ok({"status": "ok", "role": role})


@router.get("/calls", response_model=response.Resp[Page[CallLogOut]])
async def list_calls(
    db: DbSession,
    unused_admin: AdminUser,
    params: Pagination,
) -> response.Resp[Page[CallLogOut]]:
    """调用日志分页，不含原文。"""
    stmt = select(LlmCallLog).order_by(LlmCallLog.id.desc())
    count_stmt = select(func.count()).select_from(
        stmt.order_by(None).subquery()
    )
    total = int((await db.execute(count_stmt)).scalar_one())
    rows = (
        await db.execute(stmt.offset(params.offset).limit(params.page_size))
    ).scalars()
    return response.ok(
        Page(
            items=[CallLogOut.model_validate(row) for row in rows],
            total=total,
            page=params.page,
            page_size=params.page_size,
        )
    )


@router.get(
    "/usage/daily",
    response_model=response.Resp[Page[UsageDailyOut]],
)
async def list_usage_daily(
    db: DbSession,
    unused_admin: AdminUser,
    params: Pagination,
    start: date | None = None,
    end: date | None = None,
) -> response.Resp[Page[UsageDailyOut]]:
    """大模型日用量分页查询，可按日期范围过滤。"""
    stmt = select(LlmUsageDaily)
    if start is not None:
        stmt = stmt.where(LlmUsageDaily.stat_date >= start)
    if end is not None:
        stmt = stmt.where(LlmUsageDaily.stat_date <= end)
    stmt = stmt.order_by(
        LlmUsageDaily.stat_date.desc(),
        LlmUsageDaily.model,
        LlmUsageDaily.user_id,
    )
    count_stmt = select(func.count()).select_from(
        stmt.order_by(None).subquery()
    )
    total = int((await db.execute(count_stmt)).scalar_one())
    rows = (
        await db.execute(stmt.offset(params.offset).limit(params.page_size))
    ).scalars()
    return response.ok(
        Page(
            items=[UsageDailyOut.model_validate(row) for row in rows.all()],
            total=total,
            page=params.page,
            page_size=params.page_size,
        )
    )


@router.get("/calls/{log_id}", response_model=response.Resp[CallLogDetail])
@audit("大模型", "读取审计")
async def get_call(
    log_id: int,
    request: Request,
    db: DbSession,
    unused_admin: AdminUser,
) -> response.Resp[CallLogDetail]:
    """查看提问与回复原文，并记读取审计。"""
    row = await db.get(LlmCallLog, log_id)
    if row is None:
        raise exceptions.BizException(
            exceptions.ErrorCode.NOT_FOUND, "日志不存在", http_status=404
        )
    return response.ok(CallLogDetail.model_validate(row))
