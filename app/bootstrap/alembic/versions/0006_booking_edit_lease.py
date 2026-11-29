"""Право временного редактирования брони."""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "0006_booking_edit_lease"
down_revision: str | None = "0005_task_push"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.create_table(
        "stays_reservation_edit_leases",
        sa.Column("reservation_id", sa.Integer(), sa.ForeignKey("stays_reservations.id", ondelete="CASCADE"),
                  primary_key=True),
        sa.Column("session_id", sa.Integer(), sa.ForeignKey("user_sessions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("token", sa.String(32), nullable=False),
        sa.Column("editor", sa.String(256), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_stays_reservation_edit_leases_session_id", "stays_reservation_edit_leases", ["session_id"])


def downgrade() -> None:
    op.drop_table("stays_reservation_edit_leases")
