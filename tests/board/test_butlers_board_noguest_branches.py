"""Ветви шахматки батлеров (board/application/board_screen.py): покрытие брони без гостей
идёт в объект ячейки без имени, следующая запись с гостем продолжает цикл."""
from __future__ import annotations

import datetime as dt

from tests.stays.helpers import API, create_res, make_category, make_guest


def test_butlers_board_noguest_entry_keeps_looping(manager_role_client, manager_client, butlers):
    a = butlers["a"]
    day = butlers["days"][11]
    cat = make_category(manager_role_client, n_units=2)
    bare = create_res(manager_client, cat, day.isoformat(), (day + dt.timedelta(days=1)).isoformat(), [])
    guest = make_guest(manager_client, "ГостьЯчейки")
    with_guest = create_res(manager_client, cat, day.isoformat(), (day + dt.timedelta(days=1)).isoformat(),
                            [(guest["id"], "main", None, None)])
    for rid in (bare["id"], with_guest["id"]):
        r = manager_client.put(f"{API}/coverage/day", json={"day": day.isoformat(),
                                                            "reservation_id": rid, "employee_id": a})
        assert r.status_code == 200, r.text
    body = manager_client.get(f"{API}/board/butlers",
                              params={"first": day.isoformat(), "last": day.isoformat()}).json()
    cell = next(r for r in body["rows"] if r["employee_id"] == a)["cells"][0]
    assert {bare["id"], with_guest["id"]} <= {u["reservation_id"] for u in cell["units"]}
    tab = manager_client.get(f"{API}/day", params={"date": day.isoformat()}).json()
    rows = {row["reservation_id"]: row for row in tab["in_house"]}
    assert rows[bare["id"]]["covered"][0]["guests"] == []
    assert rows[with_guest["id"]]["covered"][0]["guests"] == ["ГостьЯчейки"]
