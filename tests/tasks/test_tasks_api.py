"""Назначение задач, часы объекта, журнал, приватность контекста и матрица ролей."""
from __future__ import annotations

from sqlalchemy import select

from app.core.identity import AccessGrant, User
from app.modules.people.application.catalog import Employee
from tests.conftest import _login
from tests.stays.helpers import make_guest

API = "/api/tasks"


def account(c):
    user = c.get("/api/auth/me").json()["user"]
    return user["id"], user["employee_id"]


def create(c, assignee_id, **overrides):
    return c.post(API, json={"title": "Передать документы", "assignee_id": assignee_id,
                             "due_at": "2099-12-30T12:30", **overrides})


def test_task_lifecycle_keeps_due_and_history(manager_client, employee_client):
    author, _ = account(manager_client)
    _, owner = account(employee_client)
    response = create(manager_client, owner, title="  Передать документы  ", description=" На стойку ")
    assert response.status_code == 200, response.text
    task = response.json()
    url = f"{API}/{task['id']}"
    assert task["title"] == "Передать документы" and task["description"] == "На стойку"
    assert task["author"]["id"] == author and task["assignee"]["id"] == owner
    assert task["due_at"] == "2099-12-30T12:30:00+03:00"
    assert task["status"] == "todo" and not task["overdue"]
    assert task["can_assign"] and not task["can_progress"]
    assert task["assignee"]["name"] in task["history"][0]["text"]

    mine = employee_client.get(API, params={"scope": "mine"})
    assert mine.status_code == 200 and task["id"] in {item["id"] for item in mine.json()["tasks"]}
    assert employee_client.get(API, params={"scope": "team"}).status_code == 403
    assert employee_client.get(API, params={"scope": "other"}).status_code == 422
    assert manager_client.patch(url, json={"revision": task["revision"], "status": "done"}).status_code == 403
    done = employee_client.patch(url, json={"revision": task["revision"], "status": "done"})
    assert done.status_code == 200, done.text
    assert done.json()["status"] == "done" and not done.json()["overdue"]
    archived = employee_client.get(API, params={"scope": "mine"}).json()["tasks"]
    active = employee_client.get(API, params={"scope": "mine", "active_only": True}).json()["tasks"]
    assert task["id"] in {row["id"] for row in archived}
    assert task["id"] not in {row["id"] for row in active}
    assert employee_client.patch(url, json={"revision": task["revision"], "status": "in_progress"}).status_code == 409
    comment = manager_client.post(url + "/comments", json={"text": " Передано в смене "})
    assert comment.status_code == 200, comment.text
    assert comment.json()["revision"] == done.json()["revision"]
    history = employee_client.get(url).json()["history"]
    assert [row["kind"] for row in history] == ["created", "status", "comment"]
    assert history[-1]["text"] == "Передано в смене"


def test_default_assignment_matrix_and_admin_without_employee(manager_client, manager_role_client, admin_client, db):
    manager_id, _ = account(manager_role_client)
    _, senior = account(manager_client)
    active_without_login = Employee(full_name="Сотрудник без учётной записи")
    inactive = Employee(full_name="Архивный сотрудник", active=False)
    db.add_all([active_without_login, inactive])
    db.commit()

    manager_targets = {item["id"] for item in manager_role_client.get(API + "/assignees").json()}
    senior_targets = {item["id"] for item in manager_client.get(API + "/assignees").json()}
    assert senior in manager_targets and senior not in senior_targets
    assert senior_targets < manager_targets
    assert active_without_login.id not in manager_targets
    assert create(manager_client, senior).status_code == 403
    assert create(manager_role_client, inactive.id).status_code == 403
    allowed = create(manager_role_client, senior)
    assert allowed.status_code == 200 and allowed.json()["author"]["id"] == manager_id

    admin_id, _ = account(admin_client)
    targets = {item["id"] for item in admin_client.get(API + "/assignees").json()}
    assert {senior, active_without_login.id} <= targets and inactive.id not in targets
    result = create(admin_client, active_without_login.id)
    assert result.status_code == 200 and result.json()["author"]["id"] == admin_id
    assert create(admin_client, inactive.id).status_code == 403


