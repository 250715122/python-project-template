"""可插拔能力：统一管理启用判断、初始化、关闭与就绪探测。

设计原则：
    * 内核（配置、日志、异常、响应、健康检查）永远在，不依赖外部系统。
    * 其余基础设施与业务能力都是 ``Capability``，由配置决定是否启用。
    * 未启用的能力不创建连接、不探测、不挂路由。
    * 启用但配置不全，在**启动时**报明确的错，而不是运行时才失败。

新增一个能力：实现 ``Capability``，在 ``app/capabilities.py`` 的
``build_capabilities`` 中登记即可，``lifespan`` 与 ``/ready`` 无需改动。
"""

from collections.abc import Awaitable
from collections.abc import Callable
from dataclasses import dataclass
from dataclasses import field

from fastapi import FastAPI
from loguru import logger

from app.core import config as config_module


class CapabilityConfigError(RuntimeError):
    """能力已启用但配置不完整，或依赖的能力未启用。"""


type StartupHook = Callable[[FastAPI, config_module.Settings], Awaitable[None]]


@dataclass(frozen=True)
class Capability:
    """一个可插拔能力。

    Attributes:
        name: 能力名，用于日志与 ``/ready`` 的键。
        enabled: 是否启用，由配置决定。
        requires: 依赖的其它能力名；依赖未启用则启动失败。
        validate: 启用时校验配置，不完整应抛 ``CapabilityConfigError``。
        startup: 启用时在 lifespan 启动阶段调用，创建资源并挂 app.state。
        shutdown: 关闭阶段调用，释放资源。
        probe: 就绪探测，失败应抛异常；为空表示不参与 ``/ready``。
    """

    name: str
    enabled: bool
    requires: tuple[str, ...] = ()
    validate: Callable[[config_module.Settings], None] | None = None
    startup: (
        Callable[[FastAPI, config_module.Settings], Awaitable[None]] | None
    ) = None
    shutdown: Callable[[FastAPI], Awaitable[None]] | None = None
    probe: Callable[[FastAPI], Awaitable[None]] | None = None


@dataclass
class CapabilityRegistry:
    """已登记能力的集合，负责校验、启动、关闭。"""

    settings: config_module.Settings
    capabilities: list[Capability] = field(default_factory=list)
    _started: list[Capability] = field(default_factory=list)

    def enabled(self) -> list[Capability]:
        """返回已启用的能力。"""
        return [c for c in self.capabilities if c.enabled]

    def is_enabled(self, name: str) -> bool:
        """某个能力是否启用。"""
        return any(c.name == name and c.enabled for c in self.capabilities)

    def validate(self) -> None:
        """启动前校验：依赖关系与各能力自己的配置。

        Raises:
            CapabilityConfigError: 依赖未启用或配置不完整。
        """
        for cap in self.enabled():
            for dep in cap.requires:
                if not self.is_enabled(dep):
                    raise CapabilityConfigError(
                        f"能力 {cap.name!r} 依赖 {dep!r}，但 {dep!r} 未启用"
                    )
            if cap.validate is not None:
                cap.validate(self.settings)

    async def startup(self, app: FastAPI) -> None:
        """按登记顺序启动已启用的能力。"""
        for cap in self.enabled():
            if cap.startup is not None:
                await cap.startup(app, self.settings)
            self._started.append(cap)
            logger.info("能力已启用: {}", cap.name)
        skipped = [c.name for c in self.capabilities if not c.enabled]
        if skipped:
            logger.info("能力未启用: {}", ", ".join(skipped))

    async def shutdown(self, app: FastAPI) -> None:
        """按启动的相反顺序关闭，单个失败不影响其余。"""
        for cap in reversed(self._started):
            if cap.shutdown is None:
                continue
            try:
                await cap.shutdown(app)
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "能力关闭失败: name={} error={}",
                    cap.name,
                    type(exc).__name__,
                )
        self._started.clear()
