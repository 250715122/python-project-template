"""模型注册：集中导入所有模型，保证 ``Base.metadata`` 完整。

新增业务模型后，在 ``import_all_models`` 中加一行导入，Alembic
autogenerate 才能发现它。
"""

import importlib

# 新增模型模块时在此登记。
_MODEL_MODULES = (
    "app.modules.system.models",
    "app.modules.auth.models",
    "app.audit.models",
    "app.llm.models",
)


def import_all_models() -> None:
    """导入全部模型模块（仅为触发表注册）。"""
    for name in _MODEL_MODULES:
        importlib.import_module(name)
