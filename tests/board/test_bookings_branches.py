"""Ветви списка броней (board/application/bookings.py): отказы параметров запроса
(период/режим/сортировка/направление/статусы/лимиты) и фильтры списка — статусы,
метки, особый гость, VIP-коды, поиск, без объекта, предупреждения, батлер,
с сопровождением, режимы «заезд/выезд/созданы», фондовый фильтр."""
from __future__ import annotations

import datetime as dt
import uuid

import pytest

from app.modules.board.application.bookings import BookingQuery
from app.modules.stays.application.view_filters import ViewError

FIRST = dt.date(2029, 2, 1)
LAST = dt.date(2029, 2, 10)


def test_query_rejects_bad_params():
    with pytest.raises(ViewError, match="раньше начала"):
        BookingQuery(LAST, FIRST)
    with pytest.raises(ViewError, match="не больше"):
        BookingQuery(FIRST, FIRST + dt.timedelta(days=400))
    with pytest.raises(ViewError, match="Неизвестный режим"):
        BookingQuery(FIRST, LAST, mode="nope")
    with pytest.raises(ViewError, match="Неизвестная колонка"):
        BookingQuery(FIRST, LAST, sort="nope")
    with pytest.raises(ViewError, match="asc или desc"):
        BookingQuery(FIRST, LAST, dir="up")
    with pytest.raises(ViewError, match="Неизвестный статус"):
        BookingQuery(FIRST, LAST, statuses=("ghost",))
    with pytest.raises(ViewError, match="limit"):
        BookingQuery(FIRST, LAST, offset=-1)


@pytest.mark.parametrize("extra", [
    {"statuses": ["no_show"]},
    {"statuses": ["confirmed", "tentative", "cancelled", "in_house", "checked_out"]},
    {"special": "true"},
    {"vip_code_ids": [10**9 + 7]},
    {"q": "Заказчик"},
    {"unassigned": "true"},
    {"with_warnings": "true"},
    {"escorted": "true"},
    {"mode": "created", "statuses": ["confirmed"]},
    {"mode": "check_in"},
    {"mode": "check_out"},
    {"sort": "number", "dir": "desc"},
])
def test_bookings_filters_execute(demo_small, manager_client, extra):
    """Каждый фильтр списка выполняется без ошибок (строки фильтров покрыты)."""
    params = {"first": "2029-02-01", "last": "2029-02-10", **extra}
    r = manager_client.get("/api/stays/bookings", params=params)
    assert r.status_code == 200, (extra, r.text)


def test_bookings_filters_label_category_butler(demo_small, manager_client, manager_role_client):
    label = manager_role_client.post(
        "/api/stays/labels", json={"title": "Фильтр " + uuid.uuid4().hex[:6], "color": "#112233"})
    assert label.status_code == 200, label.text
    lid = label.json()["id"]
    butler = manager_client.get("/api/auth/me").json()["user"]
    params = {"first": "2029-02-01", "last": "2029-02-10"}
    for extra in ({"label_ids": [lid]},
                  {"category_ids": [demo_small.cat["id"]]},
                  {"employee_id": butler.get("employee_id") or 10**9 + 7}):
        r = manager_client.get("/api/stays/bookings", params={**params, **extra})
        assert r.status_code == 200, (extra, r.text)
