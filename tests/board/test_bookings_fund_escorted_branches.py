"""Ветви списка броней (board/application/bookings.py): уровень ниже «имён» запрещён,
«с сопровождением» без занимающих броней в окне, «без объекта» без фондовых фильтров,
фондовый фильтр над бронями до начала истории фонда, строка покрытия на группу."""
from __future__ import annotations

import datetime as dt

import pytest

from app.modules.board.application.bookings import BookingQuery, find_bookings
from app.modules.board.interface import readers
from tests.stays.helpers import API, create_res, make_category, make_guest

FIRST = dt.date(2029, 2, 1)
LAST = dt.date(2029, 2, 10)


def _total(client, params):
    r = client.get(f"{API}/bookings", params=params)
    assert r.status_code == 200, r.text
    return r.json()["total"]


def test_bookings_reject_level_below_names(db):
    """Список броней без фамилий (уровень «занятость») не показывается."""
    with pytest.raises(PermissionError, match="без фамилий"):
        find_bookings(readers.bookings(db), BookingQuery(FIRST, LAST), "occupancy")


def test_escorted_filter_without_occupying_stays(manager_role_client, manager_client):
    """«С сопровождением» по отменённой брони: занимающих суток в окне нет — пусто."""
    cat = make_category(manager_role_client, n_units=1)
    guest = make_guest(manager_client, "БрониОтмена")
    res = create_res(manager_client, cat, "2029-02-03", "2029-02-05", [(guest["id"], "main", None, None)])
    r = manager_client.post(f"{API}/reservations/{res['id']}/status",
                            json={"status": "cancelled", "version": res["version"]})
    assert r.status_code == 200, r.text
    total = _total(manager_client, {"first": "2029-02-01", "last": "2029-02-10",
                                    "escorted": "true", "statuses": ["cancelled"]})
    assert total == 0


def test_unassigned_filter_without_fund_dims(manager_role_client, manager_client):
    """«Без объекта» без фондовых фильтров: нераспределённая (овербукинг) бронь проходит отбор."""
    cat = make_category(manager_role_client, n_units=1)
    g1, g2 = make_guest(manager_client), make_guest(manager_client)
    create_res(manager_client, cat, "2029-02-03", "2029-02-05", [(g1["id"], "main", None, None)])
    create_res(manager_client, cat, "2029-02-04", "2029-02-06", [(g2["id"], "main", None, None)])
    total = _total(manager_client, {"first": "2029-02-01", "last": "2029-02-10", "unassigned": "true"})
    assert total == 1


def test_fund_filter_excludes_bookings_before_fund_history(manager_role_client, manager_client, db):
    """Фондовый фильтр над бронью до исходной версии фонда (2000-01-01): частей фонда
    в окне нет — бронь отсеяна, не глядя на категорию. Бронь вставляется напрямую:
    создание брони раньше истории фонда через API невозможно — распределение падает
    на пустом таймлайне."""
    from app.modules.stays.adapters.orm import Reservation

    cat = make_category(manager_role_client, n_units=1)
    db.add(Reservation(number="R-1999", check_in=dt.date(1999, 12, 5), check_out=dt.date(1999, 12, 8),
                       category_id=cat["id"], search_text="r1999"))
    db.commit()
    base = {"first": "1999-12-01", "last": "1999-12-10"}
    t_own = _total(manager_client, {**base, "category_ids": [cat["id"]]})
    t_plain = _total(manager_client, base)
    assert t_own == 0 and t_plain == 1


def test_group_coverage_line_attaches_butler(manager_role_client, manager_client, butlers):
    """Строка покрытия на группу: батлер прикрепляется к брони члена группы."""
    a = butlers["a"]
    day = butlers["days"][10]
    cat = make_category(manager_role_client, n_units=2)
    gid = manager_client.post(f"{API}/groups", json={"title": "Группа покрытия"}).json()["id"]
    guest = make_guest(manager_client, "БрониГруппа")
    res = create_res(manager_client, cat, day.isoformat(), (day + dt.timedelta(days=2)).isoformat(),
                     [(guest["id"], "main", None, None)], group_id=gid)
    r = manager_client.put(f"{API}/coverage/day", json={"day": day.isoformat(), "group_id": gid,
                                                        "employee_id": a})
    assert r.status_code == 200, r.text
    r = manager_client.put(f"{API}/coverage/day", json={"day": (day + dt.timedelta(days=1)).isoformat(),
                                                        "reservation_id": res["id"], "employee_id": a})
    assert r.status_code == 200, r.text
    r = manager_client.get(f"{API}/bookings", params={"first": day.isoformat(),
                                                      "last": (day + dt.timedelta(days=2)).isoformat(),
                                                      "employee_id": a})
    assert r.status_code == 200, r.text
    got = {row["id"] for row in r.json()["rows"]}
    # Бронь члена группы прошла фильтр «мой батлер». Точный счёт не сравниваем:
    # распределение файлов по воркерам xdist меняется от набора, и чужие брони
    # на те же сутки с покрытием этим батлером законно попадают в выдачу.
    assert res["id"] in got
