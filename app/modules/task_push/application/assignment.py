"""Транзакционная постановка и доставка личных Web Push о новых назначениях."""
from __future__ import annotations

import logging
from collections.abc import Callable

from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from app.core.identity import User, UserSession
from app.core.time import now
from app.modules.jobs.application.queue import enqueue
from app.modules.jobs.ports.queue import JobWriter
from app.modules.people.application import Employee

from ..adapters.orm import PushSubscription
from ..adapters.webpush import TransientPushError, UnsafeAddress, send_push
from .config import push_config
from .subscriptions import has_task_access

ASSIGNMENT_JOB = "task_assignment_push"
log = logging.getLogger("uvicorn.error")
type AssignmentIsCurrent = Callable[[Session, int, int, int | None], bool]


_job_writer: Callable[[Session], JobWriter]


def set_job_writer(factory: Callable[[Session], JobWriter]) -> None:
    global _job_writer
    _job_writer = factory


def _active_devices(assignee_id: int, public_key: str) -> Select[PushSubscription]:
    return (
        select(PushSubscription)
        .join(User, User.id == PushSubscription.user_id)
        .join(Employee, Employee.id == PushSubscription.employee_id)
        .join(UserSession, UserSession.id == PushSubscription.session_id)
        .where(
            PushSubscription.employee_id == assignee_id,
            PushSubscription.vapid_public_key == public_key,
            User.is_active.is_(True),
            User.employee_id == PushSubscription.employee_id,
            Employee.active.is_(True),
            Employee.deleted_at.is_(None),
            UserSession.impersonated.is_(False),
            UserSession.user_id == PushSubscription.user_id,
            UserSession.employee_id == PushSubscription.employee_id,
            UserSession.expires_at > now(),
        )
    )


def enqueue_assignment(db: Session, task_id: int, assignee_id: int, *, assignment_id: int | None = None) -> int:
    """Поставить по задаче на действующее устройство, сохранив транзакцию назначения открытой."""
    config = push_config()
    if config is None:
        return 0
    devices = list(db.scalars(_active_devices(assignee_id, config.public_key)))
    for device in devices:
        enqueue(_job_writer(db), ASSIGNMENT_JOB, {
            "task_id": task_id, "assignee_id": assignee_id, "assignment_id": assignment_id,
            "subscription_id": device.id, "session_id": device.session_id,
        }, commit=False, subject_id=task_id)
    return len(devices)


def deliver_assignment(db: Session, payload: dict, *, assignment_is_current: AssignmentIsCurrent) -> None:
    """Воркер задач передаёт проверку действующего назначения из модуля «Задачи»."""
    config = push_config()
    if config is None:
        return
    task_id = payload["task_id"]
    assignee_id = payload["assignee_id"]
    row = db.execute(
        _active_devices(assignee_id, config.public_key).add_columns(User.role).where(
            PushSubscription.id == payload["subscription_id"],
            PushSubscription.session_id == payload["session_id"],
        ).with_for_update(of=PushSubscription)
    ).one_or_none()
    if row is None:
        return
    device, role = row
    if not has_task_access(db, device.user_id, role):
        return
    if not assignment_is_current(db, task_id, assignee_id, payload["assignment_id"]):
        return
    try:
        status = send_push(device.endpoint, device.p256dh, device.auth, config, task_id)
    except (UnsafeAddress, ValueError):
        log.warning("Web Push: адрес или ключ подписки не прошёл проверку")
        return
    if status in (404, 410):
        db.delete(device)
    elif status in (408, 429) or status >= 500:
        raise TransientPushError(f"Временный отказ push-службы (HTTP {status})")
    elif not 200 <= status < 300:
        log.warning("Web Push: push-служба отклонила запрос (HTTP %d)", status)
