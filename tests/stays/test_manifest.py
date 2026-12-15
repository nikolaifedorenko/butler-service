"""Шахматка (stays): права по умолчанию и пункты меню из манифеста (§7 спецификации)."""
from __future__ import annotations

from app.core.permissions import role_permissions


def test_stays_permissions_defaults(db):
    sup, emp, man = (role_permissions(db, r) for r in ("supervisor", "employee", "manager"))
    assert {"stays.view", "stays.edit", "stays.assign", "stays.guests"} <= sup
    assert {"stays.view", "stays.mine", "stays.mine_guest_edit", "stays.mine_res_edit"} <= emp
    assert not {"stays.edit", "stays.guests", "stays.setup", "stays.occupancy"} & emp
    assert {"stays.setup", "stays.export"} <= man
    assert not {"stays.setup", "stays.export"} & sup
    assert "stays.occupancy" not in man          # только своей ролью «Загрузка без гостей»


def test_stays_menu_for_employee(employee_client):
    me = employee_client.get("/api/auth/me").json()
    ids = {m["id"] for m in me["menu"]}
    assert {"mystays", "stays"} <= ids          # шахматка с фамилиями — всем ролям (часть 4 §3)



def test_stays_settings_screens_for_manager_only(manager_role_client, manager_client):
    def screens(c):
        return {s["id"] for s in c.get("/api/auth/me").json()["settings_screens"]}
    assert {"stays_fund", "stays_escort", "stays_fields", "stays_labels"} <= screens(manager_role_client)
    assert "stays_fund" not in screens(manager_client)


def test_every_stays_audit_action_has_label():
    """Финальное ревью, Minor 1: каждое действие журнала шахматки — с русской подписью в
    манифесте (иначе журнал показывает сырой ключ)."""
    import ast
    import re
    from pathlib import Path

    from app.modules.stays.manifest import MODULE as manifest

    src = Path(__file__).resolve().parents[2] / "app" / "modules" / "stays"
    used = set()
    for path in src.rglob("*.py"):
        for call in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(call, ast.Call):
                continue
            if isinstance(call.func, ast.Attribute) and call.func.attr == "audit":
                index = 1  # store.audit(principal, action, ...)
            elif isinstance(call.func, ast.Name) and call.func.id == "audit":
                index = 2  # audit(db, principal, action, ...)
            else:
                continue
            if len(call.args) > index and isinstance(action := call.args[index], ast.Constant):
                if isinstance(action.value, str) and action.value.startswith("stays_"):
                    used.add(action.value)
    assert "stays_guest_prefs" in used
    assert used - set(manifest.audit_actions) == set()
    assert all(re.search("[А-Яа-я]", manifest.audit_actions[a]) for a in used)
