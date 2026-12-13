"""Ветви экрана гостя (board/application/guest_screen.py): батлер с правом правки
своего гостя, но без общего уровня «с фамилиями», проходит проверку владения."""
from __future__ import annotations

import pytest
from sqlalchemy import select

from app.core.auth import Principal
from app.core.identity import User
from app.modules.board.application import guest_screen
from app.modules.board.interface import readers
from app.modules.stays.application import mine


def test_family_mine_edit_requires_own_guest(db):
    user = db.scalar(select(User).where(User.username == "ivanov"))
    principal = Principal(user, None, gate_permissions={"stays.mine_guest_edit"})
    with pytest.raises(mine.MineForbidden, match="не ваш гость"):
        guest_screen.family(readers.guests(db), principal, 10**9)


def test_family_mine_edit_levels_own_guest(db, manager_role_client, manager_client):
    """Батлер с правом правки своего гостя получает уровень «с фамилиями»."""
    import datetime as dt

    from sqlalchemy import select as sel

    from app.core.identity import User
    from app.modules.people.application import Employee
    from tests.stays.helpers import create_res, make_category, make_guest

    user = db.scalar(sel(User).where(User.username == "ivanov"))
    employee = db.get(Employee, user.employee_id)
    day = dt.date(2049, 4, 10)
    cat = make_category(manager_role_client, n_units=1)
    guest = make_guest(manager_client, "СемьяСвой")
    res = create_res(manager_client, cat, day.isoformat(), (day + dt.timedelta(days=2)).isoformat(),
                     [(guest["id"], "main", None, None)])
    r = manager_client.put("/api/stays/coverage/day", json={"day": day.isoformat(),
                                                            "reservation_id": res["id"],
                                                            "employee_id": employee.id})
    assert r.status_code == 200, r.text
    principal = Principal(user, employee, gate_permissions={"stays.mine_guest_edit"})
    assert guest_screen.family(readers.guests(db), principal, guest["id"]) is not None
