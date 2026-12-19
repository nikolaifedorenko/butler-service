"""Версионные характеристики и смежные номера фонда."""
import sqlalchemy as sa
from alembic import op

revision = "0015_fund_details"
down_revision = "0014_telegram_webhook"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("fund_unit_states", sa.Column("area", sa.Float()))
    for name in ("bedrooms", "capacity"):
        op.add_column("fund_unit_states", sa.Column(name, sa.Integer()))
    op.add_column("fund_unit_states", sa.Column("linked_unit_id", sa.Integer(), sa.ForeignKey("fund_units.id")))


def downgrade() -> None:
    for name in ("linked_unit_id", "capacity", "bedrooms", "area"):
        op.drop_column("fund_unit_states", name)
