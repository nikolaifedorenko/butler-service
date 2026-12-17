"""Обязательное подтверждение второго фактора."""

from alembic import op

revision = "0012_security_factor"
down_revision = "0011_security_policy"


def upgrade() -> None:
    op.execute("""
        ALTER TABLE user_sessions ADD COLUMN factor_verified_at timestamptz;
        CREATE TABLE user_factors (
            user_id integer PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
            secret varchar NOT NULL, last_step integer
        );
        CREATE TABLE factor_challenges (
            token_hash varchar PRIMARY KEY, user_id integer NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            role varchar NOT NULL, purpose varchar NOT NULL, expires_at timestamptz NOT NULL, candidate varchar
        );
        CREATE INDEX ix_factor_challenges_user_id ON factor_challenges(user_id);
        CREATE TABLE factor_attempts (
            id serial PRIMARY KEY, user_id integer NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            purpose varchar NOT NULL, ts timestamptz NOT NULL
        );
        CREATE INDEX ix_factor_attempts_user_id ON factor_attempts(user_id);
        CREATE TABLE factor_backup_codes (
            user_id integer NOT NULL REFERENCES users(id) ON DELETE CASCADE, digest varchar NOT NULL,
            PRIMARY KEY(user_id,digest)
        );
        CREATE TABLE owner_recovery (
            id integer PRIMARY KEY CHECK (id = 1), user_id integer NOT NULL REFERENCES users(id),
            digest varchar, activated boolean NOT NULL
        );
        INSERT INTO owner_recovery(id,user_id,activated)
            SELECT 1,min(id),false FROM users WHERE role='admin' HAVING count(*)=1;
    """)


def downgrade() -> None:
    op.drop_column("user_sessions", "factor_verified_at")
    for table in ("owner_recovery", "factor_backup_codes", "factor_attempts", "factor_challenges", "user_factors"):
        op.drop_table(table)
