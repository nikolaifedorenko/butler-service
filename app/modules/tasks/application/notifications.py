"""Передача действующего назначения в очередь Web Push."""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.modules.task_push.application.assignment import deliver_assignment

from .catalog import assignment_is_current


def deliver_task_assignment(db: Session, payload: dict) -> None:
    deliver_assignment(db, payload, assignment_is_current=assignment_is_current)
