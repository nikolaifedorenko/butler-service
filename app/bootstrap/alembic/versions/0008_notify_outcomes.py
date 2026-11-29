"""Группы доставок и адреса, отклонённые SMTP при частичном приёме."""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0008_notify_outcomes"
down_revision: str | None = "0007_telegram_progress"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.add_column("notify_dispatches", sa.Column("group_id", sa.Integer(), nullable=True))
    op.create_foreign_key("fk_notify_dispatches_group_id", "notify_dispatches", "notify_dispatches",
                          ["group_id"], ["id"], ondelete="SET NULL")
    op.create_index("ix_notify_dispatches_group_id", "notify_dispatches", ["group_id"])
    op.add_column("notify_dispatches", sa.Column(
        "smtp_pending", postgresql.JSONB(), server_default=sa.text("'[]'::jsonb"), nullable=False,
    ))


def downgrade() -> None:
    op.drop_column("notify_dispatches", "smtp_pending")
    op.drop_index("ix_notify_dispatches_group_id", table_name="notify_dispatches")
    op.drop_constraint("fk_notify_dispatches_group_id", "notify_dispatches", type_="foreignkey")
    op.drop_column("notify_dispatches", "group_id")
