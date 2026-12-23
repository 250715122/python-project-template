"""system config and audit logs

Revision ID: a1b2c3d4e5f6
Revises: d354ca20f1a9
Create Date: 2026-12-23 10:19:00.000000

"""

from typing import Sequence
from typing import Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "a1b2c3d4e5f6"
down_revision: Union[str, Sequence[str], None] = "d354ca20f1a9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "system_config",
        sa.Column("key", sa.String(length=100), nullable=False),
        sa.Column("value", sa.Text(), nullable=False),
        sa.Column("value_type", sa.String(length=16), nullable=False),
        sa.Column("group_name", sa.String(length=50), nullable=False),
        sa.Column("label", sa.String(length=100), nullable=False),
        sa.Column("description", sa.String(length=300), nullable=False),
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("created_by", sa.BigInteger(), nullable=True),
        sa.Column("updated_by", sa.BigInteger(), nullable=True),
        sa.Column(
            "is_deleted",
            sa.Boolean(),
            server_default="false",
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_system_config")),
        sa.UniqueConstraint("key", name=op.f("uq_system_config_key")),
    )
    op.create_index(
        op.f("ix_system_config_is_deleted"),
        "system_config",
        ["is_deleted"],
        unique=False,
    )

    op.create_table(
        "audit_login_log",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("username", sa.String(length=64), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=True),
        sa.Column("method", sa.String(length=16), nullable=False),
        sa.Column("ip", sa.String(length=64), nullable=False),
        sa.Column("user_agent", sa.String(length=300), nullable=False),
        sa.Column("success", sa.Boolean(), nullable=False),
        sa.Column("fail_reason", sa.String(length=100), nullable=False),
        sa.Column("request_id", sa.String(length=64), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_audit_login_log")),
    )
    op.create_index(
        op.f("ix_audit_login_log_created_at"),
        "audit_login_log",
        ["created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_audit_login_log_username"),
        "audit_login_log",
        ["username"],
        unique=False,
    )

    op.create_table(
        "audit_operation_log",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("actor_id", sa.BigInteger(), nullable=True),
        sa.Column("actor_name", sa.String(length=64), nullable=False),
        sa.Column("module", sa.String(length=50), nullable=False),
        sa.Column("action", sa.String(length=50), nullable=False),
        sa.Column("method", sa.String(length=16), nullable=False),
        sa.Column("path", sa.String(length=200), nullable=False),
        sa.Column(
            "params",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column("success", sa.Boolean(), nullable=False),
        sa.Column("error_msg", sa.String(length=200), nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=False),
        sa.Column("request_id", sa.String(length=64), nullable=False),
        sa.Column("ip", sa.String(length=64), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_audit_operation_log")),
    )
    op.create_index(
        op.f("ix_audit_operation_log_created_at"),
        "audit_operation_log",
        ["created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_audit_operation_log_module"),
        "audit_operation_log",
        ["module"],
        unique=False,
    )

    op.create_table(
        "audit_data_change_log",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("table_name", sa.String(length=64), nullable=False),
        sa.Column("row_id", sa.String(length=64), nullable=False),
        sa.Column("action", sa.String(length=16), nullable=False),
        sa.Column("actor_id", sa.BigInteger(), nullable=True),
        sa.Column("actor_name", sa.String(length=64), nullable=False),
        sa.Column(
            "before_data",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
        sa.Column(
            "after_data",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
        sa.Column("request_id", sa.String(length=64), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_audit_data_change_log")),
    )
    op.create_index(
        op.f("ix_audit_data_change_log_created_at"),
        "audit_data_change_log",
        ["created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_audit_data_change_log_table_name"),
        "audit_data_change_log",
        ["table_name"],
        unique=False,
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(
        op.f("ix_audit_data_change_log_table_name"),
        table_name="audit_data_change_log",
    )
    op.drop_index(
        op.f("ix_audit_data_change_log_created_at"),
        table_name="audit_data_change_log",
    )
    op.drop_table("audit_data_change_log")
    op.drop_index(
        op.f("ix_audit_operation_log_module"),
        table_name="audit_operation_log",
    )
    op.drop_index(
        op.f("ix_audit_operation_log_created_at"),
        table_name="audit_operation_log",
    )
    op.drop_table("audit_operation_log")
    op.drop_index(
        op.f("ix_audit_login_log_username"), table_name="audit_login_log"
    )
    op.drop_index(
        op.f("ix_audit_login_log_created_at"), table_name="audit_login_log"
    )
    op.drop_table("audit_login_log")
    op.drop_index(
        op.f("ix_system_config_is_deleted"), table_name="system_config"
    )
    op.drop_table("system_config")
