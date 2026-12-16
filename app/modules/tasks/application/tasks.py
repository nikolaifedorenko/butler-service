"""Задачи: назначение по роли, чтение по области, смена статуса и история."""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

from app.core.errors import Conflict, Forbidden, NotFound, Validation
from app.core.principal import Principal
from app.core.roles import ROLE_ADMIN
from app.core.time import from_local, now, to_local
from app.modules.task_push.application.assignment import enqueue_assignment

from ..ports.store import Mine, NewTask, TaskData, TaskStore, Team
from . import sources
from .notifications import TaskResources
from .schemas import EventKind, TaskChangeIn, TaskCommentIn, TaskCreateIn, TaskRulesIn, TaskScope

_STATUS = {"todo": "К выполнению", "in_progress": "В работе", "done": "Выполнено"}


def _employee_id(principal: Principal) -> int | None:
    return principal.employee.id if principal.employee is not None else None


def _assignable(store: TaskStore, principal: Principal) -> dict[int, str]:
    if "tasks.assign" not in principal.gate_permissions:
        return {}
    return store.assignable(manage_all="tasks.manage_all" in principal.gate_permissions, role=principal.gate_role)


@dataclass
class Access:
    principal: Principal
    targets: dict[int, str]

    @property
    def can_use_team(self) -> bool:
        return "tasks.assign" in self.principal.gate_permissions

    def authored(self, task: TaskData) -> bool:
        return task.author_user_id == self.principal.user.id and (
            not self.principal.impersonated or task.author_employee_id == _employee_id(self.principal))

    def manages(self, task: TaskData) -> bool:
        return self.can_use_team and (
            "tasks.manage_all" in self.principal.gate_permissions or self.authored(task) or task.assignee_id in self.targets)

    def can_assign(self, task: TaskData) -> bool:
        return bool(self.targets) and self.manages(task)

    def can_progress(self, task: TaskData) -> bool:
        return "tasks.manage_all" in self.principal.gate_permissions or (
            "tasks.view" in self.principal.gate_permissions and task.assignee_id == _employee_id(self.principal)
        )

    def can_read(self, task: TaskData) -> bool:
        return self.can_progress(task) or self.manages(task)

    def mine(self) -> Mine:
        if "tasks.view" not in self.principal.gate_permissions:
            raise Forbidden("Нет доступа к своим задачам")
        return Mine(_employee_id(self.principal))

    def team(self) -> Team:
        if not self.can_use_team:
            raise Forbidden("Нет доступа к задачам команды")
        return Team("tasks.manage_all" in self.principal.gate_permissions, self.principal.user.id,
                    self.principal.impersonated, _employee_id(self.principal), tuple(self.targets))


def _access(store: TaskStore, principal: Principal) -> Access:
    return Access(principal, _assignable(store, principal))


def _summary(task: TaskData, assignee: str, access: Access, scope: sources.SourceAccess, moment: dt.datetime) -> dict:
    return {
        "id": task.id, "title": task.title, "description": task.description,
        "due_at": to_local(task.due_at).isoformat(timespec="seconds"),
        "status": task.status, "assignee": {"id": task.assignee_id, "name": assignee},
        "author": {"id": task.author_user_id, "name": task.author_name},
        "overdue": task.status != "done" and task.due_at < moment,
        "source": scope.project(task), "can_assign": access.can_assign(task),
        "can_progress": access.can_progress(task), "revision": task.revision,
    }


def assignees(store: TaskStore, principal: Principal) -> list[dict]:
    return [{"id": wid, "name": name} for wid, name in _assignable(store, principal).items()]


def list_tasks(store: TaskStore, principal: Principal, scope: TaskScope, *, active_only: bool = False) -> dict:
    access = _access(store, principal)
    rows = store.list_tasks(access.mine() if scope == "mine" else access.team(), active_only)
    visibility = sources.for_tasks(store, principal, (task for task, _ in rows))
    moment = now()
    return {"tasks": [_summary(task, assignee, access, visibility, moment) for task, assignee in rows],
            "today": to_local(moment).date()}


def _load_visible(store: TaskStore, access: Access, task_id: int, *, lock: bool = False) -> TaskData:
    task = store.load(task_id, lock=lock)
    if task is None or not access.can_read(task):
        raise NotFound("Задача не найдена")
    return task


