"""Вход исполнителя уведомлений о назначении."""
from sqlalchemy.orm import Session

from ..application import notifications
from . import providers


def deliver_task_assignment(db: Session, payload: dict) -> None:
    notifications.deliver_task_assignment(providers.resources(db), payload)
