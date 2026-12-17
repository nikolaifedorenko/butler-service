from datetime import UTC, datetime
from unittest import TestCase

from cryptography.fernet import Fernet, InvalidToken

from app.modules.access.adapters.factors import FactorCrypto


class CryptoTests(TestCase):
    def test_crypto(self):
        import pyotp

        for bad in ("", "invalid"):
            with self.assertRaises(ValueError):
                FactorCrypto(bad)
        crypto = FactorCrypto(Fernet.generate_key().decode())
        key = pyotp.random_base32()
        sealed = crypto.encrypt(key)
        self.assertEqual(crypto.decrypt(sealed), key)
        with self.assertRaises(InvalidToken):
            crypto.decrypt("x" + sealed[1:])
        generator = pyotp.TOTP(key)
        step = next(
            i
            for i in range(1000)
            if generator.generate_otp(i).startswith("0")
            and generator.generate_otp(i) != generator.generate_otp(i + 1)
        )
        code = generator.generate_otp(step)
        at = datetime.fromtimestamp(step * 30 + 29, UTC)
        self.assertEqual(crypto.match(key, code, at), step)
        for bad in [code[1:], "０" + code[1:], code + " ", code + "\n"]:
            self.assertIsNone(crypto.match(key, bad, at))
        self.assertIsNone(crypto.match(key, code, datetime.fromtimestamp(step * 30 + 30, UTC)))


def test_parallel_step(app_stack):
    import secrets
    from concurrent.futures import ThreadPoolExecutor

    from app.core.db import SessionLocal
    from app.core.identity import User, UserFactor
    from app.modules.access.adapters.factors import SqlFactorStore

    with SessionLocal.begin() as db:
        user = User(username=secrets.token_hex(12), password_hash="!")
        db.add(user)
        db.flush()
        uid = user.id
        db.add(UserFactor(user_id=uid, secret="!"))

    def consume(_):
        with SessionLocal.begin() as db:
            return SqlFactorStore(db).consume_step(uid, 100)

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(consume, range(2))) == [False, True]


def test_upgrade_and_replay(fresh_database, monkeypatch):
    from alembic import command
    from sqlalchemy import create_engine, text

    from app.bootstrap.schema_version import config
    from app.core import db as core_db
    from tests.conftest import rows

    engine = create_engine(fresh_database)
    monkeypatch.setattr(core_db, "engine", engine)
    try:
        cfg = config()
        command.upgrade(cfg, "0011_security_policy")
        with engine.begin() as connection:
            connection.execute(
                text("""INSERT INTO users(username,password_hash,role,is_active,created_at,password_changed_at)
              VALUES ('old','oldhash','admin',true,now(),now());
              INSERT INTO user_sessions(user_id,token_hash,impersonated,created_at,expires_at)
              SELECT id,'legacy',false,now(),now()+interval '1 hour' FROM users""")
            )
        command.upgrade(cfg, "0012_security_factor")
        assert rows(
            fresh_database,
            "SELECT username,password_hash,factor_verified_at FROM users JOIN owner_recovery ON users.id=owner_recovery.user_id JOIN user_sessions ON users.id=user_sessions.user_id",
        ) == [("old", "oldhash", None)]
    finally:
        engine.dispose()
