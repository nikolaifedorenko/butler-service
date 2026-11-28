"""Подписки Web Push сотрудников на задачи."""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "0005_task_push"
down_revision: str | None = "0005"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.create_table(
        "task_push_subscriptions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("endpoint", sa.String(2048), nullable=False, unique=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("employee_id", sa.Integer(), sa.ForeignKey("employees.id", ondelete="CASCADE"), nullable=False),
        sa.Column("session_id", sa.Integer(), sa.ForeignKey("user_sessions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("p256dh", sa.String(87), nullable=False),
        sa.Column("auth", sa.String(22), nullable=False),
        sa.Column("vapid_public_key", sa.String(87), nullable=False),
    )
    op.create_index("ix_task_push_subscriptions_employee_id", "task_push_subscriptions", ["employee_id"])
    op.create_index("ix_task_push_subscriptions_session_id", "task_push_subscriptions", ["session_id"])


def downgrade() -> None:
    op.drop_table("task_push_subscriptions")