def _detail(store: TaskStore, task: TaskData, access: Access) -> dict:
    name = store.employee_name(task.assignee_id)
    summary = _summary(task, name, access, sources.for_tasks(store, access.principal, [task]), now())
    history = store.history(task.id)
    return {**summary, "history": [{"id": event.id, "kind": event.kind,
                                   "at": to_local(event.at).isoformat(timespec="seconds"),
                                   "actor_name": event.actor_name, "text": event.text} for event in history]}


def detail(store: TaskStore, principal: Principal, task_id: int) -> dict:
    access = _access(store, principal)
    return _detail(store, _load_visible(store, access, task_id), access)


def _event(store: TaskStore, task: TaskData, principal: Principal, kind: EventKind, message: str) -> int:
    return store.add_event(task.id, kind, principal.user.id, principal.actor_label, message)


def create(resources: TaskResources, principal: Principal, payload: TaskCreateIn) -> dict:
    store = resources.store
    with store.transaction():
        access = _access(store, principal)
        if payload.assignee_id not in access.targets:
            raise Forbidden("Этому сотруднику нельзя назначить задачу")
        title = payload.title.strip()
        if not title:
            raise Validation("Укажите название задачи")
        source = payload.source
        if source is not None:
            sources.validate_source(store, principal, source)
        deadline = payload.due_at
        new = NewTask(title=title, description=payload.description.strip(), assignee_id=payload.assignee_id,
                    author_user_id=principal.user.id, author_employee_id=_employee_id(principal),
                    author_name=principal.name, due_at=from_local(deadline) if deadline.tzinfo is None else deadline,
                    source_kind=source.kind if source else None, source_guest_id=source.guest_id if source else None,
                    source_reservation_id=source.reservation_id if source else None,
                    source_event_date=source.event_date if source else None)
        task = store.create(new)
        event_id = _event(store, task, principal, "created", f"Задача создана · исполнитель {access.targets[task.assignee_id]}")
        enqueue_assignment(resources.push, resources.jobs, task.id, task.assignee_id, assignment_id=event_id)
        return _detail(store, task, access)


def update(resources: TaskResources, principal: Principal, task_id: int, payload: TaskChangeIn) -> dict:
    store = resources.store
    with store.transaction():
        access = _access(store, principal)
        task = _load_visible(store, access, task_id, lock=True)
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
            previous = store.employee_name(task.assignee_id)
            task.assignee_id = payload.assignee_id
            changes.append(("assigned", f"Исполнитель · {previous} → {access.targets[task.assignee_id]}"))
        if payload.status is not None and payload.status != task.status:
            task.status = payload.status
            changes.append(("status", "Статус · " + _STATUS[task.status]))
        if changes:
            task.revision += 1
            store.update_locked(task)
            for kind, message in changes:
                event_id = _event(store, task, principal, kind, message)
                if kind == "assigned":
                    enqueue_assignment(resources.push, resources.jobs, task.id, task.assignee_id, assignment_id=event_id)
        return _detail(store, task, access)


def add_comment(store: TaskStore, principal: Principal, task_id: int, payload: TaskCommentIn) -> dict:
    with store.transaction():
        access = _access(store, principal)
        task = _load_visible(store, access, task_id, lock=True)
        message = payload.text.strip()
        if not message:
            raise Validation("Напишите комментарий")
        _event(store, task, principal, "comment", message)
        return _detail(store, task, access)


def rules(store: TaskStore) -> dict:
    return {"roles": [{"code": code, "title": title} for code, title in store.roles()],
            "rules": [{"from_role": a, "to_role": b} for a, b in store.rules()]}


def replace_rules(store: TaskStore, principal: Principal, payload: TaskRulesIn) -> dict:
    with store.transaction():
        # Вторая одновременная замена матрицы сначала дожидается фиксации первой.
        codes = store.lock_rules()
        pairs = {(row.from_role, row.to_role) for row in payload.rules}
        if any(a == ROLE_ADMIN or a not in codes or b not in codes for a, b in pairs):
            raise Validation("Неизвестная роль или правило для администратора")
        before = set(store.rules())
        if before != pairs:
            store.replace_rules(sorted(pairs))
            store.audit_rules(principal, sorted(before), sorted(pairs))
        return rules(store)
