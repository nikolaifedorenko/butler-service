"""Задачи: назначение по роли, чтение по области, смена статуса и история."""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

from sqlalchemy import and_, delete, false, or_, select, text
from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import ColumnElement

from app.core.audit import audit
from app.core.auth import Principal
from app.core.db import transactional
from app.core.errors import Conflict, Forbidden, NotFound, Validation
from app.core.identity import Role, User
from app.core.roles import ROLE_ADMIN
from app.core.time import from_local, now, to_local
from app.modules.people.application.catalog import Employee
from app.modules.task_push.application.assignment import enqueue_assignment

from ..adapters.orm import AssignmentRule, Task, TaskEvent
from . import sources
from .schemas import EventKind, TaskChangeIn, TaskCommentIn, TaskCreateIn, TaskRulesIn, TaskScope

_STATUS = {"todo": "К выполнению", "in_progress": "В работе", "done": "Выполнено"}


def _employee_id(principal: Principal) -> int | None:
    return principal.employee.id if principal.employee is not None else None


def _assignable(db: Session, principal: Principal) -> dict[int, str]:
    if "tasks.assign" not in principal.gate_permissions:
        return {}
    stmt = select(Employee.id, Employee.full_name).where(Employee.active.is_(True), Employee.deleted_at.is_(None))
    if not principal.is_admin:
        eligible_role = select(AssignmentRule.to_role).where(AssignmentRule.from_role == principal.role)
        account = select(User.id).where(User.employee_id == Employee.id, User.is_active.is_(True),
                                        User.role.in_(eligible_role)).exists()
        stmt = stmt.where(account)
    return {wid: name for wid, name in db.execute(stmt.order_by(Employee.full_name, Employee.id))}


@dataclass
class Access:
    principal: Principal
    targets: dict[int, str]

    @property
    def can_use_team(self) -> bool:
        return "tasks.assign" in self.principal.gate_permissions

    def authored(self, task: Task) -> bool:
        return task.author_user_id == self.principal.user.id and (
            not self.principal.impersonated or task.author_employee_id == _employee_id(self.principal))

    def manages(self, task: Task) -> bool:
        return self.can_use_team and (
            self.principal.is_admin or self.authored(task) or task.assignee_id in self.targets)

    def can_assign(self, task: Task) -> bool:
        return bool(self.targets) and self.manages(task)

    def can_progress(self, task: Task) -> bool:
        return self.principal.is_admin or (
            "tasks.view" in self.principal.gate_permissions and task.assignee_id == _employee_id(self.principal)
        )

    def can_read(self, task: Task) -> bool:
        return self.can_progress(task) or self.manages(task)

    def mine(self) -> ColumnElement[bool]:
        if "tasks.view" not in self.principal.gate_permissions:
            raise Forbidden("Нет доступа к своим задачам")
        employee_id = _employee_id(self.principal)
        return Task.assignee_id == employee_id if employee_id is not None else false()

    def team(self) -> ColumnElement[bool]:
        if not self.can_use_team:
            raise Forbidden("Нет доступа к задачам команды")
        authored = Task.author_user_id == self.principal.user.id
        if self.principal.impersonated:
            authored = and_(authored, Task.author_employee_id == _employee_id(self.principal))
        return or_(authored, Task.assignee_id.in_(self.targets))


def _access(db: Session, principal: Principal) -> Access:
    return Access(principal, _assignable(db, principal))


def _summary(task: Task, assignee: str, access: Access, scope: sources.SourceAccess, moment: dt.datetime) -> dict:
    return {
        "id": task.id, "title": task.title, "description": task.description,
        "due_at": to_local(task.due_at).isoformat(timespec="seconds"),
        "status": task.status, "assignee": {"id": task.assignee_id, "name": assignee},
        "author": {"id": task.author_user_id, "name": task.author_name},
        "overdue": task.status != "done" and task.due_at < moment,
        "source": scope.project(task), "can_assign": access.can_assign(task),
        "can_progress": access.can_progress(task), "revision": task.revision,
    }


def assignees(db: Session, principal: Principal) -> list[dict]:
    return [{"id": wid, "name": name} for wid, name in _assignable(db, principal).items()]


def list_tasks(db: Session, principal: Principal, scope: TaskScope, *, active_only: bool = False) -> dict:
    access = _access(db, principal)
    stmt = select(Task, Employee.full_name).join(Employee, Task.assignee_id == Employee.id)
    if scope == "mine":
        stmt = stmt.where(access.mine())
    elif not principal.is_admin:
        stmt = stmt.where(access.team())
    if active_only:
        stmt = stmt.where(Task.status != "done")
    rows = db.execute(stmt.order_by(Task.status == "done", Task.due_at, Task.id)).all()
    visibility = sources.for_tasks(db, principal, (task for task, _ in rows))
    moment = now()
    return {"tasks": [_summary(task, assignee, access, visibility, moment) for task, assignee in rows],
            "today": to_local(moment).date()}


def _load_visible(db: Session, access: Access, task_id: int, *, lock: bool = False) -> Task:
    if lock:
        task = db.scalar(select(Task).where(Task.id == task_id).with_for_update())
    else:
        task = db.get(Task, task_id)
    if task is None or not access.can_read(task):
        raise NotFound("Задача не найдена")
    return task


