"""Ветви календаря событий гостей (stays/application/guest_events.py): годовая дата
(перенос 29 февраля, другой месяц), ссылки супругов без видимых гостей и без даты,
битая особая дата, день вне интервала проживающего, лучший статус дня (приоритет)."""
from __future__ import annotations

import datetime as dt
from types import SimpleNamespace

import pytest

from app.modules.board.adapters import guest_calendar
from app.modules.board.adapters.guest_calendar import SqlCalendarReader
from app.modules.stays.application import guest_events as ge
from app.modules.stays.application.catalog import Occupant

D = dt.date(2029, 3, 10)
FIRST = dt.date(2029, 3, 1)
LAST = dt.date(2029, 3, 31)


def test_yearly_date_clamps_and_rejects_other_month():
    assert ge._yearly_date(dt.date(1990, 3, 15), FIRST, LAST) == dt.date(2029, 3, 15)
    assert ge._yearly_date(dt.date(1992, 2, 29), dt.date(2029, 2, 1),
                           dt.date(2029, 2, 28)) == dt.date(2029, 2, 28)
    assert ge._yearly_date(dt.date(1990, 5, 1), FIRST, LAST) is None
    assert ge._yearly_date(dt.date(2030, 3, 1), FIRST, LAST) is None     # год впереди


def _guest(gid: int, birth=None, special=()):
    return SimpleNamespace(id=gid, birth_date=birth, special_dates=list(special))


def test_occurrences_skip_bad_special_date(db):
    guests = {1: _guest(1, birth=dt.date(1980, 3, 5),
                        special=[{"date": "не-дата", "what": "Х"},
                                 {"date": "1990-03-20", "what": ""}])}
    out = ge._occurrences(SqlCalendarReader(db), guests, None, FIRST, LAST, None)
    kinds = [o.kind for o in out]
    assert "birthday" in kinds and "special" in kinds
    assert all(o.date is not None for o in out)


def test_occurrences_birthday_scope_skips_special(db):
    guests = {2: _guest(2, birth=dt.date(1975, 3, 3), special=[{"date": "1990-03-04"}])}
    out = ge._occurrences(SqlCalendarReader(db), guests, None, FIRST, LAST, "birthday")
    assert [o.kind for o in out] == ["birthday"]


class _Ctx:
    def __init__(self, occupants):
        self.occ = {1: occupants}
        self.res = {1: SimpleNamespace(status="confirmed")}

    def cover(self, night):
        return SimpleNamespace(by_guest={(1, 7): (55,)})

    def unit_label(self, unit_id, night):
        return "101"

    def unit_of(self, rid, night):
        return (5, None)


def test_stays_skips_outside_days_and_keeps_best_status(db, monkeypatch):
    occupants = [
        Occupant(reservation_id=1, guest_id=7, date_from=D - dt.timedelta(days=2), date_to=D),   # выезд
        Occupant(reservation_id=1, guest_id=7, date_from=D, date_to=D + dt.timedelta(days=2)),   # заезд
    ]
    monkeypatch.setattr(guest_calendar, "load_context", lambda *a, **k: _Ctx(occupants))
    dates = {7: {D, D + dt.timedelta(days=5)}}      # второй день вне обоих интервалов
    stays = ge._stays(SqlCalendarReader(db), dates, FIRST, LAST, None)
    assert stays[(7, D)].status == "arrival"        # заезд приоритетнее выезда
    assert (7, D + dt.timedelta(days=5)) not in stays


def test_weddings_empty_guests_returns_nothing(db):
    """Нет видимых гостей — свадебный блок пуст, к базе не обращаемся."""
    assert ge._weddings(SqlCalendarReader(db), {}, None, FIRST, LAST) == []


def test_weddings_skips_invisible_and_out_of_month(db):
    """Связи супругов: день вне месяца/без даты и пары без видимых гостей пропускаются."""
    from sqlalchemy import delete

    from app.modules.guests.application.catalog import Guest, GuestLink

    feb_first, feb_last = dt.date(2029, 2, 1), dt.date(2029, 2, 28)
    rows = [Guest(last_name=f"Свадьба{i}", search_text=f"w{i}") for i in range(6)]
    db.add_all(rows)
    db.flush()
    visible = {rows[0].id: rows[0], rows[1].id: rows[1]}
    db.add_all([
        GuestLink(guest_a_id=rows[0].id, guest_b_id=rows[1].id, kind="spouse",
                  former=False, marriage_start=dt.date(2000, 2, 29)),      # 29 февраля > 28 — пропуск
        GuestLink(guest_a_id=rows[2].id, guest_b_id=rows[3].id, kind="spouse",
                  former=False, marriage_start=None),                       # без даты — пропуск
        GuestLink(guest_a_id=rows[4].id, guest_b_id=rows[5].id, kind="spouse",
                  former=False, marriage_start=dt.date(2000, 2, 10)),      # в окне, но гости невидимы
    ])
    db.flush()
    try:
        assert ge._weddings(SqlCalendarReader(db), visible, None, feb_first, feb_last) == []
    finally:
        db.rollback()
        ids = [row.id for row in rows]
        db.execute(delete(GuestLink).where(GuestLink.guest_a_id.in_(ids)))
        db.execute(delete(Guest).where(Guest.id.in_(ids)))
        db.commit()


def test_stays_keeps_best_when_later_priority_lower(db, monkeypatch):
    """День уже занят статусом с более высоким приоритетом — замены нет."""
    occupants = [
        Occupant(reservation_id=1, guest_id=7, date_from=D - dt.timedelta(days=2), date_to=D),  # выезд
        Occupant(reservation_id=1, guest_id=7, date_from=D, date_to=D + dt.timedelta(days=2)),  # заезд
        Occupant(reservation_id=1, guest_id=7, date_from=D - dt.timedelta(days=1), date_to=D),  # ещё выезд
    ]
    monkeypatch.setattr(guest_calendar, "load_context", lambda *a, **k: _Ctx(occupants))
    stays = ge._stays(SqlCalendarReader(db), {7: {D}}, FIRST, LAST, None)
    assert stays[(7, D)].status == "arrival"


def test_calendar_forbidden_without_guests_permission(db):
    """Календарь недоступен принципалу без права профилей и без своих гостей."""
    import uuid

    from sqlalchemy import delete

    from app.core.auth import Principal
    from app.core.errors import Forbidden
    from app.core.identity import User

    user = User(username="cal_" + uuid.uuid4().hex[:8], password_hash="x")
    db.add(user)
    db.flush()
    try:
        with pytest.raises(Forbidden, match="Календарь доступен"):
            ge.calendar(SqlCalendarReader(db), Principal(user, None), None, kind=None,
                        confirmed_only=False, vip_code_ids=[], special=False)
    finally:
        db.rollback()
        db.execute(delete(User).where(User.username == user.username))
        db.commit()
