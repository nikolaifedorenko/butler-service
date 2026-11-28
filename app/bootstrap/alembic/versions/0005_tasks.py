"""Задачи сотрудников, история и правила назначения."""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.create_table(
        "tasks",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("assignee_id", sa.Integer(), sa.ForeignKey("employees.id"), nullable=False),
        sa.Column("author_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("author_employee_id", sa.Integer(), sa.ForeignKey("employees.id"), nullable=True),
        sa.Column("author_name", sa.String(256), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("source_kind", sa.String(16), nullable=True),
        sa.Column("source_guest_id", sa.Integer(), sa.ForeignKey("guests.id", ondelete="SET NULL"), nullable=True),
        sa.Column("source_reservation_id", sa.Integer(), sa.ForeignKey("stays_reservations.id", ondelete="SET NULL"), nullable=True),
        sa.Column("source_event_date", sa.Date(), nullable=True),
        sa.CheckConstraint("status IN ('todo', 'in_progress', 'done')", name="ck_tasks_status"),
        sa.CheckConstraint("revision > 0", name="ck_tasks_revision"),
    )
    for key in ("due_at", "assignee_id", "author_user_id", "source_guest_id", "source_reservation_id"):
        op.create_index(f"ix_tasks_{key}", "tasks", [key])
    op.create_table(
        "task_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("task_id", sa.Integer(), sa.ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("actor_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("actor_name", sa.String(280), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.CheckConstraint("kind IN ('created', 'assigned', 'status', 'comment')", name="ck_task_events_kind"),
    )
    op.create_index("ix_task_events_task_id", "task_events", ["task_id"])
    op.create_table(
        "task_assignment_rules",
        sa.Column("from_role", sa.String(20), sa.ForeignKey("roles.code", ondelete="CASCADE"), primary_key=True),
        sa.Column("to_role", sa.String(20), sa.ForeignKey("roles.code", ondelete="CASCADE"), primary_key=True),
    )
    op.execute("""
        INSERT INTO task_assignment_rules (from_role, to_role)
        VALUES ('manager', 'supervisor'), ('manager', 'employee'), ('supervisor', 'employee')
    """)


def downgrade() -> None:
    op.drop_table("task_assignment_rules")
    op.drop_table("task_events")
    op.drop_table("tasks")
