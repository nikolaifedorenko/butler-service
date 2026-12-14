"""Транзакционная постановка и доставка личных Web Push о новых назначениях."""
from __future__ import annotations

import logging
from collections.abc import Callable

from app.core.time import now
from app.modules.jobs.application.queue import enqueue
from app.modules.jobs.ports.queue import JobWriter

from ..adapters.webpush import TransientPushError, UnsafeAddress, send_push
from ..ports.store import PushStore
from .config import push_config
from .subscriptions import has_task_access

ASSIGNMENT_JOB = "task_assignment_push"
log = logging.getLogger("uvicorn.error")
type AssignmentIsCurrent = Callable[[int, int, int | None], bool]


def enqueue_assignment(store: PushStore, writer: JobWriter, task_id: int, assignee_id: int, *, assignment_id: int | None = None) -> int:
    """Поставить по задаче на действующее устройство, сохранив транзакцию назначения открытой."""
    config = push_config()
    if config is None:
        return 0
    devices = store.devices(assignee_id, config.public_key, now())
    for device in devices:
        enqueue(writer, ASSIGNMENT_JOB, {
            "task_id": task_id, "assignee_id": assignee_id, "assignment_id": assignment_id,
            "subscription_id": device.id, "session_id": device.session_id,
        }, commit=False, subject_id=task_id)
    return len(devices)


def deliver_assignment(store: PushStore, payload: dict, *, assignment_is_current: AssignmentIsCurrent) -> None:
    """Воркер задач передаёт проверку действующего назначения из модуля «Задачи»."""
    config = push_config()
    if config is None:
        return
    task_id = payload["task_id"]
    assignee_id = payload["assignee_id"]
    device = store.lock_recipient(assignee_id, config.public_key, now(), payload["subscription_id"],
                                  payload["session_id"])
    if device is None:
        return
    if not has_task_access(store, device.user_id, device.role):
        return
    if not assignment_is_current(task_id, assignee_id, payload["assignment_id"]):
        return
    try:
        status = send_push(device.endpoint, device.p256dh, device.auth, config, task_id)
    except (UnsafeAddress, ValueError):
        log.warning("Web Push: адрес или ключ подписки не прошёл проверку")
        return
    if status in (404, 410):
        store.delete_locked()
    elif status in (408, 429) or status >= 500:
        raise TransientPushError(f"Временный отказ push-службы (HTTP {status})")
    elif not 200 <= status < 300:
        log.warning("Web Push: push-служба отклонила запрос (HTTP %d)", status)
