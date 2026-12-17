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