def test_rules_allow_custom_roles_and_restore_deny_by_default(admin_client, app_stack, employee_client, db):
    role = admin_client.post("/api/access/roles", json={"title": "Координатор задач", "rank": 44, "max_assignable_rank": 40})
    assert role.status_code == 200, role.text
    code = role.json()["role"]
    user = db.scalar(select(User).where(User.username == "smirnov"))
    old_role = user.role
    user.role = code
    grant = AccessGrant(user_id=user.id, permission="tasks.assign", effect="allow")
    rules_grant = AccessGrant(user_id=user.id, permission="tasks.rules", effect="allow")
    manage_grant = AccessGrant(user_id=user.id, permission="tasks.manage_all", effect="allow")
    db.add_all([grant, rules_grant, manage_grant])
    db.commit()
    coordinator = _login(app_stack["app"], "smirnov")
    _, assignee = account(employee_client)
    before = admin_client.get(API + "/rules").json()
    try:
        assert {"code": code, "title": "Координатор задач"} in before["roles"]
        assert coordinator.get(API + "/assignees").json() == []
        assert create(coordinator, assignee).status_code == 403
        assert coordinator.get(API + "/rules").status_code == 403
        data = {"rules": [*before["rules"], {"from_role": code, "to_role": "employee"}]}
        saved = admin_client.put(API + "/rules", json=data)
        assert saved.status_code == 200, saved.text
        new_task = create(coordinator, assignee)
        assert new_task.is_success
        assert admin_client.put(API + "/rules", json={"rules": before["rules"]}).is_success
        detail = coordinator.get(f"{API}/{new_task.json()['id']}")
        assert detail.is_success and not detail.json()["can_assign"]
        assert admin_client.put(API + "/rules", json=data).is_success
        assert admin_client.put(API + "/rules", json={"rules": [
            {"from_role": "admin", "to_role": "employee"}]}).status_code == 422
        assert admin_client.put(API + "/rules", json={"rules": [
            {"from_role": code, "to_role": "nonexistent"}]}).status_code == 422
        assert {"from_role": code, "to_role": "employee"} in admin_client.get(API + "/rules").json()["rules"]
    finally:
        admin_client.put(API + "/rules", json={"rules": before["rules"]})
        db.delete(grant)
        db.delete(rules_grant)
        db.delete(manage_grant)
        user.role = old_role
        db.commit()


def test_reassignment_removes_previous_assignee_access_but_retains_authorship(
        manager_client, manager_role_client, employee_client, admin_client, db, app_stack):
    _, original = account(employee_client)
    other_client = _login(app_stack["app"], "gromova")
    _, senior = account(other_client)
    result = create(manager_role_client, original)
    assert result.is_success, result.text
    task = result.json()
    url = f"{API}/{task['id']}"
    assert manager_client.get(url).is_success
    assert manager_role_client.patch(url, json={"revision": task["revision"], "assignee_id": senior}).is_success
    assert employee_client.get(url).status_code == 404
    assert employee_client.post(url + "/comments", json={"text": "Скрытый комментарий"}).status_code == 404
    assert other_client.get(url).json()["can_progress"]
    assert task["id"] in {item["id"] for item in manager_role_client.get(API, params={"scope": "team"}).json()["tasks"]}
    event = admin_client.get(url).json()["history"][-1]
    assert event["kind"] == "assigned"
    assert task["assignee"]["name"] in event["text"]
    assert other_client.get(url).json()["assignee"]["name"] in event["text"]


def test_source_is_only_returned_under_original_permissions_and_event_requires_date(
        manager_client, employee_client):
    _, owner = account(employee_client)
    guest = make_guest(manager_client)
    source = {"kind": "event", "guest_id": guest["id"], "event_date": "2026-11-28"}
    created = create(manager_client, owner, source=source)
    assert created.status_code == 200, created.text
    task = created.json()
    assert task["source"] == {**source, "reservation_id": None}
    assert employee_client.get(f"{API}/{task['id']}").json()["source"] is None
    assert create(manager_client, owner, source={"kind": "event", "guest_id": guest["id"]}).status_code == 422
    assert create(manager_client, owner, source={"kind": "guest", "guest_id": 99999999}).status_code == 404



