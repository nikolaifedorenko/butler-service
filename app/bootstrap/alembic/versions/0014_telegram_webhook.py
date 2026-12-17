"""Состояние бота и защита от повторной доставки без хранения сообщений."""
import sqlalchemy as sa
from alembic import op

revision = "0014_telegram_webhook"
down_revision = "0013_security_recovery"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table("notify_updates", sa.Column("update_id", sa.BigInteger(), primary_key=True, autoincrement=False))
    op.add_column("notify_chats", sa.Column("available", sa.Boolean(), nullable=False, server_default=sa.true()))
    for name in ("title_order", "member_order"):
        op.add_column("notify_chats", sa.Column(name, sa.String(32), nullable=False, server_default=""))


def downgrade() -> None:
    for name in ("member_order", "title_order", "available"):
        op.drop_column("notify_chats", name)
    op.drop_table("notify_updates")
