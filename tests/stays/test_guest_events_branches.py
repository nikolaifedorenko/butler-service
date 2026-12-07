"""Ветви календаря событий гостей (stays/application/guest_events.py): годовая дата
(перенос 29 февраля, другой месяц), ссылки супругов без видимых гостей и без даты,
битая особая дата, день вне интервала проживающего, лучший статус дня (приоритет)."""
from __future__ import annotations

import datetime as dt
from types import SimpleNamespace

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
    out = ge._occurrences(db, guests, None, FIRST, LAST, None)
    kinds = [o.kind for o in out]
    assert "birthday" in kinds and "special" in kinds
    assert all(o.date is not None for o in out)


def test_occurrences_birthday_scope_skips_special(db):
    guests = {2: _guest(2, birth=dt.date(1975, 3, 3), special=[{"date": "1990-03-04"}])}
    out = ge._occurrences(db, guests, None, FIRST, LAST, "birthday")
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
    monkeypatch.setattr(ge, "load_context", lambda *a, **k: _Ctx(occupants))
    dates = {7: {D, D + dt.timedelta(days=5)}}      # второй день вне обоих интервалов
    stays = ge._stays(db, dates, FIRST, LAST, None)
    assert stays[(7, D)].status == "arrival"        # заезд приоритетнее выезда
    assert (7, D + dt.timedelta(days=5)) not in stays
