"""Проверка текущей версии назначения для уведомления."""
from ..ports.store import AssignmentReader


def assignment_is_current(store: AssignmentReader, task_id: int, assignee_id: int, assignment_id: int | None) -> bool:
    """Смена статуса и комментарии оставляют поколение назначения прежним."""
    if assignment_id is None:
        return False
    return store.is_current(task_id, assignee_id, assignment_id)
