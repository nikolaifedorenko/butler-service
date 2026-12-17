"""Политика и история паролей."""

import sqlalchemy as sa
from alembic import op

revision = "0011_security_policy"
down_revision = "0010_job_failed_at"


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("password_changed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.alter_column("users", "password_changed_at", server_default=None)
    op.create_table(
        "password_policy",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.CheckConstraint("id = 1"),
        sa.Column("min_length", sa.Integer, nullable=False),
        *(sa.Column("require_" + k, sa.Boolean, nullable=False) for k in ("lower", "upper", "digit", "special")),
        sa.Column("history_count", sa.Integer, nullable=False),
        sa.Column("max_age_days", sa.Integer),
    )
    op.execute("INSERT INTO password_policy VALUES (1,12,false,false,false,false,0,NULL)")
    op.create_table(
        "password_history",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("password_hash", sa.String(256), nullable=False),
        sa.Column("replaced_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("password_history")
    op.drop_table("password_policy")
    op.drop_column("users", "password_changed_at")
