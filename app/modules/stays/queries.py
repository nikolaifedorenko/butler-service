"""Общая выборка для SQL-адаптеров шахматки и календаря гостей."""

from sqlalchemy import and_, exists, or_, select, union
from sqlalchemy.orm import aliased

from app.modules.guests.models import Guest

from .adapters.orm import CoverageGuest, CoverageLine, Occupant, Reservation
from .domain.reservation_status import OCCUPYING


def _targets(line, res):
    """Строка покрытия относится к брони: прямо или через группу, где у брони в этот день ночь."""
    return or_(
        res.id == line.reservation_id,
        and_(
            line.group_id.is_not(None),
            res.group_id == line.group_id,
            res.check_in <= line.day,
            line.day < res.check_out,
        ),
    )


def line_reservations(employee_id: int):
    """(строка батлера, бронь, к которой она относится) — за всё время."""
    ln, r = aliased(CoverageLine), aliased(Reservation)
    q = select(ln, r).join(r, _targets(ln, r)).where(ln.employee_id == employee_id, r.status.in_(OCCUPYING))
    return q, ln, r


def guest_ids_query(employee_id: int):
    """Гости явных списков батлера (строка на живую бронь или ночь группы — как у «вся бронь»);
    проживающие ночи, которую батлер ведёт строкой «вся бронь / группа», если в ту ночь их явно
    не ведёт другая строка (по брони или её группе); профили, которые батлер завёл сам."""
    eq, eln, _er = line_reservations(employee_id)
    explicit = eq.with_only_columns(CoverageGuest.guest_id).join(CoverageGuest, CoverageGuest.coverage_id == eln.id)
    q, ln, r = line_reservations(employee_id)
    o, x = aliased(Occupant), aliased(CoverageLine)
    whole = (
        q.with_only_columns(o.guest_id)
        .join(o, and_(o.reservation_id == r.id, o.date_from <= ln.day, ln.day < o.date_to))
        .where(
            ~exists().where(CoverageGuest.coverage_id == ln.id),
            ~select(x.id)
            .join(CoverageGuest, CoverageGuest.coverage_id == x.id)
            .where(
                x.day == ln.day,
                CoverageGuest.guest_id == o.guest_id,
                or_(x.reservation_id == r.id, and_(x.group_id.is_not(None), x.group_id == r.group_id)),
            )
            .exists(),
        )
    )
    created = select(Guest.id).where(Guest.created_by_employee_id == employee_id)
    return union(explicit, whole, created)
