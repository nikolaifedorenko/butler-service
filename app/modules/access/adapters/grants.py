import secrets
from datetime import datetime, timedelta

from sqlalchemy import delete, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.auth_guards import can_manage_user
from app.core.config import settings
from app.core.errors import Conflict, Forbidden, TooManyRequests
from app.core.identity import FactorChallenge, SecurityContact, SecurityGrant, SecurityLimits, User, UserSession
from app.core.permissions import principal_permissions
from app.core.principal import Principal, SessionLimitReached
from app.core.role_policy import is_personal_admin
from app.core.security import hash_password, new_session_token, token_digest, verify_password
from app.core.sessions import active_sessions, limits, replace_verified, session_list

from ..ports.grants import DeliveryError, Grant
from .auth import SqlAuthStore
from .delivery import Delivery, link
from .factors import SqlFactorStore


class SqlGrants(SqlAuthStore):
    def __init__(self, db: Session) -> None:
        super().__init__(db)
        self.transport = Delivery(db)

    def target(self, actor: Principal, employee_id: int, invite: bool = False) -> User:
        users = list(
            self.db.scalars(
                select(User)
                .where((User.id == actor.user.id) | (User.employee_id == employee_id))
                .order_by(User.id)
                .with_for_update(key_share=True)
                .execution_options(populate_existing=True)
            )
        )
        target = next((u for u in users if u.employee_id == employee_id), None)
        if (
            actor.impersonated
            or not actor.user.is_active
            or not target
            or not target.is_active
            or target.id == actor.user.id
            or (invite and "employees.invite" not in principal_permissions(self.db, actor))
            or (not invite and not is_personal_admin(actor))
        ):
            raise Forbidden("Операция недоступна")
        can_manage_user(self.db, actor, target)
        return target

    def create_grant(
        self, uid: int, purpose: str, until: datetime, version: int = 0, personal: bool = False
    ) -> tuple[str, SecurityGrant]:
        token = new_session_token()
        grant = SecurityGrant(
            user_id=uid,
            purpose=purpose,
            digest=token_digest(token),
            version=version,
            personal=personal,
            expires_at=until,
        )
        self.db.add(grant)
        self.db.flush()
        return token, grant

    def lookup(self, token: str, purposes: tuple[str, ...], now: datetime) -> tuple[User, SecurityGrant]:
        digest = token_digest(token)
        uid = self.db.scalar(select(SecurityGrant.user_id).where(SecurityGrant.digest == digest))
        user = self.db.scalar(
            select(User)
            .where(User.id == uid)
            .with_for_update(key_share=True)
            .execution_options(populate_existing=True)
        )
        grant = self.db.get(SecurityGrant, digest, populate_existing=True)
        if (
            not user
            or not user.is_active
            or not user.employee_id
            or not grant
            or grant.user_id != user.id
            or grant.purpose not in purposes
            or grant.expires_at <= now
        ):
            raise Conflict("Заявка недействительна")
        return user, grant

    def consume(self, digest: str, purpose: str, now: datetime) -> int:
        uid = self.db.scalar(
            delete(SecurityGrant)
            .where(SecurityGrant.digest == digest, SecurityGrant.purpose == purpose, SecurityGrant.expires_at > now)
            .returning(SecurityGrant.user_id)
        )
        if uid is None:
            raise Conflict("Заявка недействительна")
        return uid

    def revoke(self, uid: int, *purposes: str) -> None:
        stmt = delete(SecurityGrant).where(SecurityGrant.user_id == uid)
        if purposes:
            stmt = stmt.where(SecurityGrant.purpose.in_(purposes))
        self.db.execute(stmt)

    def contact(self, uid: int, channel: str, create: bool = False) -> SecurityContact:
        row = self.db.get(SecurityContact, (uid, channel), populate_existing=True)
        if not row:
            if not create:
                raise Conflict("Контакт не найден")
            row = SecurityContact(user_id=uid, channel=channel, version=0)
            self.db.add(row)
        return row

    def verify(self, uid: int, channel: str, value: str, now: datetime) -> bool:
        row = self.contact(uid, channel)
        try:
            with self.db.begin_nested():
                row.value = value
                row.verified_at = now
                self.db.flush()
        except IntegrityError:
            return False
        return True

    def email(self, address: str, purpose: str, token: str) -> None:
        try:
            url = link(settings.security_origin, purpose, token)
        except ValueError:
            raise DeliveryError() from None
        self.transport.send_email(address, url)

    def send_telegram(self, chat_id: int, code: str) -> None:
        self.transport.send_telegram(chat_id, code)

    def set_code(self, grant: Grant, now: datetime) -> str:
        code = f"{secrets.randbelow(100_000_000):08}"
        grant.code_hash = hash_password(code)
        grant.code_until = min(grant.expires_at, now + timedelta(minutes=15))
        return code

    def check_code(self, grant: Grant, code: str, now: datetime) -> None:
        attempts = SqlFactorStore(self.db)
        if attempts.limited(grant.user_id, "invite", now - timedelta(minutes=5)):
            raise TooManyRequests("Превышен лимит попыток")
        if (
            not grant.code_hash
            or not grant.code_until
            or grant.code_until <= now
            or not verify_password(code, grant.code_hash)
        ):
            attempts.failure(grant.user_id, "invite", now)
            raise Conflict("Код недействителен")

    def cancel_invite(self, uid: int) -> None:
        self.revoke(uid, "invite")
        self.db.execute(
            delete(FactorChallenge).where(FactorChallenge.user_id == uid, FactorChallenge.purpose == "invite_setup")
        )

    def has_factor(self, uid: int) -> bool:
        return bool(self.db.scalar(text("SELECT EXISTS(SELECT FROM user_factors WHERE user_id=:uid)"), {"uid": uid}))

    def lock_actor(self, p: Principal) -> None:
        user = self.db.get(User, p.user.id, with_for_update={"key_share": True}, populate_existing=True)
        if not user or not user.is_active:
            raise Forbidden("Нет доступа")

    def sessions(self, p: Principal, now: datetime) -> list[dict]:
        return session_list(self.db, p, now)

    def modify(self, p: Principal, action: str, session_id: int | None, now: datetime) -> None:
        rows = active_sessions(self.db, p.user.id, now)
        if not any(r.id == p.session_id for r in rows):
            raise Forbidden("Сеанс завершён")
        if action == "revoke" and not any(r.id == session_id for r in rows):
            raise Conflict("Сеанс не найден")
        for row in rows:
            if action == "activity" and row.id == p.session_id:
                row.last_activity_at = now
            if (action == "others" and row.id != p.session_id) or (action == "revoke" and row.id == session_id):
                self.db.delete(row)

    def replace(self, token: str, session_id: int, now: datetime) -> str | SessionLimitReached:
        return replace_verified(self.db, token, session_id, now)

    def read_limits(self) -> dict:
        row = limits(self.db)
        return {
            k: getattr(row, k)
            for k in ("hours", "idle_minutes", "devices", "pair_attempts", "ip_attempts", "code_attempts")
        }

    def save_limits(self, values: dict[str, int | None], now: datetime) -> None:
        from sqlalchemy.dialects.postgresql import insert

        # Сериализовать также первую настройку, когда строки параметров ещё нет.
        self.db.execute(insert(SecurityLimits).values(id=1, **values).on_conflict_do_nothing())
        row = self.db.get_one(SecurityLimits, 1, with_for_update=True, populate_existing=True)
        idle = row.idle_minutes
        if idle is not None:
            self.db.execute(delete(UserSession).where(UserSession.last_activity_at <= now - timedelta(minutes=idle)))
        for name, value in values.items():
            setattr(row, name, value)

    def consume_decision(self, uid: int, actor_id: int, personal: bool, now: datetime) -> None:
        g = SecurityGrant
        if not self.db.scalar(
            delete(g)
            .where(
                g.purpose == "decision",
                g.user_id == uid,
                g.version == actor_id,
                g.personal == personal,
                g.expires_at > now,
            )
            .returning(g.user_id)
        ):
            raise Conflict("Повторите проверку личности")

    def request_recovery(self, username: str) -> None:
        from app.core.audit import audit

        uid = self.db.scalar(select(User.id).where(User.username == username.strip().lower()))
        audit(self.db, None, "recovery_request", f"user:{uid}" if uid else "unknown")
