"""Ветви шахматки батлеров и табло дня (board/application/boards.py): сутки без
расчётной строки — «не требуется», OOO дня отсекается фильтрами фонда, спутники
в деталях полного уровня, фильтр по батлеру оставляет только покрытые им строки,
цикл покрытия батлеров идёт по каждому гостю."""
from __future__ import annotations

import datetime as dt
from unittest.mock import Mock

from app.modules.board.application import boards
from tests.stays.helpers import API, create_res, make_category, make_guest

DAY = dt.date(2047, 3, 10)


def test_status_without_stay_day_is_not_required():
    """Нет расчётной строки суток (StayDay) — сопровождение «не требуется», без причин."""
    out = boards._status(Mock(), None, DAY, None, DAY)
    assert out == {"cover_status": "not_required", "escort_reasons": []}


def test_day_board_filters_ooo_by_fund_category(manager_role_client, manager_client):
    """OOO дня проходит фильтры фонда: чужая категория — OOO из «Требуют внимания» исчезает."""
    cat_a = make_category(manager_role_client, n_units=1)
    cat_b = make_category(manager_role_client, n_units=1)
    r = manager_client.post(f"{API}/ooo", json={"unit_id": cat_a["units"][0]["id"], "start": DAY.isoformat(),
                                                "end": (DAY + dt.timedelta(days=2)).isoformat(), "reason": "Фильтр"})
    assert r.status_code == 200, r.text
    body = manager_client.get(f"{API}/day", params={"date": DAY.isoformat()}).json()
    assert [x["title"] for x in body["attention"] if x.get("kind") == "ooo"] == ["Фильтр"]
    body = manager_client.get(f"{API}/day", params={"date": DAY.isoformat(),
                                                    "category_ids": [cat_b["id"]]}).json()
    assert all(x.get("kind") != "ooo" for x in body["attention"])


def test_day_board_full_shows_companions(manager_role_client, manager_client):
    """Спутники брони — в «details» строки полного уровня табло дня."""
    cat = make_category(manager_role_client, n_units=1)
    guest = make_guest(manager_client, "ТаблоСпутник")
    res = create_res(manager_client, cat, DAY.isoformat(), (DAY + dt.timedelta(days=2)).isoformat(),
                     [(guest["id"], "main", None, None)],
                     companions=[{"kind": "pet", "description": "Собака"}])
    body = manager_client.get(f"{API}/day", params={"date": DAY.isoformat()}).json()
    row = next(r for r in body["in_house"] if r["reservation_id"] == res["id"])
    assert row["details"]["companions"] == [{"kind": "pet", "description": "Собака"}]


def test_day_board_employee_filter_keeps_only_covered_rows(manager_role_client, manager_client, butlers):
    """Фильтр «мой батлер»: строка брони остаётся, только если батлер среди покрывших."""
    a = butlers["a"]
    day = butlers["days"][12]
    cat = make_category(manager_role_client, n_units=2)
    g1, g2 = make_guest(manager_client, "ТаблоПервый"), make_guest(manager_client, "ТаблоВторой")
    covered = create_res(manager_client, cat, day.isoformat(), (day + dt.timedelta(days=1)).isoformat(),
                         [(g1["id"], "main", None, None)])
    other = create_res(manager_client, cat, day.isoformat(), (day + dt.timedelta(days=1)).isoformat(),
                       [(g2["id"], "main", None, None)])
    r = manager_client.put(f"{API}/coverage/day", json={"day": day.isoformat(), "reservation_id": covered["id"],
                                                        "employee_id": a})
    assert r.status_code == 200, r.text
    body = manager_client.get(f"{API}/day", params={"date": day.isoformat(), "employee_id": a}).json()
    rows = body["arrivals"] + body["in_house"]
    assert {row["reservation_id"] for row in rows} == {covered["id"]}
    assert all(row["reservation_id"] != other["id"] for row in rows)


def test_butlers_board_loops_cover_entries_per_guest(manager_role_client, manager_client, butlers):
    """Покрытие двух броней одним батлером в день: ячейка агрегирует оба объекта и обоих гостей."""
    a = butlers["a"]
    day = butlers["days"][13]
    cat = make_category(manager_role_client, n_units=2)
    for name in ("ПокрытиеОдин", "ПокрытиеДва"):
        guest = make_guest(manager_client, name)
        res = create_res(manager_client, cat, day.isoformat(), (day + dt.timedelta(days=1)).isoformat(),
                         [(guest["id"], "main", None, None)])
        resp = manager_client.put(f"{API}/coverage/day", json={"day": day.isoformat(),
                                                               "reservation_id": res["id"], "employee_id": a})
        assert resp.status_code == 200, resp.text
    body = manager_client.get(f"{API}/board/butlers",
                              params={"first": day.isoformat(), "last": day.isoformat()}).json()
    row = next(r for r in body["rows"] if r["employee_id"] == a)
    cell = row["cells"][0]
    assert len(cell["guests"]) == 2 and len(cell["units"]) == 2
