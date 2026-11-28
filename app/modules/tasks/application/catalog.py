"""Общие модели и текущая версия назначения для уведомлений."""
from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..adapters.orm import Task, TaskEvent


def assignment_is_current(db: Session, task_id: int, assignee_id: int, assignment_id: int | None) -> bool:
    """Смена статуса и комментарии оставляют поколение назначения прежним."""
    if assignment_id is None:
        return False
    latest = select(func.max(TaskEvent.id)).where(
        TaskEvent.task_id == task_id,
        TaskEvent.kind.in_(("created", "assigned")),
    ).scalar_subquery()
    return db.scalar(select(Task.id).where(Task.id == task_id, Task.assignee_id == assignee_id,
                                           latest == assignment_id)) is not None
