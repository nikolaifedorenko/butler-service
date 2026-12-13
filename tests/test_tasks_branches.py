"""Ветви задач (tasks/application/tasks.py): доступ к команде без права и с
manage_all (в т.ч. вход «как сотрудник»), назначение вне списка исполнителей,
пустая правка, пустой комментарий, неизвестная роль в матрице назначений и
повтор матрицы без изменений."""
from __future__ import annotations

import datetime as dt
import uuid

import pytest
from sqlalchemy import delete, select

from app.core.auth import Principal
from app.core.errors import Forbidden, Validation
from app.core.identity import User
from app.modules.people.application import Employee
from app.modules.tasks.adapters.orm import Task, TaskEvent
from app.modules.tasks.application import tasks
from app.modules.tasks.application.schemas import (
    TaskAssignmentRuleIn,
    TaskChangeIn,
    TaskCommentIn,
    TaskCreateIn,
    TaskRulesIn,
)
from app.modules.tasks.interface import providers

BAD_ID = 10**9 + 7


def _principal(db, username: str = "admin", gate=("tasks.assign", "tasks.manage_all")) -> Principal:
    user = db.scalar(select(User).where(User.username == username))
    assert user is not None, username
    p = Principal(user, db.get(Employee, user.employee_id) if user.employee_id else None)
    p.gate_permissions = set(gate)
    return p


def test_team_requires_assign_permission(db):
    p = _principal(db, gate=())
    with pytest.raises(Forbidden, match="задачам команды"):
        tasks.Access(p, {}).team()


def test_team_manage_all_and_impersonated(db):
    p = _principal(db)
    assert tasks.Access(p, {}).team().manage_all
    p.impersonated = True
    assert tasks.Access(p, {1: "Иванов"}).team() is not None


def test_create_rejects_assignee_outside_targets(db):
    with pytest.raises(Forbidden, match="нельзя назначить"):
        tasks.create(providers.resources(db), _principal(db), TaskCreateIn(title="Задача " + uuid.uuid4().hex[:6],
                                                      description="",
                                                      assignee_id=BAD_ID,
                                                      due_at=dt.datetime(2029, 3, 15, 10, 0)))


def _make_task(db, p) -> int:
    ivanov = db.scalar(select(Employee).where(Employee.full_name.like("Иванов%")))
    out = tasks.create(providers.resources(db), p, TaskCreateIn(title="Ветка задач " + uuid.uuid4().hex[:6],
                                           description="",
                                           assignee_id=ivanov.id,
                                           due_at=dt.datetime(2029, 3, 15, 10, 0)))
    return out["id"]


def _drop_task(db, tid: int) -> None:
    db.execute(delete(TaskEvent).where(TaskEvent.task_id == tid))
    db.execute(delete(Task).where(Task.id == tid))
    db.commit()


def test_update_requires_change(db):
    p = _principal(db)
    tid = _make_task(db, p)
    try:
        revision = db.get(Task, tid).revision
        with pytest.raises(Validation, match="исполнителя или статус"):
            tasks.update(providers.resources(db), p, tid, TaskChangeIn(revision=revision, assignee_id=None, status=None))
    finally:
        _drop_task(db, tid)


def test_comment_requires_text(db):
    p = _principal(db)
    tid = _make_task(db, p)
    try:
        with pytest.raises(Validation, match="Напишите комментарий"):
            tasks.add_comment(providers.resources(db).store, p, tid, TaskCommentIn(text="   "))
    finally:
        _drop_task(db, tid)


def test_replace_rules_unknown_role_and_noop(db):
    p = _principal(db)
    with pytest.raises(Validation, match="Неизвестная роль"):
        tasks.replace_rules(providers.resources(db).store, p, TaskRulesIn(rules=[TaskAssignmentRuleIn(from_role="ghost",
                                                                           to_role="employee")]))
    current = tasks.rules(providers.resources(db).store)["rules"]
    payload = TaskRulesIn(rules=[TaskAssignmentRuleIn(from_role=r["from_role"], to_role=r["to_role"])
                                 for r in current])
    out = tasks.replace_rules(providers.resources(db).store, p, payload)          # та же матрица — изменений нет
    assert out["rules"] == current
