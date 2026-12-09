"""Ветви справочника гостей (stays/application/guests_list.py): отказы параметров
запроса — период проживания наоборот, горизонт дня рождения, колонка и направление
сортировки, offset/limit."""
from __future__ import annotations

import datetime as dt

import pytest

from app.modules.guests.application.guests import GuestError
from app.modules.stays.application.guests_list import GuestQuery


def test_query_rejects_inverted_stay_period():
    with pytest.raises(GuestError, match="раньше начала"):
        GuestQuery(stayed_from=dt.date(2029, 3, 10), stayed_to=dt.date(2029, 3, 1))


def test_query_rejects_bad_birthday_window():
    with pytest.raises(GuestError, match="День рождения"):
        GuestQuery(birthday_days=400)
    with pytest.raises(GuestError, match="День рождения"):
        GuestQuery(birthday_days=-1)


def test_query_rejects_bad_sort_and_dir():
    with pytest.raises(GuestError, match="Неизвестная колонка"):
        GuestQuery(sort="nope")
    with pytest.raises(GuestError, match="asc или desc"):
        GuestQuery(dir="up")


def test_query_rejects_bad_offset_and_limit():
    with pytest.raises(GuestError, match="limit"):
        GuestQuery(offset=-1)
    with pytest.raises(GuestError, match="limit"):
        GuestQuery(limit=0)
    with pytest.raises(GuestError, match="limit"):
        GuestQuery(limit=201)


def test_days_to_birthday_leap_day_falls_back_to_feb28():
    """29 февраля в невисокосный год — ближайший день рождения 28 февраля."""
    import datetime as dt

    from app.modules.stays.application.guests_list import days_to_birthday

    assert days_to_birthday(dt.date(2000, 2, 29), dt.date(2029, 2, 27)) == 1
