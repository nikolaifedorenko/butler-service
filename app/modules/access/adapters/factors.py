from datetime import datetime, timedelta
from io import BytesIO

import pyotp
from cryptography.fernet import Fernet
from sqlalchemy import delete, func, select, text, update

import qrcode
from app.core.db import SessionLocal, affected_rows
from app.core.errors import Forbidden
from app.core.identity import FactorAttempt, FactorBackupCode, FactorChallenge, OwnerRecovery, User, UserFactor
from app.core.principal import Principal, SessionLimitReached
from app.core.roles import ROLE_ADMIN
from app.core.sessions import limits
from qrcode.image.svg import SvgPathImage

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
    def issue_verified(self, p: Principal, now: datetime, expires_at: datetime) -> str | SessionLimitReached:
        from app.core.sessions import issue_verified

        return issue_verified(self.db, p, now, expires_at)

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

    def lock(self, user_id: int) -> Principal:
        user = self.db.get(User, user_id, with_for_update={"key_share": True}, populate_existing=True)
        if not user or not user.is_active:
            raise Forbidden("Нет доступа")
        return Principal(user, self.employee(user.employee_id) if user.employee_id else None)

    def owner(self, user_id: int) -> OwnerRecovery | None:
        return self.db.scalar(select(OwnerRecovery).where(OwnerRecovery.user_id == user_id).with_for_update())

    def sole_owner(self) -> Principal:
        self.db.execute(text("LOCK TABLE users IN SHARE ROW EXCLUSIVE MODE"))
        ids = self.db.scalars(select(User.id).where(User.role == ROLE_ADMIN)).all()
        if len(ids) != 1 or not self.owner(ids[0]):
            raise Forbidden("Требуется единственный исходный администратор")
        return self.lock(ids[0])

    def challenge(self, digest: str) -> FactorChallenge | None:
        return self.db.get(FactorChallenge, digest, populate_existing=True)

    def add(self, digest: str, user_id: int, role: str, purpose: str, expires_at: datetime) -> None:
        self.db.add(
            FactorChallenge(token_hash=digest, user_id=user_id, role=role, purpose=purpose, expires_at=expires_at)
        )

    def clear(self, user_id: int, include_activation: bool = False) -> None:
        query = delete(FactorChallenge).where(FactorChallenge.user_id == user_id)
        if not include_activation:
            query = query.where(FactorChallenge.purpose != "activation_code")
        self.db.execute(query)

    def secret(self, user_id: int) -> str | None:
        return self.db.scalar(select(UserFactor.secret).where(UserFactor.user_id == user_id))

    def replace(self, user_id: int, value: str | None, step: int | None) -> None:
        self.db.execute(delete(UserFactor).where(UserFactor.user_id == user_id))
        if value:
            self.db.add(UserFactor(user_id=user_id, secret=value, last_step=step))

    def backups(self, user_id: int, digests: list[str]) -> None:
        self.db.execute(delete(FactorBackupCode).where(FactorBackupCode.user_id == user_id))
        self.db.add_all(FactorBackupCode(user_id=user_id, digest=digest) for digest in digests)

    def spend(self, user_id: int, digest: str) -> bool:
        return (
            affected_rows(
                self.db.execute(
                    delete(FactorBackupCode).where(
                        FactorBackupCode.user_id == user_id, FactorBackupCode.digest == digest
                    )
                )
            )
            == 1
        )

    def limited(self, user_id: int, purpose: str, since: datetime) -> bool:
        return (
            self.db.scalar(
                select(func.count())
                .select_from(FactorAttempt)
                .where(FactorAttempt.user_id == user_id, FactorAttempt.purpose == purpose, FactorAttempt.ts > since)
            )
            or 0
        ) >= limits(self.db).code_attempts

    def failure(self, user_id: int, purpose: str, now: datetime) -> None:
        # Отдельная фиксация ошибки не должна сохранить изменения внешней операции.
        with SessionLocal.begin() as db:
            db.execute(delete(FactorAttempt).where(FactorAttempt.ts <= now - timedelta(seconds=300)))
            db.add(FactorAttempt(user_id=user_id, purpose=purpose, ts=now))