def _detail(db: Session, task: Task, access: Access) -> dict:
    employee = db.get(Employee, task.assignee_id)
    assert employee is not None  # FK задачи сохраняет сотрудника в истории
    summary = _summary(task, employee.full_name, access, sources.for_tasks(db, access.principal, [task]), now())
    history = db.scalars(select(TaskEvent).where(TaskEvent.task_id == task.id).order_by(TaskEvent.id))
    return {**summary, "history": [{"id": event.id, "kind": event.kind,
                                   "at": to_local(event.at).isoformat(timespec="seconds"),
                                   "actor_name": event.actor_name, "text": event.text} for event in history]}


def detail(db: Session, principal: Principal, task_id: int) -> dict:
    access = _access(db, principal)
    return _detail(db, _load_visible(db, access, task_id), access)


def _event(db: Session, task: Task, principal: Principal, kind: EventKind, message: str) -> TaskEvent:
    event = TaskEvent(task_id=task.id, kind=kind, actor_user_id=principal.user.id,
                      actor_name=principal.actor_label, text=message)
    db.add(event)
    db.flush()
    return event


@transactional
def create(db: Session, principal: Principal, payload: TaskCreateIn) -> dict:
    access = _access(db, principal)
    if payload.assignee_id not in access.targets:
        raise Forbidden("Этому сотруднику нельзя назначить задачу")
    title = payload.title.strip()
    if not title:
        raise Validation("Укажите название задачи")
    source = payload.source
    if source is not None:
        sources.validate_source(db, principal, source)
    deadline = payload.due_at
    task = Task(title=title, description=payload.description.strip(), assignee_id=payload.assignee_id,
                author_user_id=principal.user.id, author_employee_id=_employee_id(principal),
                author_name=principal.name, due_at=from_local(deadline) if deadline.tzinfo is None else deadline,
                source_kind=source.kind if source else None, source_guest_id=source.guest_id if source else None,
                source_reservation_id=source.reservation_id if source else None,
                source_event_date=source.event_date if source else None)
    db.add(task)
    db.flush()
    event = _event(db, task, principal, "created", f"Задача создана · исполнитель {access.targets[task.assignee_id]}")
    enqueue_assignment(db, task.id, task.assignee_id, assignment_id=event.id)
    return _detail(db, task, access)


@transactional
def update(db: Session, principal: Principal, task_id: int, payload: TaskChangeIn) -> dict:
    access = _access(db, principal)
    task = _load_visible(db, access, task_id, lock=True)
    if payload.revision != task.revision:
        raise Conflict("Задача уже изменилась. Обновите карточку и повторите действие")
    if payload.assignee_id is None and payload.status is None:
        raise Validation("Укажите исполнителя или статус")
    if payload.assignee_id is not None and (not access.can_assign(task) or payload.assignee_id not in access.targets):
        raise Forbidden("Этому сотруднику нельзя назначить задачу")
    if payload.status is not None and not access.can_progress(task):
        raise Forbidden("Статус меняет исполнитель задачи")
    changes: list[tuple[EventKind, str]] = []
    if payload.assignee_id is not None and payload.assignee_id != task.assignee_id:
        previous = db.get(Employee, task.assignee_id)
        assert previous is not None
        task.assignee_id = payload.assignee_id
        changes.append(("assigned", f"Исполнитель · {previous.full_name} → {access.targets[task.assignee_id]}"))
    if payload.status is not None and payload.status != task.status:
        task.status = payload.status
        changes.append(("status", "Статус · " + _STATUS[task.status]))
    if changes:
        task.revision += 1
        for kind, message in changes:
            event = _event(db, task, principal, kind, message)
            if kind == "assigned":
                enqueue_assignment(db, task.id, task.assignee_id, assignment_id=event.id)
    return _detail(db, task, access)


@transactional
def add_comment(db: Session, principal: Principal, task_id: int, payload: TaskCommentIn) -> dict:
    access = _access(db, principal)
    task = _load_visible(db, access, task_id, lock=True)
    message = payload.text.strip()
    if not message:
        raise Validation("Напишите комментарий")
    _event(db, task, principal, "comment", message)
    return _detail(db, task, access)


def _admin(principal: Principal) -> None:
    if not principal.is_admin:
        raise Forbidden("Правила назначения меняет только администратор")


def rules(db: Session, principal: Principal) -> dict:
    _admin(principal)
    roles = db.scalars(select(Role).order_by(Role.rank.desc(), Role.code))
    rows = db.scalars(select(AssignmentRule).order_by(AssignmentRule.from_role, AssignmentRule.to_role))
    return {"roles": [{"code": role.code, "title": role.title} for role in roles],
            "rules": [{"from_role": row.from_role, "to_role": row.to_role} for row in rows]}


@transactional
def replace_rules(db: Session, principal: Principal, payload: TaskRulesIn) -> dict:
    _admin(principal)
    # Вторая одновременная замена матрицы сначала дожидается фиксации первой.
    db.execute(text("LOCK TABLE task_assignment_rules IN SHARE ROW EXCLUSIVE MODE"))
    codes = set(db.scalars(select(Role.code)))
    pairs = {(row.from_role, row.to_role) for row in payload.rules}
    if any(a == ROLE_ADMIN or a not in codes or b not in codes for a, b in pairs):
        raise Validation("Неизвестная роль или правило для администратора")
    before = {(row.from_role, row.to_role) for row in db.scalars(select(AssignmentRule))}
    if before != pairs:
        db.execute(delete(AssignmentRule))
        db.add_all([AssignmentRule(from_role=a, to_role=b) for a, b in sorted(pairs)])
        db.flush()
        audit(db, principal, "tasks_rules", "task_assignment_rules", {"before": sorted(before), "after": sorted(pairs)})
    return rules(db, principal)
