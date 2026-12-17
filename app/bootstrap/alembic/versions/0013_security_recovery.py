"""Pending accounts, verified contacts and one-use grants."""

from alembic import op

revision = "0013_security_recovery"
down_revision = "0012_security_factor"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE users ALTER COLUMN password_hash DROP NOT NULL")
    op.execute("ALTER TABLE user_sessions ADD COLUMN last_activity_at timestamptz")
    op.execute("UPDATE user_sessions SET last_activity_at = created_at")
    op.execute("ALTER TABLE user_sessions ALTER COLUMN last_activity_at SET NOT NULL")
    op.execute("""CREATE TABLE security_contacts (
        user_id integer REFERENCES users ON DELETE CASCADE, channel varchar NOT NULL,
        version integer NOT NULL, value varchar, verified_at timestamptz, approved_at timestamptz,
        PRIMARY KEY(user_id,channel))""")
    op.execute("""CREATE UNIQUE INDEX uq_verified_contact ON security_contacts(channel,value)
        WHERE verified_at IS NOT NULL""")
    op.execute("""CREATE TABLE security_grants (
        digest varchar PRIMARY KEY, user_id integer NOT NULL REFERENCES users ON DELETE CASCADE,
        purpose varchar NOT NULL, version integer NOT NULL, expires_at timestamptz NOT NULL,
        code_hash varchar, code_until timestamptz, personal boolean NOT NULL)""")
    op.execute("CREATE INDEX ix_security_grants_user_id ON security_grants(user_id)")
    op.execute("""CREATE TABLE security_limits (
        id integer PRIMARY KEY CHECK (id=1), hours integer NOT NULL CHECK(hours>0),
        idle_minutes integer CHECK(idle_minutes>0), devices integer CHECK(devices>0),
        pair_attempts integer NOT NULL CHECK(pair_attempts>0), ip_attempts integer NOT NULL CHECK(ip_attempts>0),
        code_attempts integer NOT NULL CHECK(code_attempts>0))""")


def downgrade() -> None:
    # PostgreSQL rejects this before any drops if pending accounts still exist.
    op.execute("ALTER TABLE users ALTER COLUMN password_hash SET NOT NULL")
    for table in ("security_limits", "security_grants", "security_contacts"):
        op.drop_table(table)
    op.drop_column("user_sessions", "last_activity_at")
