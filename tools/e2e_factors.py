"""Часы и локальная выдача кодов для изолированных баз Playwright."""

import os
import sys
from datetime import UTC, datetime

import psycopg2
import pyotp
from cryptography.fernet import Fernet

NAMES = ("e2e", "e2e_scn", "e2e_night")


def code(username: str, name: str, mode: str) -> str:
    from scenario_db import SERVER

    if name not in NAMES:
        raise ValueError("Требуется база сценария")
    cipher = Fernet(os.environ["E2E_FACTOR_" + name])
    with (
        psycopg2.connect(SERVER.replace("postgresql+psycopg2:", "postgresql:") + "/butler_scn_" + name) as db,
        db.cursor() as cursor,
    ):
        cursor.execute(
            "INSERT INTO user_factors(user_id,secret) SELECT id,%s FROM users WHERE username=%s ON CONFLICT DO NOTHING",
            (cipher.encrypt(pyotp.random_base32().encode()).decode(), username),
        )
        cursor.execute(
            "SELECT secret FROM user_factors f JOIN users u ON f.user_id=u.id WHERE username=%s", (username,)
        )
        if mode == "candidate":
            cursor.execute(
                "SELECT candidate FROM factor_challenges f JOIN users u ON f.user_id=u.id "
                "WHERE username=%s AND purpose='replace'",
                (username,),
            )
        generator = pyotp.TOTP(cipher.decrypt(cursor.fetchone()[0]).decode())
        cursor.execute("SELECT step FROM e2e_clock FOR UPDATE")
        step = cursor.fetchone()[0] + 1
        if mode == "zero":
            while not generator.generate_otp(step).startswith("0"):
                step += 1
        cursor.execute("UPDATE e2e_clock SET step=%s", (step,))
        return generator.generate_otp(step)


if __name__ == "__main__":
    print(code(sys.argv[1], sys.argv[2], sys.argv[3]))
else:
    from sqlalchemy import text

    from app.core.db import engine
    from app.modules.access.application import factors
    from app.modules.access.interface import recovery

    if engine.url.database not in {"butler_scn_" + name for name in NAMES}:
        raise RuntimeError("Требуется база сценария")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE e2e_clock AS SELECT floor(extract(epoch FROM now())/30)::bigint AS step"))

    def clock() -> datetime:
        with engine.connect() as connection:
            return datetime.fromtimestamp(connection.scalar(text("SELECT step FROM e2e_clock")) * 30, UTC)

    factors.clock = clock
    recovery.now = clock
    if os.getenv("BUTLER_COVERAGE_STATIC"):
        from e2e_coverage_app import app as app
    else:
        from app.main import app as app
