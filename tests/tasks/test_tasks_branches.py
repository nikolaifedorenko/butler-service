"""Ветви задач (tasks/application/tasks.py): пустое название, исполнитель вне
доступных целей, команда под маской (impersonate) фильтрует авторство."""
from __future__ import annotations

from types import SimpleNamespace

from tests.tasks.test_tasks_api import API, account, create


def test_create_rejects_blank_title(manager_client, employee_client):
    _, owner = account(employee_client)
    assert create(manager_client, owner, title="   ").status_code == 422


def test_assignee_outside_targets_is_forbidden(manager_client, employee_client):
    """Переназначение исполнителем без права назначения — 403."""
    _, owner = account(employee_client)
    _, senior = account(manager_client)
    task = create(manager_client, owner).json()
    r = employee_client.patch(f"{API}/{task['id']}", json={"revision": task["revision"],
                                                           "assignee_id": senior})
    assert r.status_code == 403


def test_team_filter_under_impersonation(db):
    """Маска (impersonate): «команда» фильтрует авторство по сотруднику под маской,
    а не только по учётной записи."""
    from sqlalchemy import select

    from app.core.auth import Principal
    from app.core.identity import User
    from app.modules.tasks.adapters.store import scope_filter
    from app.modules.tasks.application import tasks as tasks_mod

    user = db.scalar(select(User).where(User.username == "ivanov"))
    principal = Principal(user, SimpleNamespace(id=user.employee_id), impersonated=True,
                          gate_permissions={"tasks.assign"})
    access = tasks_mod.Access(principal=principal, targets={7: "Иванов И. И."})
    expr = scope_filter(access.team())
    sql = str(expr.compile(compile_kwargs={"literal_binds": False}))
    assert "author_user_id" in sql and "author_employee_id" in sql


def test_admin_team_includes_other_authors_and_missing_task_is_not_found(
        manager_client, employee_client, admin_client):
    _, owner = account(employee_client)
    created = create(manager_client, owner)
    assert created.status_code == 200
    team = admin_client.get(API, params={"scope": "team"})
    assert team.status_code == 200
    assert created.json()["id"] in {row["id"] for row in team.json()["tasks"]}
    assert admin_client.get(f"{API}/-1").status_code == 404
