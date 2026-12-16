"""Регистрация устройства в собственной действующей сессии."""
from __future__ import annotations

from app.core.errors import Conflict, Forbidden, ServiceError, Validation
from app.core.principal import Principal

from ..adapters.validation import push_endpoint, subscription_keys
from ..ports.store import PushStore
from .config import push_config


class PushUnavailable(ServiceError):
    status_code = 503


def eligible(principal: Principal) -> bool:
    employee = principal.employee
    return bool(not principal.impersonated and principal.session_id is not None and employee and employee.active
                and employee.deleted_at is None and principal.user.employee_id == employee.id)


def has_task_access(store: PushStore, user_id: int, role: str) -> bool:
    return "tasks.view" in store.permissions(user_id, role)


def _owner(principal: Principal) -> tuple[int, int, int]:
    session_id = principal.session_id
    employee_id = principal.user.employee_id
    if session_id is None or employee_id is None or not eligible(principal):
        raise Forbidden("Подпиской можно управлять в собственной учётной записи сотрудника")
    return principal.user.id, employee_id, session_id


def subscribe(store: PushStore, principal: Principal, endpoint: str, p256dh: str, auth: str) -> None:
    with store.transaction():
        user_id, employee_id, session_id = _owner(principal)
        config = push_config()
        if config is None:
            raise PushUnavailable("Push-уведомления недоступны")
        if not has_task_access(store, user_id, principal.user.role):
            raise Forbidden("Для подписки требуется доступ к задачам")
        try:
            push_endpoint(endpoint)
            subscription_keys(p256dh, auth)
        except ValueError:
            raise Validation("Некорректная подписка Web Push") from None

        if not store.register(user_id, employee_id, session_id, endpoint, p256dh, auth, config.public_key):
            raise Conflict("Это устройство уже связано с другой учётной записью")


def unsubscribe(store: PushStore, principal: Principal, endpoint: str) -> None:
    with store.transaction():
        user_id, employee_id, session_id = _owner(principal)
        store.revoke(user_id, employee_id, session_id, endpoint)
