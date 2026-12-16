"""Транзакционная постановка и доставка личных Web Push о новых назначениях."""
from __future__ import annotations

import logging
from collections.abc import Callable

from pydantic import BaseModel, ConfigDict, PositiveInt

from app.core.time import now
from app.modules.jobs.application.queue import enqueue
from app.modules.jobs.ports.queue import JobWriter

from ..ports.delivery import TransientPushError, UnsafeAddress
from ..ports.store import PushStore
from .config import push_config
from .subscriptions import has_task_access

ASSIGNMENT_JOB = "task_assignment_push"
log = logging.getLogger("uvicorn.error")
type AssignmentIsCurrent = Callable[[int, int, int | None], bool]


class AssignmentPush(BaseModel):
    """Формат сохранённого задания. Без номера события актуальность не подтверждается."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True, hide_input_in_errors=True)

    task_id: PositiveInt
    assignee_id: PositiveInt
    assignment_id: PositiveInt | None
    subscription_id: PositiveInt
    session_id: PositiveInt


def enqueue_assignment(store: PushStore, writer: JobWriter, task_id: int, assignee_id: int, *, assignment_id: int | None = None) -> int:
    """Поставить по задаче на действующее устройство, сохранив транзакцию назначения открытой."""
    config = push_config()
    if config is None:
        return 0
    devices = store.devices(assignee_id, config.public_key, now())
    for device in devices:
        job = AssignmentPush(task_id=task_id, assignee_id=assignee_id, assignment_id=assignment_id,
                             subscription_id=device.id, session_id=device.session_id)
        enqueue(writer, ASSIGNMENT_JOB, job.model_dump(), commit=False, subject_id=job.task_id)
    return len(devices)


def deliver_assignment(store: PushStore, payload: AssignmentPush | dict[str, object], *, assignment_is_current: AssignmentIsCurrent) -> None:
    """Воркер задач передаёт проверку действующего назначения из модуля «Задачи»."""
    config = push_config()
    if config is None:
        return
    job = AssignmentPush.model_validate(payload)
    device = store.lock_recipient(job.assignee_id, config.public_key, now(), job.subscription_id, job.session_id)
    if device is None:
        return
    if not has_task_access(store, device.user_id, device.role):
        return
    if not assignment_is_current(job.task_id, job.assignee_id, job.assignment_id):
        return
    try:
        status = config.send(device.endpoint, device.p256dh, device.auth, job.task_id)
    except (UnsafeAddress, ValueError):
        log.warning("Web Push: адрес или ключ подписки не прошёл проверку")
        return
    if status in (404, 410):
        store.delete_locked()
    elif status in (408, 429) or status >= 500:
        raise TransientPushError(f"Временный отказ push-службы (HTTP {status})")
    elif not 200 <= status < 300:
        log.warning("Web Push: push-служба отклонила запрос (HTTP %d)", status)
