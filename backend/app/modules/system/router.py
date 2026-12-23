"""系统参数与概览接口。"""

from fastapi import APIRouter
from fastapi import Request

from app.audit.decorate import audit
from app.core import capability
from app.core import response
from app.deps.auth import AdminUser
from app.deps.auth import AppSettings
from app.deps.auth import CsrfProtect
from app.deps.auth import CurrentUser
from app.llm.config_store import LlmConfigStore
from app.modules.system import bootstrap
from app.modules.system.config_service import ConfigService
from app.modules.system.schemas import BootstrapConfigItem
from app.modules.system.schemas import CapabilityStatus
from app.modules.system.schemas import ConfigHistoryItem
from app.modules.system.schemas import ConfigImportOut
from app.modules.system.schemas import ConfigImportRequest
from app.modules.system.schemas import ConfigItem
from app.modules.system.schemas import ConfigSnapshotOut
from app.modules.system.schemas import ConfigUpdateRequest
from app.modules.system.schemas import OverviewOut
from app.modules.system.schemas import SiteInfo

router = APIRouter(prefix="/api/system", tags=["system"])


def _config_service(request: Request) -> ConfigService:
    service: ConfigService = request.app.state.config_service
    return service


@router.get("/site", response_model=response.Resp[SiteInfo])
async def site_info(request: Request) -> response.Resp[SiteInfo]:
    """公开站点标题与公告，登录页也可读取。"""
    service = _config_service(request)
    return response.ok(
        SiteInfo(
            title=await service.get_str("site.title"),
            announcement=await service.get_str("site.announcement"),
        )
    )


@router.get("/overview", response_model=response.Resp[OverviewOut])
async def overview(
    request: Request,
    unused_user: CurrentUser,
    settings: AppSettings,
) -> response.Resp[OverviewOut]:
    """登录后的概览：站点信息与各能力启用状态。"""
    service = _config_service(request)
    registry: capability.CapabilityRegistry = request.app.state.capabilities
    items: list[CapabilityStatus] = []
    for cap in registry.capabilities:
        ready = "off"
        if cap.enabled:
            ready = "on"
            if cap.probe is not None:
                try:
                    await cap.probe(request.app)
                    ready = "ok"
                except Exception:  # noqa: BLE001
                    ready = "down"
        items.append(
            CapabilityStatus(name=cap.name, enabled=cap.enabled, ready=ready)
        )
    local_enabled = settings.auth.provider == "local" or await service.get_bool(
        "auth.local_login_enabled"
    )
    return response.ok(
        OverviewOut(
            site=SiteInfo(
                title=await service.get_str("site.title"),
                announcement=await service.get_str("site.announcement"),
            ),
            capabilities=items,
            auth_provider=settings.auth.provider,
            local_login_enabled=local_enabled,
        )
    )


@router.get(
    "/bootstrap-configs",
    response_model=response.Resp[list[BootstrapConfigItem]],
)
async def list_bootstrap_configs(
    unused_admin: AdminUser, settings: AppSettings
) -> response.Resp[list[BootstrapConfigItem]]:
    """管理员查看只读部署配置，密钥只显示是否已配置。"""
    rows = bootstrap.list_bootstrap(settings)
    return response.ok(
        [BootstrapConfigItem.model_validate(row) for row in rows]
    )


@router.get("/configs", response_model=response.Resp[list[ConfigItem]])
async def list_configs(
    request: Request, unused_admin: AdminUser
) -> response.Resp[list[ConfigItem]]:
    """管理员查看全部运行时参数。"""
    rows = await _config_service(request).list_items()
    return response.ok([ConfigItem.model_validate(row) for row in rows])


@router.get(
    "/configs/export",
    response_model=response.Resp[ConfigSnapshotOut],
)
@audit("系统参数", "导出配置")
async def export_configs(
    request: Request, unused_admin: AdminUser
) -> response.Resp[ConfigSnapshotOut]:
    """导出加密配置快照。"""
    data = await _config_service(request).export_snapshot()
    return response.ok(ConfigSnapshotOut.model_validate(data))


@router.post(
    "/configs/import",
    response_model=response.Resp[ConfigImportOut],
)
@audit("系统参数", "导入配置")
async def import_configs(
    payload: ConfigImportRequest,
    request: Request,
    admin: AdminUser,
    _csrf: CsrfProtect,
) -> response.Resp[ConfigImportOut]:
    """导入加密配置快照，成功后立即生效。"""
    written = await _config_service(request).import_snapshot(
        payload.ciphertext, actor_id=admin.id
    )
    store = getattr(request.app.state, "llm_store", None)
    if isinstance(store, LlmConfigStore):
        store.invalidate()
    return response.ok(ConfigImportOut(written=written))


@router.get(
    "/configs/{key}/history",
    response_model=response.Resp[list[ConfigHistoryItem]],
)
async def list_config_history(
    key: str, request: Request, unused_admin: AdminUser
) -> response.Resp[list[ConfigHistoryItem]]:
    """查看某个参数的变更历史。"""
    rows = await _config_service(request).list_history(key)
    return response.ok([ConfigHistoryItem.model_validate(row) for row in rows])


@router.post(
    "/config-history/{history_id}/rollback",
    response_model=response.Resp[ConfigItem],
)
@audit("系统参数", "回滚参数")
async def rollback_config(
    history_id: int,
    request: Request,
    admin: AdminUser,
    _csrf: CsrfProtect,
) -> response.Resp[ConfigItem]:
    """把参数恢复到某条历史记录的旧值。"""
    service = _config_service(request)
    row = await service.rollback(history_id, actor_id=admin.id)
    items = await service.list_items()
    current = next(item for item in items if item["key"] == row.key)
    return response.ok(ConfigItem.model_validate(current))


@router.patch("/configs/{key}", response_model=response.Resp[ConfigItem])
@audit("系统参数", "修改参数")
async def update_config(
    key: str,
    payload: ConfigUpdateRequest,
    request: Request,
    admin: AdminUser,
    _csrf: CsrfProtect,
) -> response.Resp[ConfigItem]:
    """管理员修改单个参数，保存后立即生效。"""
    service = _config_service(request)
    await service.set_value(key, payload.value, actor_id=admin.id)
    items = await service.list_items()
    current = next(item for item in items if item["key"] == key)
    return response.ok(ConfigItem.model_validate(current))
