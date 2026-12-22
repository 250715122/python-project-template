"""模型基类与分页参数的单元测试（不需要数据库）。"""

from sqlalchemy import String
from sqlalchemy import Table
from sqlalchemy.orm import Mapped
from sqlalchemy.orm import mapped_column

from app.core import config as config_module
from app.db.base import BaseModel
from app.db.base import DataScopeMixin
from app.deps import pagination


class _Plain(BaseModel):
    __tablename__ = "t_plain"
    name: Mapped[str] = mapped_column(String(10))


class _Scoped(DataScopeMixin, BaseModel):
    __tablename__ = "t_scoped"
    name: Mapped[str] = mapped_column(String(10))


def test_base_model_has_common_columns() -> None:
    cols = _Plain.__table__.c
    expected = {
        "id",
        "created_at",
        "updated_at",
        "created_by",
        "updated_by",
        "is_deleted",
    }
    assert expected <= set(cols.keys())
    assert cols.created_by.nullable is True


def test_data_scope_mixin_makes_created_by_required() -> None:
    cols = _Scoped.__table__.c
    assert cols.created_by.nullable is False
    assert cols.created_by.index is True
    assert "dept_id" in cols
    assert cols.dept_id.nullable is True


def test_constraint_names_follow_convention() -> None:
    table = _Scoped.__table__
    assert isinstance(table, Table)
    names = {idx.name for idx in table.indexes}
    assert names == {"ix_t_scoped_created_by", "ix_t_scoped_is_deleted"}


def test_pagination_offset() -> None:
    assert pagination.PageParams(page=1, page_size=20).offset == 0
    assert pagination.PageParams(page=3, page_size=20).offset == 40


def test_database_url_hides_password_and_handles_special_chars() -> None:
    settings = config_module.DatabaseSettings(
        _env_file=None,
        host="db.test",
        user="u",
        password="p@ss:w/rd#1",
        name="app",
    )
    url = settings.url()
    assert url.password == "p@ss:w/rd#1"
    assert "p@ss" not in repr(url)
    assert url.drivername == "postgresql+asyncpg"
    # 测试库名覆盖
    assert settings.url("app_test").database == "app_test"
