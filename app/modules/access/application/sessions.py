"""Управление собственными сеансами и административными ограничениями."""

from datetime import datetime

from app.core.errors import Forbidden
from app.core.operation import Commit, atomic
from app.core.principal import Principal, SessionLimitReached
from app.core.role_policy import is_personal_admin

from .contacts import store


def check(db: Commit, p: Principal, admin: bool = False) -> None:
    if p.impersonated:
        raise Forbidden("Выйдите из режима сотрудника")
    store(db).lock_actor(p)
    if admin and not is_personal_admin(p):
        raise Forbidden("Требуется администратор")


def sessions(db: Commit, p: Principal, now: datetime) -> list[dict]:
    check(db, p)
    return store(db).sessions(p, now)


@atomic(store)
def modify(db: Commit, p: Principal, action: str, now: datetime, session_id: int | None = None) -> None:
    repo = store(db)
    if action == "activity":
        repo.lock_actor(p)
    else:
        check(db, p)
    repo.modify(p, action, session_id, now)
    if action != "activity":
        repo.audit(p, "session_" + action, f"user:{p.user.id}", {"session_id": session_id})


@atomic(store)
def replace(db: Commit, token: str, session_id: int, now: datetime) -> str | SessionLimitReached:
    repo = store(db)
    return repo.replace(token, session_id, now)


def get_limits(db: Commit, p: Principal) -> dict:
    check(db, p, True)
    return store(db).read_limits()


@atomic(store)
def save_limits(db: Commit, p: Principal, values: dict[str, int | None], now: datetime) -> dict:
    check(db, p, True)
    repo = store(db)
    repo.save_limits(values, now)
    repo.audit(p, "security_limits", "security", values)
    return values
