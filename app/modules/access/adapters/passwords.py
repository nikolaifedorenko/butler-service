from dataclasses import asdict, fields
from datetime import datetime

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.core.identity import PasswordHistory, PasswordPolicyRow, User
from app.core.passwords import PasswordPolicy


class SqlPasswordStore:
    def __init__(self, db: Session) -> None:
        self.db = db

    def policy(self, *, lock: bool = False) -> PasswordPolicy:
        q = select(PasswordPolicyRow).execution_options(populate_existing=True)
        row = self.db.scalars(q.with_for_update(read=True) if lock else q).one()
        return PasswordPolicy(**{f.name: getattr(row, f.name) for f in fields(PasswordPolicy)})

    def save(self, policy: PasswordPolicy) -> None:
        self.db.execute(update(PasswordPolicyRow).where(PasswordPolicyRow.id == 1).values(**asdict(policy)))

    def current(self, user_id: int, *, lock: bool) -> tuple[str | None, datetime]:
        user = self.db.get_one(User, user_id)
        # Не сбрасываем незаписанные изменения логина и роли из карточки.
        self.db.refresh(user, ["password_hash", "password_changed_at"], with_for_update=lock)
        return user.password_hash, user.password_changed_at

    def history(self, user_id: int, count: int) -> list[str]:
        return list(
            self.db.scalars(
                select(PasswordHistory.password_hash)
                .where(PasswordHistory.user_id == user_id)
                .order_by(PasswordHistory.id.desc())
                .limit(count)
            )
        )

    def replace(self, user_id: int, password_hash: str, now: datetime, count: int) -> None:
        user = self.db.get_one(User, user_id)
        if count and user.password_hash:
            self.db.add(PasswordHistory(user_id=user_id, password_hash=user.password_hash, replaced_at=now))
        user.password_hash = password_hash
        user.password_changed_at = now
        self.db.flush()
        obsolete = (
            select(PasswordHistory.id)
            .where(PasswordHistory.user_id == user_id)
            .order_by(PasswordHistory.id.desc())
            .offset(count)
        )
        self.db.execute(delete(PasswordHistory).where(PasswordHistory.id.in_(obsolete)))
