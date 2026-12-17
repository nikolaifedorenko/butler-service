from datetime import datetime
from io import BytesIO

import pyotp
import qrcode
from cryptography.fernet import Fernet
from qrcode.image.svg import SvgPathImage
from sqlalchemy import update

from app.core.db import affected_rows
from app.core.identity import UserFactor

from ..domain.factors import interval, valid_code
from .auth import SqlAuthStore


class FactorCrypto:
    def __init__(self, key: str) -> None:
        try:
            self.box = Fernet(key)
        except ValueError:
            raise ValueError("Требуется корректный FACTOR_ENCRYPTION_KEY") from None

    def encrypt(self, key: str) -> str:
        return self.box.encrypt(key.encode()).decode()

    def decrypt(self, value: str) -> str:
        return self.box.decrypt(value.encode()).decode()

    def match(self, secret: str, code: str, now: datetime) -> int | None:
        if valid_code(code) and pyotp.TOTP(secret).verify(code, for_time=now):
            return interval(now)
        return None

    def generate(self) -> str:
        return self.encrypt(pyotp.random_base32())

    def setup(self, value: str, username: str) -> dict[str, str]:
        key = self.decrypt(value)
        uri = pyotp.TOTP(key).provisioning_uri(name=username, issuer_name="Butler Service")
        data = BytesIO()
        qrcode.make(uri, image_factory=SvgPathImage).save(data)
        return {"qr_svg": data.getvalue().decode(), "manual_key": key}


class SqlFactorStore(SqlAuthStore):
    def consume_step(self, user_id: int, step: int) -> bool:
        return (
            affected_rows(
                self.db.execute(
                    update(UserFactor)
                    .where(
                        UserFactor.user_id == user_id, UserFactor.last_step.is_(None) | (UserFactor.last_step < step)
                    )
                    .values(last_step=step)
                )
            )
            == 1
        )
