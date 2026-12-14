"""Задачи, источники и правила назначений в одной сессии PostgreSQL."""
from __future__ import annotations

from collections.abc import Iterable
from contextlib import AbstractContextManager
from dataclasses import asdict

from sqlalchemy import and_, delete, false, func, or_, select, text, true, update
from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import ColumnElement

from app.core.audit import audit
from app.core.auth import Principal
from app.core.db import affected_rows, transaction
from app.core.identity import Role, User
from app.modules.fund.application.locking import lock_module
from app.modules.guests.application.catalog import Guest
from app.modules.people.application.catalog import Employee
from app.modules.stays.application import mine
from app.modules.stays.application.catalog import Reservation

from ..ports.store import Event, Mine, NewTask, Pair, StayLink, TaskData, Team
from .orm import AssignmentRule, Task, TaskEvent


def _snapshot(task: Task) -> TaskData:
    return TaskData(
        id=task.id, title=task.title, description=task.description, status=task.status, revision=task.revision,
        due_at=task.due_at, assignee_id=task.assignee_id, author_user_id=task.author_user_id,
        author_employee_id=task.author_employee_id, author_name=task.author_name, source_kind=task.source_kind,
        source_guest_id=task.source_guest_id, source_reservation_id=task.source_reservation_id,
        source_event_date=task.source_event_date,
    )


def scope_filter(scope: Mine | Team) -> ColumnElement[bool]:
    if isinstance(scope, Mine):
        return Task.assignee_id == scope.employee_id if scope.employee_id is not None else false()
    if scope.manage_all:
        return true()
    authored = Task.author_user_id == scope.author_id
    if scope.impersonated:
        authored = and_(authored, Task.author_employee_id == scope.employee_id)
    return or_(authored, Task.assignee_id.in_(scope.targets))


class SqlTaskStore:
    def __init__(self, db: Session) -> None:
        self.db = db
        self._locked: dict[int, Task] = {}

    def transaction(self) -> AbstractContextManager[None]:
        return transaction(self.db)

    def assignable(self, *, manage_all: bool, role: str | None) -> dict[int, str]:
        stmt = select(Employee.id, Employee.full_name).where(Employee.active.is_(True), Employee.deleted_at.is_(None))
        if not manage_all:
            eligible_role = select(AssignmentRule.to_role).where(AssignmentRule.from_role == role)
            account = select(User.id).where(User.employee_id == Employee.id, User.is_active.is_(True),
                                            User.role.in_(eligible_role)).exists()
            stmt = stmt.where(account)
        return {wid: name for wid, name in self.db.execute(stmt.order_by(Employee.full_name, Employee.id))}

    def list_tasks(self, scope: Mine | Team, active_only: bool) -> list[tuple[TaskData, str]]:
        stmt = select(Task, Employee.full_name).join(Employee, Task.assignee_id == Employee.id).where(scope_filter(scope))
        if active_only:
            stmt = stmt.where(Task.status != "done")
        rows = self.db.execute(stmt.order_by(Task.status == "done", Task.due_at, Task.id))
        return [(_snapshot(task), name) for task, name in rows]

    def load(self, task_id: int, *, lock: bool) -> TaskData | None:
        if lock:
            task = self.db.scalar(select(Task).where(Task.id == task_id).with_for_update())
        else:
            task = self.db.get(Task, task_id)
        if task is None:
            return None
        if lock:
            self._locked[task.id] = task
        return _snapshot(task)

    def employee_name(self, employee_id: int) -> str:
        employee = self.db.get(Employee, employee_id)
        assert employee is not None  # FK задачи сохраняет сотрудника в истории.
        return employee.full_name

    def history(self, task_id: int) -> list[Event]:
        rows = self.db.scalars(select(TaskEvent).where(TaskEvent.task_id == task_id).order_by(TaskEvent.id))
        return [Event(row.id, row.kind, row.at, row.actor_name, row.text) for row in rows]

    def create(self, task: NewTask) -> TaskData:
        row = Task(**asdict(task))
        self.db.add(row)
        self.db.flush()
        return _snapshot(row)

    def update_locked(self, task: TaskData) -> None:
        row = self._locked[task.id]
        row.assignee_id, row.status, row.revision = task.assignee_id, task.status, task.revision

    def add_event(self, task_id: int, kind: str, actor_id: int, actor_name: str, message: str) -> int:
        event = TaskEvent(task_id=task_id, kind=kind, actor_user_id=actor_id, actor_name=actor_name, text=message)
        self.db.add(event)
        self.db.flush()
        return event.id

    def roles(self) -> list[Pair]:
        roles = self.db.scalars(select(Role).order_by(Role.rank.desc(), Role.code))
        return [(role.code, role.title) for role in roles]

    def rules(self) -> list[Pair]:
        rows = self.db.scalars(select(AssignmentRule).order_by(AssignmentRule.from_role, AssignmentRule.to_role))
        return [(row.from_role, row.to_role) for row in rows]

    def lock_rules(self) -> set[str]:
        self.db.execute(text("LOCK TABLE task_assignment_rules IN SHARE ROW EXCLUSIVE MODE"))
        return set(self.db.scalars(select(Role.code)))

    def replace_rules(self, pairs: list[Pair]) -> None:
        self.db.execute(delete(AssignmentRule))
        self.db.add_all([AssignmentRule(from_role=a, to_role=b) for a, b in pairs])
        self.db.flush()

    def audit_rules(self, principal: Principal, before: list[Pair], after: list[Pair]) -> None:
        audit(self.db, principal, "tasks_rules", "task_assignment_rules", {"before": before, "after": after})

    def is_current(self, task_id: int, assignee_id: int, assignment_id: int) -> bool:
        latest = select(func.max(TaskEvent.id)).where(
            TaskEvent.task_id == task_id, TaskEvent.kind.in_(("created", "assigned")),
        ).scalar_subquery()
        return self.db.scalar(select(Task.id).where(Task.id == task_id, Task.assignee_id == assignee_id,
                                                    latest == assignment_id)) is not None

    def owned_among(self, employee_id: int, ids: set[int]) -> set[int]:
        return mine.owned_among(self.db, employee_id, ids)

    def lock_fund(self) -> None:
        lock_module(self.db)

    def lock_guest(self, guest_id: int) -> bool:
        return self.db.scalar(select(Guest.id).where(Guest.id == guest_id)
                              .with_for_update(read=True, key_share=True)) is not None

    def lock_reservation(self, reservation_id: int) -> bool:
        return self.db.scalar(select(Reservation.id).where(Reservation.id == reservation_id)
                              .with_for_update(read=True, key_share=True)) is not None

    def stay_links(self) -> Iterable[StayLink]:
        query = (select(Task.id, Task.source_guest_id, Task.source_reservation_id)
                 .where(Task.source_guest_id.is_not(None) | Task.source_reservation_id.is_not(None))
                 .order_by(Task.id))
        for row in self.db.execute(query.execution_options(yield_per=1000)):
            yield row.id, row.source_guest_id, row.source_reservation_id

    def repoint_guest_sources(self, keep_id: int, drop_id: int) -> int:
        result = self.db.execute(update(Task).where(Task.source_guest_id == drop_id).values(source_guest_id=keep_id))
        return affected_rows(result)