def test_due_requires_time_and_uses_object_clock(manager_client, employee_client):
    _, owner = account(employee_client)
    assert create(manager_client, owner, due_at="2099-12-30").status_code == 422
    assert create(manager_client, owner, due_at=4103228400).status_code == 422
    aware = create(manager_client, owner, due_at="2099-12-30T09:30:00Z")
    assert aware.status_code == 200, aware.text
    assert aware.json()["due_at"] == "2099-12-30T12:30:00+03:00"


def test_reservation_source_rechecks_card_permission(manager_client, manager_role_client, employee_client, db):
    from tests.stays.helpers import create_res, make_category

    supervisor_id, _ = account(manager_client)
    _, owner = account(employee_client)
    guest = make_guest(manager_client)
    cat = make_category(manager_role_client, n_units=1)
    reservation = create_res(manager_client, cat, "2099-12-10", "2099-12-11", [(guest["id"], "main", None, None)])
    source = {"kind": "reservation", "reservation_id": reservation["id"]}
    response = create(manager_client, owner, source=source)
    assert response.is_success, response.text
    task = response.json()
    assert task["source"] == {**source, "guest_id": None, "event_date": None}

    grant = AccessGrant(user_id=supervisor_id, permission="stays.view", effect="deny")
    db.add(grant)
    db.commit()
    try:
        assert create(manager_client, owner, source=source).status_code == 403
        assert manager_client.get(f"{API}/{task['id']}").json()["source"] is None
    finally:
        db.delete(grant)
        db.commit()


def test_assignment_generation_changes_only_when_assignee_changes(admin_client, manager_client, employee_client, db):
    from app.modules.tasks.adapters.store import SqlTaskStore
    from app.modules.tasks.application.catalog import assignment_is_current

    _, owner = account(employee_client)
    _, other = account(manager_client)
    created = create(admin_client, owner).json()
    task_id = created["id"]
    initial = created["history"][0]["id"]
    url = f"{API}/{task_id}"
    assert assignment_is_current(SqlTaskStore(db), task_id, owner, initial)
    assert not assignment_is_current(SqlTaskStore(db), task_id, owner, None)
    assert employee_client.post(url + "/comments", json={"text": "Получено"}).is_success
    assert assignment_is_current(SqlTaskStore(db), task_id, owner, initial)

    reassigned = admin_client.patch(url, json={"revision": created["revision"], "assignee_id": other}).json()
    assert not assignment_is_current(SqlTaskStore(db), task_id, owner, initial)
    assert assignment_is_current(SqlTaskStore(db), task_id, other, reassigned["history"][-1]["id"])
    restored = admin_client.patch(url, json={"revision": reassigned["revision"], "assignee_id": owner}).json()
    assert not assignment_is_current(SqlTaskStore(db), task_id, owner, initial)
    assert assignment_is_current(SqlTaskStore(db), task_id, owner, restored["history"][-1]["id"])


def test_assignment_permission_alone_does_not_grant_personal_task_access(db, employee_client, manager_client):
    user_id, employee_id = account(employee_client)
    task = create(manager_client, employee_id).json()
    url = f"{API}/{task['id']}"
    assignment = AccessGrant(user_id=user_id, permission="tasks.assign", effect="allow")
    own_tasks = AccessGrant(user_id=user_id, permission="tasks.view", effect="deny")
    db.add_all([assignment, own_tasks])
    db.commit()
    try:
        assert employee_client.get(API, params={"scope": "team"}).is_success
        assert employee_client.get(API, params={"scope": "mine"}).status_code == 403
        assert employee_client.get(url).status_code == 404
        assert employee_client.patch(url, json={"status": "done", "revision": task["revision"]}).status_code == 404
    finally:
        db.delete(assignment)
        db.delete(own_tasks)
        db.commit()
