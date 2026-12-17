"""Сессии входа в базе (ADR-0013, раздел 8): открыть, найти по токену, отозвать.

Токен — случайная строка в cookie; в таблице user_sessions лежит только его SHA-256. Срок жизни
фиксированный (``session_ttl_hours``). Отзыв — удаление записи: одной сессии (смена режима «как
сотрудник») или всех сессий пользователя (выход, смена пароля, увольнение, удаление). Просроченные
записи удаляются при открытии новой сессии — таблица не растёт.
"""
from __future__ import annotations

import datetime as dt
import hashlib

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .config import settings
from .identity import UserSession
from .principal import Account, Principal
from .security import new_session_token, token_digest
from .time import now


def session_context(token: str) -> str:
    """Отпечаток для сравнения сессий. Для доступа используется токен из cookie."""
    return hashlib.sha256(f"butler:auth-context:v1:{token}".encode()).hexdigest()


def open_session(db: Session, user: Account, employee_id: int | None, impersonated: bool = False, *, verified_at: dt.datetime) -> str:
    """Новая сессия пользователя; возвращает токен для cookie. Коммитит вызывающий."""
    moment = now()
    db.execute(delete(UserSession).where(UserSession.expires_at < moment))
    token = new_session_token()
    db.add(UserSession(user_id=user.id, token_hash=token_digest(token), employee_id=employee_id,
                       impersonated=impersonated, factor_verified_at=verified_at, created_at=moment,
                       expires_at=moment + dt.timedelta(hours=settings.session_ttl_hours)))
    return token


def find_session(db: Session, token: str) -> UserSession | None:
    """Действующая сессия по токену из cookie либо None (нет записи или срок вышел)."""
    row = db.scalar(select(UserSession).where(UserSession.token_hash == token_digest(token)))
    if row is None or row.factor_verified_at is None or row.expires_at < now():
        return None
    return row


def revoke_user_sessions(db: Session, user_id: int) -> None:
    """Завершить все сессии пользователя на всех устройствах. Коммитит вызывающий."""
    db.execute(delete(UserSession).where(UserSession.user_id == user_id))


def revoke_session(db: Session, session_id: int) -> None:
    """Завершить одну сессию. Коммитит вызывающий."""
    db.execute(delete(UserSession).where(UserSession.id == session_id))


class SessionLimitReached(Exception):
    def __init__(self, token:str,sessions:list[dict]) -> None:
        self.token=token
        self.sessions=sessions


def issue_verified(db:Session,principal:Principal,verified_at:dt.datetime,challenge_expires_at:dt.datetime)->str:
    return open_session(db,principal.user,principal.employee.id if principal.employee else None,verified_at=verified_at)
