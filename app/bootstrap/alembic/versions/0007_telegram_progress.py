"""Квитанции Telegram по частям отправки."""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0007_telegram_progress"
down_revision: str | None = "0006_booking_edit_lease"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.add_column("notify_dispatches", sa.Column(
        "telegram_progress", postgresql.JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False,
    ))


def downgrade() -> None:
    op.drop_column("notify_dispatches", "telegram_progress")
