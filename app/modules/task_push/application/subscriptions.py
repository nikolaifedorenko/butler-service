"""Регистрация устройства в собственной действующей сессии."""
from __future__ import annotations

from sqlalchemy import delete
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.auth import Principal
from app.core.db import transactional
from app.core.errors import Conflict, Forbidden, ServiceError, Validation
from app.core.permissions import effective_permissions

from ..adapters.orm import PushSubscription
from ..domain.validation import push_endpoint, subscription_keys
from .config import push_config


class PushUnavailable(ServiceError):
    status_code = 503


def eligible(principal: Principal) -> bool:
    employee = principal.employee
    return bool(not principal.impersonated and principal.session_id is not None and employee and employee.active
                and employee.deleted_at is None and principal.user.employee_id == employee.id)


def has_task_access(db: Session, user_id: int, role: str) -> bool:
    return bool({"tasks.view", "tasks.assign"} & effective_permissions(db, user_id, role))


def _owner(principal: Principal) -> tuple[int, int, int]:
    session_id = principal.session_id
    employee_id = principal.user.employee_id
    if session_id is None or employee_id is None or not eligible(principal):
        raise Forbidden("Подпиской можно управлять в собственной учётной записи сотрудника")
    return principal.user.id, employee_id, session_id


@transactional
def subscribe(db: Session, principal: Principal, endpoint: str, p256dh: str, auth: str) -> None:
    user_id, employee_id, session_id = _owner(principal)
    config = push_config()
    if config is None:
        raise PushUnavailable("Push-уведомления недоступны")
    if not has_task_access(db, user_id, principal.user.role):
        raise Forbidden("Для подписки требуется доступ к задачам")
    try:
        push_endpoint(endpoint)
        subscription_keys(p256dh, auth)
    except ValueError:
        raise Validation("Некорректная подписка Web Push") from None

    device = {"session_id": session_id, "p256dh": p256dh, "auth": auth, "vapid_public_key": config.public_key}
    stmt = insert(PushSubscription).values(endpoint=endpoint, user_id=user_id, employee_id=employee_id, **device)
    accepted = db.scalar(stmt.on_conflict_do_update(
        index_elements=[PushSubscription.endpoint],
        set_=device,
        where=(PushSubscription.user_id == user_id) & (PushSubscription.employee_id == employee_id),
    ).returning(PushSubscription.id))
    if accepted is None:
        raise Conflict("Это устройство уже связано с другой учётной записью")


@transactional
def unsubscribe(db: Session, principal: Principal, endpoint: str) -> None:
    user_id, employee_id, session_id = _owner(principal)
    db.execute(delete(PushSubscription).where(
        PushSubscription.endpoint == endpoint,
        PushSubscription.user_id == user_id,
        PushSubscription.employee_id == employee_id,
        PushSubscription.session_id == session_id,
    ))
