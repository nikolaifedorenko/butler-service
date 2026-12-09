"""Ветви прав двойной оплаты (timesheet/application/doublepay_edit.py): автор без
карточки сотрудника — логин, список дат, период с фильтром дней недели."""
from __future__ import annotations

import datetime as dt
from types import SimpleNamespace

import pytest
from sqlalchemy import delete, select

from app.core.errors import Validation
from app.core.identity import User
from app.modules.timesheet.adapters.orm import DoublePayDay
from app.modules.timesheet.application import doublepay_edit as dpe


def test_author_name_with_and_without_employee():
    with_employee = SimpleNamespace(employee=SimpleNamespace(display_name="Громова О. П."))
    without = SimpleNamespace(employee=None, user=SimpleNamespace(username="smirnov"))
    assert dpe._author_name(with_employee) == "Громова О. П."
    assert dpe._author_name(without) == "smirnov"


def test_parse_dates_list_multiple_and_garbage():
    assert dpe._parse_dates_list("2029-01-01, 02.01.2029") == [dt.date(2029, 1, 1), dt.date(2029, 1, 2)]
    assert dpe._parse_dates_list("2029-01-01, 01.01.2029") == [dt.date(2029, 1, 1)]   # дубликат пропуск
    with pytest.raises(Validation, match="Не понял даты"):
        dpe._parse_dates_list("2029-01-01 мусор")


def test_add_days_period_with_weekday_filter(db):
    """Период с фильтром по дням недели: в список идут только подходящие дни;
    день из списка дат, попавший в период, не дублируется."""
    from app.core.auth import Principal

    principal = Principal(db.scalar(select(User).where(User.username == "admin")), None)
    out = dpe.add_days(db, principal, dpe.DaysIn(dates="2029-03-10", start="2029-03-05",
                                                 end="2029-03-11", weekdays=[5]))
    try:
        assert out["added"] == 1            # одна суббота в окне
    finally:
        db.execute(delete(DoublePayDay).where(DoublePayDay.date.between(dt.date(2029, 3, 5),
                                                                        dt.date(2029, 3, 11))))
        db.commit()
