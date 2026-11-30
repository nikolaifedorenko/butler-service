"""Индекс для метрики окончательных сбоев за заданный период."""

import sqlalchemy as sa
from alembic import op

revision: str = "0010_job_failed_at"
down_revision: str = "0009_job_correlation"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.create_index("ix_jobs_queue_failed_at", "jobs_queue", ["finished_at"],
                    postgresql_where=sa.text("status = 'failed'"))


def downgrade() -> None:
    op.drop_index("ix_jobs_queue_failed_at", table_name="jobs_queue")
