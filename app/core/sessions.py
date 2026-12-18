"""Сессии входа в базе (ADR-0013, раздел 8): открыть, найти по токену, отозвать.

Токен — случайная строка в cookie; в таблице user_sessions лежит только его SHA-256. Срок жизни
фиксированный (``session_ttl_hours``). Отзыв — удаление записи: одной сессии (смена режима «как
сотрудник») или всех сессий пользователя (выход, смена пароля, увольнение, удаление). Просроченные
записи удаляются при открытии новой сессии — таблица не растёт.
"""

from __future__ import annotations

import datetime as dt
import hashlib
from math import ceil

from sqlalchemy import delete, select, text
from sqlalchemy.orm import Session

from .audit import audit
from .config import settings
from .errors import Conflict, Forbidden
from .identity import SecurityGrant, SecurityLimits, User, UserSession
from .principal import Account, Principal, SessionLimitReached
from .security import new_session_token, token_digest
from .time import now


def session_context(token: str) -> str:
    """Отпечаток для сравнения сессий. Для доступа используется токен из cookie."""
    return hashlib.sha256(f"butler:auth-context:v1:{token}".encode()).hexdigest()


def open_session(
    db: Session,
    user: Account,
    employee_id: int | None,
    impersonated: bool = False,
    *,
    verified_at: dt.datetime,
    expires_at: dt.datetime | None = None,
) -> str:
    """Новая сессия пользователя; возвращает токен для cookie. Коммитит вызывающий."""
    moment = now()
    deadline = moment + dt.timedelta(hours=limits(db).hours)
    if expires_at is not None:
        deadline = min(deadline, expires_at)
    db.info["session_seconds"] = max(0, int((deadline - moment).total_seconds()))
    db.execute(delete(UserSession).where(UserSession.expires_at < moment))
    token = new_session_token()
    db.add(
        UserSession(
            user_id=user.id,
            token_hash=token_digest(token),
            employee_id=employee_id,
            impersonated=impersonated,
            created_at=moment,
            last_activity_at=moment,
            factor_verified_at=verified_at,
            expires_at=deadline,
        )
    )
    return token


def find_session(db: Session, token: str) -> UserSession | None:
    """Действующая сессия по токену из cookie либо None (нет записи или срок вышел)."""
    moment = now()
    result = db.execute(
        select(UserSession, SecurityLimits.idle_minutes)
        .outerjoin(SecurityLimits, SecurityLimits.id == 1)
        .where(UserSession.token_hash == token_digest(token), UserSession.factor_verified_at.is_not(None),
               UserSession.expires_at > moment)
    ).one_or_none()
    if result is None:
        return None
    row, idle = result
    if idle is not None and row.last_activity_at + dt.timedelta(minutes=idle) <= moment:
        return None
    return row


def revoke_user_sessions(db: Session, user_id: int) -> None:
    """Завершить все сессии пользователя на всех устройствах. Коммитит вызывающий."""
    db.execute(delete(UserSession).where(UserSession.user_id == user_id))


def revoke_session(db: Session, session_id: int) -> None:
    """Завершить одну сессию. Коммитит вызывающий."""
    db.execute(delete(UserSession).where(UserSession.id == session_id))


def limits(db: Session) -> SecurityLimits:
    return db.get(SecurityLimits, 1) or SecurityLimits(
        id=1,
        hours=settings.session_ttl_hours,
        idle_minutes=None,
        devices=None,
        pair_attempts=10,
        ip_attempts=50,
        code_attempts=5,
    )


def active_sessions(db: Session, uid: int, moment: dt.datetime) -> list[UserSession]:
    idle = limits(db).idle_minutes
    stmt = select(UserSession).where(
        UserSession.user_id == uid, UserSession.factor_verified_at.is_not(None), UserSession.expires_at > moment
    )
    if idle is not None:
        stmt = stmt.where(UserSession.last_activity_at > moment - dt.timedelta(minutes=idle))
    return list(db.scalars(stmt.order_by(UserSession.id).execution_options(populate_existing=True)))


def session_list(db: Session, p: Principal, moment: dt.datetime) -> list[dict]:
    return [
        {
            "id": row.id,
            "created_at": row.created_at,
            "last_activity_at": row.last_activity_at,
            "expires_at": row.expires_at,
            "current": row.id == p.session_id,
            "impersonated": row.impersonated,
        }
        for row in active_sessions(db, p.user.id, moment)
    ]


def issue_verified(
    db: Session, principal: Principal, verified_at: dt.datetime, challenge_expires_at: dt.datetime
) -> str | SessionLimitReached:
    uid = principal.user.id
    user = db.get(User, uid, with_for_update={"key_share": True}, populate_existing=True)
    if not user or not user.is_active or challenge_expires_at <= verified_at:
        raise Forbidden("Вход недоступен")
    maximum = limits(db).devices
    db.execute(delete(SecurityGrant).where(SecurityGrant.user_id == uid, SecurityGrant.purpose == "replace"))
    if maximum and len(active_sessions(db, uid, verified_at)) >= maximum:
        token = new_session_token()
        db.add(
            SecurityGrant(
                user_id=uid,
                digest=token_digest(token),
                purpose="replace",
                expires_at=challenge_expires_at,
                code_until=verified_at,
            )
        )
        sessions = session_list(db, principal, verified_at)
        return SessionLimitReached(token, sessions, ceil((challenge_expires_at - verified_at).total_seconds()))
    return open_session(db, user, user.employee_id, verified_at=verified_at)


def replace_verified(db: Session, token: str, session_id: int, moment: dt.datetime) -> str | SessionLimitReached:
    digest = token_digest(token)
    uid = db.scalar(select(SecurityGrant.user_id).where(SecurityGrant.digest == digest))
    user = db.scalar(select(User).where(User.id == uid).with_for_update(key_share=True).execution_options(populate_existing=True))
    grant = db.get(SecurityGrant, digest, populate_existing=True)
    if (
        not user
        or not user.is_active
        or not grant
        or grant.purpose != "replace"
        or not grant.code_until
        or grant.user_id != user.id
        or grant.expires_at <= moment
    ):
        raise Conflict("Повторите вход")
    rows = active_sessions(db, user.id, moment)
    maximum = limits(db).devices
    if not any(r.id == session_id for r in rows):
        raise Conflict("Проверьте список сеансов")
    revoke_session(db, session_id)
    principal = Principal(user, None)
    if maximum and len(rows) > maximum:
        # Каждый выбор одноразовый. Срок допуска и момент проверки второго фактора не меняются.
        next_token = new_session_token()
        grant.digest = token_digest(next_token)
        audit(db, principal, "session_revoke", f"user:{user.id}", {"session_id": session_id})
        return SessionLimitReached(next_token, session_list(db, principal, moment),
                                   ceil((grant.expires_at - moment).total_seconds()))
    db.delete(grant)
    audit(db, principal, "session_replace", f"user:{user.id}", {"session_id": session_id})
    return open_session(db, user, user.employee_id, verified_at=grant.code_until)


def block_access(db: Session, user_id: int, employee_id: int) -> None:
    db.scalar(select(User.id).where(User.id == user_id).with_for_update(key_share=True))
    db.execute(delete(SecurityGrant).where(SecurityGrant.user_id == user_id))
    db.execute(
        delete(UserSession).where(
            (UserSession.user_id == user_id)
            | (UserSession.impersonated.is_(True) & (UserSession.employee_id == employee_id))
        )
    )
    db.execute(text("DELETE FROM factor_challenges WHERE user_id=:uid"), {"uid": user_id})
