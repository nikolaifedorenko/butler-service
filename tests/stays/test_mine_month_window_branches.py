"""Ветви «Моего месяца» (stays/application/mine.py): полоса брони вне окна месяца
не попадает в строки."""
from __future__ import annotations

import datetime as dt
from types import SimpleNamespace

from app.modules.people.application import Employee
from app.modules.stays.adapters.orm import CoverageLine, Reservation
from app.modules.stays.application import mine
from app.modules.stays.domain.halfday import Piece


def test_mine_month_skips_run_outside_window(db, monkeypatch):
    first_day = dt.date(2029, 6, 10)
    start_pos = 2 * first_day.toordinal()
    employee = Employee(full_name="Месячный Батлер", short_name="Мес. Б.")
    reservation = Reservation(number="MM1", check_in=first_day, check_out=first_day + dt.timedelta(days=5),
                              category_id=1, search_text="mm1", status="confirmed")
    db.add_all([employee, reservation])
    db.flush()
    db.add(CoverageLine(day=first_day + dt.timedelta(days=3), employee_id=employee.id,
                        reservation_id=reservation.id, source="test"))
    db.flush()
    run1 = Piece(0, 0, 1, first_day, first_day + dt.timedelta(days=1),
                 start_pos, start_pos + 3)                    # полностью до окна
    run2 = Piece(1, 0, 1, first_day + dt.timedelta(days=3), first_day + dt.timedelta(days=4),
                 start_pos + 6, start_pos + 9)               # внутри окна
    window_first = first_day + dt.timedelta(days=3)
    window_last = first_day + dt.timedelta(days=4)

    def fake_context(db, first, last, who, **kw):
        return SimpleNamespace(
            res={reservation.id: SimpleNamespace(id=reservation.id, check_in=reservation.check_in,
                                                 check_out=reservation.check_out, status="confirmed")},
            occ={}, guests={}, segs={reservation.id: [run1, run2]},
            asg={(reservation.id, 0): 5, (reservation.id, 1): 7},
            unit_label=lambda uid, day: f"U{uid}",
            days=lambda: [window_first, window_last],
            cover=lambda d: SimpleNamespace(by_guest={}),
            loads=lambda d: {},
            limit=0.0,
            codes=set(),
        )

    monkeypatch.setattr(mine, "load_context", fake_context)
    monkeypatch.setattr(mine, "_led", lambda ctx, employee_id, day: {})
    try:
        out = mine.mine_month(db, employee.id, window_first, window_last,
                      SimpleNamespace(duty=lambda ids, first, last: {}))
        assert [r["unit_id"] for r in out["rows"]] == [7]
    finally:
        db.rollback()
