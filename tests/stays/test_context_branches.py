"""Ветви контекста покрытия (stays/application/context.py): бронь без проживающих
в ночь, ночи вне проживания при подсчёте сопровождения, защита «правил нет» при
живой брони, пустой список людей при загрузке контекста, «кто ведёт сегодня» —
без строк покрытия и со строкой (без дублей имён)."""
from __future__ import annotations

import datetime as dt

from sqlalchemy import select

from app.modules.fund.application.catalog import CategoryState
from app.modules.fund.application.fund_versions import fund_for
from app.modules.people.application.catalog import Employee
from app.modules.stays.adapters.orm import CoverageLine, Occupant, Reservation
from app.modules.stays.application import context
from app.modules.stays.domain.escort import EscortNeed
from app.modules.stays.domain.halfday import pieces, segments
from app.modules.stays.domain.types import StayDay

DAY = dt.date(2029, 3, 10)
FAR = dt.date(2099, 5, 1)


def _pieces_of(r: Reservation):
    return pieces(segments(r.check_in, r.check_out, r.early, r.late, r.category_id, []), [])


def _ctx(db, res, occ, segs):
    fund = fund_for(db, DAY, DAY)
    return context.StaysContext(DAY, DAY, 1.0, 8.0, frozenset(), fund, res, segs, {},
                                occ, {}, {}, [], [], {}, {})


def test_stays_on_skips_reservation_without_present_guests(db):
    """Состав есть, но в эту ночь никто не проживает — бронь не попадает в ночь."""
    cat = db.scalar(select(CategoryState.category_id))
    r = Reservation(number="CTX1", check_in=DAY - dt.timedelta(days=1),
                    check_out=DAY + dt.timedelta(days=1), category_id=cat)
    occ = {0: [Occupant(reservation_id=0, guest_id=1, role="main",
                        date_from=DAY + dt.timedelta(days=2), date_to=DAY + dt.timedelta(days=3))]}
    r.id = 0
    ctx = _ctx(db, {0: r}, occ, {0: _pieces_of(r)})
    assert ctx.stays_on(DAY) == []


def test_escort_of_skips_nights_outside_stay(db):
    """Сопровождение считается только по ночам проживания; ночи вне брони пропускаются."""
    cat = db.scalar(select(CategoryState.category_id))
    r = Reservation(number="CTX2", check_in=DAY, check_out=DAY + dt.timedelta(days=1),
                    category_id=cat, escort_mode="declined")
    r.id = 0
    ctx = _ctx(db, {0: r}, {0: []}, {0: _pieces_of(r)})
    out = ctx.escort_of(0, DAY, DAY + dt.timedelta(days=2))
    assert out["required_nights"] == 0


def test_escort_of_tolerates_missing_rules(db):
    """Защита: бронь живёт в ночи, а правила для неё не посчитаны — ночь не падает."""
    cat = db.scalar(select(CategoryState.category_id))
    r = Reservation(number="CTX3", check_in=DAY, check_out=DAY + dt.timedelta(days=1), category_id=cat)
    r.id = 0
    ctx = _ctx(db, {0: r}, {0: []}, {0: _pieces_of(r)})
    ctx._memo[("stays", DAY)] = [StayDay(DAY, 0, None, None, (), 0.0, EscortNeed(False, ()), None, {0: False})]
    ctx._memo[("rules", DAY)] = {}
    out = ctx.escort_of(0, DAY, DAY)
    assert out["required_nights"] == 0 and out["rule_reasons"] == []


def test_load_context_without_people(db, monkeypatch):
    """Ни эскортов, ни строк покрытия в диапазоне — штатно пустые staff и duty.

    Эскортов в общей базе может не быть только в чистом прогоне: чужие фикстуры
    модуля их добавляют, поэтому строки «Сопровождают гостей» фильтруем швом."""
    from unittest import mock

    from sqlalchemy.orm import Session

    from app.modules.stays.adapters.orm import Escort

    real_scalars = Session.scalars

    def filtered(self, statement, *a, **k):
        rows = real_scalars(self, statement, *a, **k)
        if statement.column_descriptions[0].get("entity") is Escort:
            return []
        return rows

    with mock.patch.object(Session, "scalars", filtered):
        ctx = context.load_context(db, FAR, FAR + dt.timedelta(days=2), None)
    assert ctx.staff == {} and ctx.duty == {}


def test_butlers_on_without_lines(db):
    assert context.butlers_on(db, FAR, [], {}, {}, {}, {}, fund_for(db, FAR, FAR)) == {}


def test_butlers_on_collects_names_once(db):
    cat = db.scalar(select(CategoryState.category_id))
    emp_id = db.scalar(select(Employee.id).where(Employee.full_name.like("Иванов%")))
    r = Reservation(number="CTX4", check_in=FAR, check_out=FAR + dt.timedelta(days=1), category_id=cat)
    db.add(r)
    db.flush()
    line = CoverageLine(day=FAR, employee_id=emp_id, reservation_id=r.id, source="manual")
    db.add(line)
    db.commit()
    try:
        out = context.butlers_on(db, FAR, [r], {r.id: _pieces_of(r)},
                                 {r.id: []}, {}, {}, fund_for(db, FAR, FAR))
        expected = db.get(Employee, emp_id).short_name
        assert out == {r.id: [expected]}
    finally:
        db.delete(line)
        db.delete(r)
        db.commit()


def test_warnings_reuse_daily_result_within_context(db):
    """Повторное чтение предупреждений за день не пересчитывает их даже при пустом результате."""
    from unittest.mock import patch

    ctx = _ctx(db, {}, {}, {})
    with patch.object(context, "day_warnings", wraps=context.day_warnings) as calculate:
        assert ctx.warnings(DAY) == []
        assert ctx.warnings(DAY) == []
    calculate.assert_called_once()
