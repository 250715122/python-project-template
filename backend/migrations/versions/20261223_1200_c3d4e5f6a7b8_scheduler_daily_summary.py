"""scheduler daily summary

Revision ID: c3d4e5f6a7b8
Revises: b2c3d4e5f6a7
Create Date: 2026-12-23 12:00:00.000000

"""

from typing import Sequence
from typing import Union

from alembic import op
import sqlalchemy as sa

revision: str = "c3d4e5f6a7b8"
down_revision: Union[str, Sequence[str], None] = "b2c3d4e5f6a7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "audit_daily_summary",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("stat_date", sa.Date(), nullable=False),
        sa.Column("category", sa.String(length=20), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("actor_name", sa.String(length=64), nullable=False),
        sa.Column("event", sa.String(length=120), nullable=False),
        sa.Column("total_count", sa.BigInteger(), nullable=False),
        sa.Column("success_count", sa.BigInteger(), nullable=False),
        sa.Column("failure_count", sa.BigInteger(), nullable=False),
        sa.Column("duration_ms_sum", sa.BigInteger(), nullable=False),
        sa.Column("duration_ms_max", sa.Integer(), nullable=False),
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
        sa.PrimaryKeyConstraint("id", name=op.f("pk_audit_daily_summary")),
        sa.UniqueConstraint(
            "stat_date",
            "category",
            "user_id",
            "event",
            name="uq_audit_daily_summary_dim",
        ),
    )
    for column in ("stat_date", "category", "user_id"):
        op.create_index(
            op.f(f"ix_audit_daily_summary_{column}"),
            "audit_daily_summary",
            [column],
            unique=False,
        )

    op.create_table(
        "llm_usage_daily",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("stat_date", sa.Date(), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("model", sa.String(length=100), nullable=False),
        sa.Column("calls", sa.BigInteger(), nullable=False),
        sa.Column("success_calls", sa.BigInteger(), nullable=False),
        sa.Column("failure_calls", sa.BigInteger(), nullable=False),
        sa.Column("prompt_tokens", sa.BigInteger(), nullable=False),
        sa.Column("completion_tokens", sa.BigInteger(), nullable=False),
        sa.Column("cached_tokens", sa.BigInteger(), nullable=False),
        sa.Column("cost", sa.Float(), nullable=False),
        sa.Column("duration_ms_sum", sa.BigInteger(), nullable=False),
        sa.Column("first_token_ms_sum", sa.BigInteger(), nullable=False),
        sa.Column("first_token_count", sa.BigInteger(), nullable=False),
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
        sa.PrimaryKeyConstraint("id", name=op.f("pk_llm_usage_daily")),
        sa.UniqueConstraint(
            "stat_date",
            "user_id",
            "model",
            name="uq_llm_usage_daily_dim",
        ),
    )
    for column in ("stat_date", "user_id", "model"):
        op.create_index(
            op.f(f"ix_llm_usage_daily_{column}"),
            "llm_usage_daily",
            [column],
            unique=False,
        )


def downgrade() -> None:
    """Downgrade schema."""
    for column in ("model", "user_id", "stat_date"):
        op.drop_index(
            op.f(f"ix_llm_usage_daily_{column}"),
            table_name="llm_usage_daily",
        )
    op.drop_table("llm_usage_daily")

    for column in ("user_id", "category", "stat_date"):
        op.drop_index(
            op.f(f"ix_audit_daily_summary_{column}"),
            table_name="audit_daily_summary",
        )
    op.drop_table("audit_daily_summary")
