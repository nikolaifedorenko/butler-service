"""Группы особенностей объектов. Прежние флаги остаются без группы."""
import sqlalchemy as sa
from alembic import op

revision = "0016_fund_flags"
down_revision = "0015_fund_details"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "fund_flag_groups",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("title", sa.String(80), nullable=False, unique=True),
        sa.Column("multiple", sa.Boolean(), nullable=False),
        sa.Column("required", sa.Boolean(), nullable=False),
        sa.Column("show", sa.Boolean(), nullable=False),
        sa.Column("symbol", sa.String(16), nullable=False),
        sa.Column("color", sa.String(7), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
    )
    op.add_column("fund_unit_flags", sa.Column("group_id", sa.Integer(), sa.ForeignKey("fund_flag_groups.id")))


def downgrade() -> None:
    op.drop_column("fund_unit_flags", "group_id")
    op.drop_table("fund_flag_groups")
