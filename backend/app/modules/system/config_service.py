"""系统参数读取服务：进程内短缓存，修改后立即失效。"""

from datetime import UTC
from datetime import datetime
import time

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core import config as config_module
from app.core import context
from app.core import exceptions
from app.modules.system import config_defs
from app.modules.system import snapshot as snapshot_module
from app.modules.system.models import SystemConfig
from app.modules.system.models import SystemConfigHistory

_CACHE_TTL_SECONDS = 5.0
_LLM_KEY = "llm.runtime"
_HISTORY_LIMIT = 50
_MASK = "***"


class ConfigService:
    """读取与更新 ``system_config``。

    Attributes:
        factory: 会话工厂，读写使用独立会话，避免污染请求事务。
        settings: 环境配置，作为缺省回退。
    """

    def __init__(
        self,
        factory: async_sessionmaker[AsyncSession],
        settings: config_module.Settings,
    ) -> None:
        """绑定会话工厂与环境配置。"""
        self._factory = factory
        self._settings = settings
        self._cache: dict[str, str] = {}
        self._loaded_at = 0.0

    def invalidate(self) -> None:
        """丢弃缓存，下次读取重新加载。"""
        self._cache = {}
        self._loaded_at = 0.0

    async def seed_missing(self, *, overwrite: bool = False) -> None:
        """写入缺失的参数；``overwrite`` 为真时覆盖为环境默认值。

        Args:
            overwrite: 是否用环境默认值覆盖已有记录。测试夹具使用。
        """
        defaults = config_defs.default_values(self._settings)
        async with self._factory() as session:
            if overwrite:
                existing = await self._load_rows(session)
                by_key = {row.key: row for row in existing}
                for defn in config_defs.CONFIG_DEFS:
                    value = defaults[defn.key]
                    row = by_key.get(defn.key)
                    if row is None:
                        session.add(
                            SystemConfig(
                                key=defn.key,
                                value=value,
                                value_type=defn.value_type,
                                group_name=defn.group_name,
                                label=defn.label,
                                description=defn.description,
                            )
                        )
                    else:
                        row.value = value
                        row.value_type = defn.value_type
                        row.group_name = defn.group_name
                        row.label = defn.label
                        row.description = defn.description
                        row.updated_by = None
            else:
                for defn in config_defs.CONFIG_DEFS:
                    stmt = (
                        insert(SystemConfig)
                        .values(
                            key=defn.key,
                            value=defaults[defn.key],
                            value_type=defn.value_type,
                            group_name=defn.group_name,
                            label=defn.label,
                            description=defn.description,
                        )
                        .on_conflict_do_nothing(index_elements=["key"])
                    )
                    await session.execute(stmt)
            await session.commit()
        self.invalidate()

    async def get_map(self) -> dict[str, str]:
        """返回全部参数的当前值。缓存未过期时直接返回。"""
        now = time.monotonic()
        if self._cache and now - self._loaded_at < _CACHE_TTL_SECONDS:
            return dict(self._cache)
        async with self._factory() as session:
            rows = await self._load_rows(session)
        values = config_defs.default_values(self._settings)
        for row in rows:
            if row.key in values:
                values[row.key] = row.value
        self._cache = values
        self._loaded_at = now
        return dict(values)

    async def get_str(self, key: str) -> str:
        """读取字符串值。"""
        values = await self.get_map()
        return values.get(key, "")

    async def get_int(self, key: str) -> int:
        """读取整数值。"""
        return int(await self.get_str(key))

    async def get_bool(self, key: str) -> bool:
        """读取布尔值。"""
        return (await self.get_str(key)).lower() == "true"

    async def list_items(self) -> list[dict[str, object]]:
        """列出后台可编辑的参数及当前值、来源与生效方式。"""
        defaults = config_defs.default_values(self._settings)
        async with self._factory() as session:
            rows = await self._load_rows(session)
        by_key = {row.key: row for row in rows}
        items: list[dict[str, object]] = []
        for defn in config_defs.CONFIG_DEFS:
            row = by_key.get(defn.key)
            default = defaults[defn.key]
            value = default if row is None else row.value
            items.append(
                {
                    "key": defn.key,
                    "value": value,
                    "default_value": default,
                    "value_type": defn.value_type,
                    "group_name": defn.group_name,
                    "label": defn.label,
                    "description": defn.description,
                    "minimum": defn.minimum,
                    "maximum": defn.maximum,
                    "max_length": defn.max_length,
                    "choices": list(defn.choices),
                    "source": _source_of(row, default),
                    "requires_restart": defn.requires_restart,
                    "editable": True,
                }
            )
        return items

    async def set_value(
        self,
        key: str,
        raw: object,
        *,
        actor_id: int | None,
        action: str = "update",
    ) -> SystemConfig:
        """更新单个参数。

        Args:
            key: 参数键。
            raw: 新值。
            actor_id: 操作人。
            action: 历史动作名。

        Returns:
            更新后的记录。

        Raises:
            BizException: 键不存在或值不合法。
        """
        defn = config_defs.CONFIG_BY_KEY.get(key)
        if defn is None:
            raise exceptions.BizException(
                exceptions.ErrorCode.NOT_FOUND,
                "参数不存在",
                http_status=404,
            )
        try:
            value = config_defs.normalize_value(defn, raw)
        except ValueError as exc:
            raise exceptions.BizException(
                exceptions.ErrorCode.VALIDATION_ERROR, str(exc)
            ) from exc
        async with self._factory() as session:
            stmt = select(SystemConfig).where(
                SystemConfig.key == key,
                SystemConfig.is_deleted.is_(False),
            )
            row = (await session.execute(stmt)).scalar_one_or_none()
            old = "" if row is None else row.value
            if row is None:
                row = SystemConfig(
                    key=defn.key,
                    value=value,
                    value_type=defn.value_type,
                    group_name=defn.group_name,
                    label=defn.label,
                    description=defn.description,
                    created_by=actor_id,
                    updated_by=actor_id,
                )
                session.add(row)
            else:
                row.value = value
                row.updated_by = actor_id
            if old != value:
                session.add(
                    _history_row(
                        key=key,
                        old_value=old,
                        new_value=value,
                        action=action,
                        actor_id=actor_id,
                    )
                )
            await session.commit()
            await session.refresh(row)
        self.invalidate()
        return row

    async def list_history(self, key: str) -> list[dict[str, object]]:
        """列出某个参数最近的变更记录。"""
        self._require_known_key(key)
        async with self._factory() as session:
            stmt = (
                select(SystemConfigHistory)
                .where(SystemConfigHistory.key == key)
                .order_by(SystemConfigHistory.id.desc())
                .limit(_HISTORY_LIMIT)
            )
            rows = list((await session.execute(stmt)).scalars().all())
        items: list[dict[str, object]] = []
        for row in rows:
            items.append(
                {
                    "id": row.id,
                    "created_at": row.created_at,
                    "key": row.key,
                    "old_value": _public_value(row.key, row.old_value),
                    "new_value": _public_value(row.key, row.new_value),
                    "action": row.action,
                    "actor_id": row.actor_id,
                    "actor_name": row.actor_name,
                }
            )
        return items

    async def rollback(
        self, history_id: int, *, actor_id: int | None
    ) -> SystemConfig:
        """把参数恢复到某条历史记录的旧值。

        Args:
            history_id: 历史记录 ID。
            actor_id: 操作人。

        Returns:
            恢复后的参数行。

        Raises:
            BizException: 记录不存在或该键不能在此回滚。
        """
        async with self._factory() as session:
            history = await session.get(SystemConfigHistory, history_id)
            if history is None:
                raise exceptions.BizException(
                    exceptions.ErrorCode.NOT_FOUND,
                    "变更记录不存在",
                    http_status=404,
                )
            key = history.key
            old_value = history.old_value
        if key == _LLM_KEY:
            raise exceptions.BizException(
                exceptions.ErrorCode.VALIDATION_ERROR,
                "大模型配置请在大模型页恢复上次可用配置",
            )
        return await self.set_value(
            key, old_value, actor_id=actor_id, action="rollback"
        )

    async def export_snapshot(self) -> dict[str, str]:
        """导出加密快照。

        Returns:
            含密文与导出时间的字典。
        """
        secret = self._require_secret()
        values = await self.get_map()
        configs = {
            defn.key: values.get(defn.key, "")
            for defn in config_defs.CONFIG_DEFS
        }
        llm_runtime = await self._raw_value(_LLM_KEY)
        token = snapshot_module.dump_snapshot(
            secret,
            {
                "exported_at": datetime.now(UTC).isoformat(),
                "configs": configs,
                "llm_runtime": llm_runtime,
            },
        )
        return {
            "ciphertext": token,
            "exported_at": datetime.now(UTC).isoformat(),
        }

    async def import_snapshot(
        self, ciphertext: str, *, actor_id: int | None
    ) -> int:
        """导入加密快照。

        Args:
            ciphertext: 导出得到的密文。
            actor_id: 操作人。

        Returns:
            实际写入的配置项数量。

        Raises:
            BizException: 密文或内容不合法。
        """
        secret = self._require_secret()
        try:
            data = snapshot_module.load_snapshot(secret, ciphertext)
        except ValueError as exc:
            raise exceptions.BizException(
                exceptions.ErrorCode.VALIDATION_ERROR, str(exc)
            ) from exc
        configs = data["configs"]
        written = 0
        for defn in config_defs.CONFIG_DEFS:
            if defn.key not in configs:
                continue
            await self.set_value(
                defn.key,
                configs[defn.key],
                actor_id=actor_id,
                action="import",
            )
            written += 1
        llm_runtime = data.get("llm_runtime")
        if isinstance(llm_runtime, str) and llm_runtime:
            await self._write_raw(
                _LLM_KEY,
                llm_runtime,
                actor_id=actor_id,
                action="import",
                value_type="json",
                group_name="大模型",
                label="运行时配置",
                description="主备端点、切换策略与别名",
            )
            written += 1
        return written

    async def record_raw_change(
        self,
        *,
        key: str,
        old_value: str,
        new_value: str,
        action: str,
        actor_id: int | None,
    ) -> None:
        """记录非 CONFIG_DEFS 键的变更，例如大模型运行时配置。"""
        if old_value == new_value:
            return
        async with self._factory() as session:
            session.add(
                _history_row(
                    key=key,
                    old_value=old_value,
                    new_value=new_value,
                    action=action,
                    actor_id=actor_id,
                )
            )
            await session.commit()

    async def _raw_value(self, key: str) -> str | None:
        async with self._factory() as session:
            stmt = select(SystemConfig).where(
                SystemConfig.key == key,
                SystemConfig.is_deleted.is_(False),
            )
            row = (await session.execute(stmt)).scalar_one_or_none()
            return None if row is None else row.value

    async def _write_raw(
        self,
        key: str,
        value: str,
        *,
        actor_id: int | None,
        action: str,
        value_type: str,
        group_name: str,
        label: str,
        description: str,
    ) -> None:
        async with self._factory() as session:
            stmt = select(SystemConfig).where(
                SystemConfig.key == key,
                SystemConfig.is_deleted.is_(False),
            )
            row = (await session.execute(stmt)).scalar_one_or_none()
            old = "" if row is None else row.value
            if row is None:
                session.add(
                    SystemConfig(
                        key=key,
                        value=value,
                        value_type=value_type,
                        group_name=group_name,
                        label=label,
                        description=description,
                        created_by=actor_id,
                        updated_by=actor_id,
                    )
                )
            else:
                row.value = value
                row.updated_by = actor_id
            if old != value:
                session.add(
                    _history_row(
                        key=key,
                        old_value=old,
                        new_value=value,
                        action=action,
                        actor_id=actor_id,
                    )
                )
            await session.commit()
        self.invalidate()

    def _require_secret(self) -> str:
        secret = self._settings.app.secret_key.get_secret_value()
        if not secret:
            raise exceptions.BizException(
                exceptions.ErrorCode.VALIDATION_ERROR,
                "导出或导入配置前必须配置 APP_SECRET_KEY",
            )
        return secret

    def _require_known_key(self, key: str) -> None:
        if key in config_defs.CONFIG_BY_KEY or key == _LLM_KEY:
            return
        raise exceptions.BizException(
            exceptions.ErrorCode.NOT_FOUND,
            "参数不存在",
            http_status=404,
        )

    async def _load_rows(self, session: AsyncSession) -> list[SystemConfig]:
        stmt = select(SystemConfig).where(SystemConfig.is_deleted.is_(False))
        result = await session.execute(stmt)
        return list(result.scalars().all())


def _source_of(row: SystemConfig | None, default: str) -> str:
    if row is None:
        return "env"
    if row.updated_by is not None:
        return "database"
    if row.value != default:
        return "database"
    return "env"


def _public_value(key: str, value: str) -> str:
    if key == _LLM_KEY:
        return _MASK
    return value


def _history_row(
    *,
    key: str,
    old_value: str,
    new_value: str,
    action: str,
    actor_id: int | None,
) -> SystemConfigHistory:
    return SystemConfigHistory(
        key=key,
        old_value=old_value,
        new_value=new_value,
        action=action,
        actor_id=actor_id,
        actor_name=context.get_actor_name(),
    )
