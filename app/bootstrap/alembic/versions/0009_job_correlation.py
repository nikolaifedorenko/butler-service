"""Связь HTTP-запроса с аудитом, задачей и доставкой."""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "0009_job_correlation"
down_revision: str | None = "0008_notify_outcomes"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    for table in ("jobs_queue", "notify_dispatches", "audit_log"):
        op.add_column(table, sa.Column("request_id", sa.String(64), nullable=True))
    op.add_column("jobs_queue", sa.Column("subject_id", sa.Integer(), nullable=True))
    op.create_index("ix_jobs_queue_request_id", "jobs_queue", ["request_id"],
                    postgresql_where=sa.text("request_id IS NOT NULL"))


def downgrade() -> None:
    op.drop_index("ix_jobs_queue_request_id", table_name="jobs_queue")
    op.drop_column("jobs_queue", "subject_id")
    for table in ("jobs_queue", "notify_dispatches", "audit_log"):
        op.drop_column(table, "request_id")
