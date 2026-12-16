"""Задачи: назначение по роли, чтение по области, смена статуса и история."""
from __future__ import annotations

import datetime as dt

from app.core.errors import NotFound, Validation
from app.core.principal import Principal
from app.core.roles import ROLE_ADMIN
from app.core.time import from_local, now, to_local
from app.modules.task_push.application.assignment import enqueue_assignment

from ..domain.policy import TaskAccess
from ..ports.store import NewTask, TaskData, TaskStore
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


class Access(TaskAccess):
    """Снимок прав и контекст для чтения источников задачи."""

    def __init__(self, principal: Principal, targets: dict[int, str]) -> None:
        super().__init__(principal.user.id, _employee_id(principal), principal.impersonated,
                         frozenset(principal.gate_permissions), targets)
        self.principal = principal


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
        access.require_target(payload.assignee_id)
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
        original = _load_visible(store, access, task_id, lock=True)
        task = access.change(original, revision=payload.revision, assignee_id=payload.assignee_id, status=payload.status)
        changes: list[tuple[EventKind, str]] = []
        if original.assignee_id != task.assignee_id:
            previous = store.employee_name(original.assignee_id)
            changes.append(("assigned", f"Исполнитель · {previous} → {access.targets[task.assignee_id]}"))
        if original.status != task.status:
            changes.append(("status", "Статус · " + _STATUS[task.status]))
        if changes:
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
