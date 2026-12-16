"""Права на изменение проверяются на исходном назначении."""
import datetime as dt
from types import SimpleNamespace

import pytest

from app.core.errors import Conflict, Forbidden, Validation
from app.modules.tasks.application import tasks
from app.modules.tasks.ports.store import TaskData


@pytest.fixture
def task():
    return TaskData("Задача", "", dt.datetime(2026, 1, 1), 3, 1, 2, "Автор", None, None, None, None, 8, "todo", 4)


def access(*permissions, employee=3, masked=False):
    principal = SimpleNamespace(user=SimpleNamespace(id=1), employee=SimpleNamespace(id=employee),
                                impersonated=masked, gate_permissions=set(permissions))
    return tasks.Access(principal, {5: "Другой"})


def test_combined_change_checks_original_assignee_and_advances_once(task):
    actor = access("tasks.assign", "tasks.view")
    changed = actor.change(task, revision=4, assignee_id=5, status="done")
    assert (changed.revision, changed.assignee_id, changed.status) == (5, 5, "done")
    assert (task.revision, task.assignee_id, task.status) == (4, 3, "todo")
    with pytest.raises(Forbidden, match="Статус"):
        access("tasks.assign", "tasks.view", employee=5).change(task, revision=4, assignee_id=5, status="done")


def test_change_order_and_noop(task):
    actor = access("tasks.assign", "tasks.manage_all")
    with pytest.raises(Conflict):
        actor.change(task, revision=3, assignee_id=None, status=None)
    with pytest.raises(Validation):
        actor.change(task, revision=4, assignee_id=None, status=None)
    with pytest.raises(Forbidden):
        actor.change(task, revision=4, assignee_id=7, status=None)
    with pytest.raises(Forbidden):
        access("tasks.view").change(task, revision=4, assignee_id=5, status=None)
    assert actor.change(task, revision=4, assignee_id=None, status="todo") == task
    changed = actor.change(task, revision=4, assignee_id=5, status=None)
    assert changed.revision == 5 and changed.status == "todo"
    assert actor.change(changed, revision=5, assignee_id=5, status=None) == changed


def test_visibility_under_impersonation(task):
    masked = access("tasks.assign", masked=True)
    assert not masked.can_read(task)
    with pytest.raises(Forbidden):
        masked.change(task, revision=4, assignee_id=5, status=None)
    assert access("tasks.assign", employee=2, masked=True).can_read(task)
    assert access("tasks.view").can_read(task)
    assert access("tasks.view").mine().employee_id == 3
    assert masked.team().targets == (5,)
    with pytest.raises(Forbidden):
        masked.mine()
    with pytest.raises(Forbidden):
        access().team()
    task.author_user_id = 6
    task.assignee_id = 5
    assert masked.can_assign(task)


def test_create_requires_allowed_target():
    actor = access("tasks.assign")
    actor.require_target(5)
    with pytest.raises(Forbidden):
        actor.require_target(6)
    with pytest.raises(Forbidden):
        access("tasks.view").require_target(5)
