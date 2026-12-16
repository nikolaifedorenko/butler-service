"""Вход исполнителя уведомлений о назначении."""
from sqlalchemy.orm import Session

from app.modules.task_push.application.assignment import AssignmentPush

from ..application import notifications
from . import providers


def deliver_task_assignment(db: Session, payload: dict[str, object]) -> None:
    notifications.deliver_task_assignment(providers.resources(db), AssignmentPush.model_validate(payload))
