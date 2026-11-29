"""Брони: документ, статусы с no-show, группы совместного проживания (§3.3, §4.7, §9).

Каждая операция пересчитывает распределение по объектам и пишет журнал «было → стало»;
устаревшая версия брони — 409. Предпросмотр — тот же код с откатом (``run_previewed``).
Батлер (часть 4 §4) правит только свою бронь и только разрешённые поля.
"""
from __future__ import annotations

import datetime as dt

from sqlalchemy.orm import Session

from app.core.audit import audit
from app.core.auth import Principal
from app.core.db import transactional
from app.core.errors import NotFound, Validation
from app.modules.fund.application.locking import lock_module

from ..adapters.orm import Reservation
from ..domain.reservation_groups import GroupCandidate, JoinGroupRuleError, plan_join
from ..ports.duty import DutyPort
from ..ports.edit_lease import EditLeaseStore
from ..ports.reservation_groups import GroupStore
from ..ports.reservation_status import StatusRosterStore
from . import allocation, coverage, edit_lease, mine, reservations
from .guest_access import butler_id
from .previewed import run_previewed
from .reservation_forms import GroupIn, JoinIn, LeaveIn, ReservationIn, StatusIn


def mine_mode(db: Session, principal: Principal, rid: int) -> bool:
    """Без ``stays.edit`` — батлер: только своя бронь (строка покрытия за всё время, часть 4 §4)."""
    if "stays.edit" in principal.gate_permissions:
        return False
    if principal.employee is None or not mine.owns_reservation(db, principal.employee.id, rid):
        raise mine.MineForbidden("Это не ваша бронь: вы не ведёте её гостей")
    return True


def _result(db: Session, r: Reservation) -> dict:
    return reservations.reservation_dict(db, r, allocation.current_state(db))


def _window(r: Reservation | None, *docs) -> tuple[dt.date, dt.date]:
    """Дни, на которые операция может повлиять: старые и новые даты брони."""
    starts = [d["check_in"] for d in docs] + ([r.check_in] if r else [])
    ends = [d["check_out"] for d in docs] + ([r.check_out] if r else [])
    return min(starts), max(max(ends) - dt.timedelta(days=1), min(starts))


def _span(rs: list[Reservation]) -> tuple[dt.date, dt.date]:
    return _window(None, *({"check_in": r.check_in, "check_out": r.check_out} for r in rs))


def _cleanup(db: Session, principal: Principal, r: Reservation, old_group_id: int | None = None) -> None:
    """Строки покрытия на дни, когда гостей брони уже нет, снимаются с записью в журнал (§4.2)."""
    removed = coverage.cleanup_lines(db, r.id, old_group_id)
    if removed:
        audit(db, principal, "stays_coverage_cleanup", f"reservation:{r.id}", {"days": removed})


def _may_overbook(principal: Principal) -> bool:
    return "stays.overbook" in principal.gate_permissions


def _editable_reservation(db: Session, principal: Principal, rid: int) -> Reservation:
    r = db.get(Reservation, rid)
    if r is None:
        raise NotFound("Бронь не найдена")
    mine_mode(db, principal, rid)
    return r


def get(db: Session, principal: Principal, rid: int) -> dict:
    return reservations.reservation_dict(db, _editable_reservation(db, principal, rid))


def editor(db: Session, principal: Principal, rid: int, *, leases: EditLeaseStore) -> dict[str, str | None]:
    r = _editable_reservation(db, principal, rid)
    return {"editor": edit_lease.editor(leases, rid, r.group_id)}


@transactional
def start_edit(db: Session, principal: Principal, rid: int, *, leases: EditLeaseStore) -> dict[str, str]:
    lock_module(db)
    r = _editable_reservation(db, principal, rid)
    return {"token": edit_lease.reserve(leases, principal, rid, r.group_id)}


@transactional
def renew_edit(db: Session, principal: Principal, rid: int, token: str, *, leases: EditLeaseStore) -> None:
    lock_module(db)
    r = _editable_reservation(db, principal, rid)
    edit_lease.renew(leases, principal, rid, r.group_id, token)


@transactional
def finish_edit(db: Session, principal: Principal, rid: int, token: str, *, leases: EditLeaseStore) -> None:
    lock_module(db)
    edit_lease.release(leases, principal, rid, token)


def create(db: Session, principal: Principal, payload: ReservationIn, *, leases: EditLeaseStore, preview_only: bool,
           duty: DutyPort | None = None) -> dict:
    doc = payload.to_document()

    def operation():
        if payload.group_id is not None:
            edit_lease.guard(leases, principal, [], [payload.group_id])
        r, before = reservations.save_reservation(db, doc, None, None)
        audit(db, principal, "stays_reservation", f"reservation:{r.id}",
              {"diff": reservations.diff_of(before, db, r)})
        return _result(db, r)
    return run_previewed(db, operation, preview_only=preview_only, may_overbook=_may_overbook(principal),
                         window=_window(None, doc), duty=duty)


def update(db: Session, principal: Principal, rid: int, payload: ReservationIn, *, leases: EditLeaseStore,
           preview_only: bool,
           duty: DutyPort | None = None) -> dict:
    if payload.version is None:
        raise Validation("Не указана версия брони")
    doc = payload.to_document()
    lock_module(db)
    r0 = db.get(Reservation, rid)
    if r0 is None:
        raise reservations.ReservationInvalid("Бронь не найдена")
    mine_mode(db, principal, rid)
    butler: int | None = None             # батлер правит свою бронь (часть 4 §4)
    had: set[int] = set()
    if "stays.edit" not in principal.gate_permissions:
        butler = butler_id(principal)
        current = reservations.reservation_dict(db, r0, with_escort=False)
        had = {o["guest_id"] for o in current["occupants"]}
        mine.check_reservation_change(db, current, doc)
    lease = edit_lease.guard(leases, principal, [rid], [r0.group_id, payload.group_id],
                             editing_id=rid, token=payload.edit_token)
    window = _window(r0, doc)
    old_group = r0.group_id

    def operation():
        owned_before = mine.owned_among(db, butler, had) if butler is not None else set()
        r, before = reservations.save_reservation(db, doc, rid, payload.version)
        audit(db, principal, "stays_reservation", f"reservation:{r.id}",
              {"diff": reservations.diff_of(before, db, r)})
        _cleanup(db, principal, r, old_group)
        if butler is not None:
            mine.check_no_gained_guests(db, butler, had, owned_before)       # решение 9 — 403
        if lease is not None and not preview_only:
            leases.remove(rid)
        return _result(db, r)
    return run_previewed(db, operation, preview_only=preview_only, may_overbook=_may_overbook(principal),
                         window=window, duty=duty)


def change_status(db: Session, principal: Principal, rid: int, payload: StatusIn, *, leases: EditLeaseStore,
                  roster: StatusRosterStore, preview_only: bool,
                  duty: DutyPort | None = None) -> dict:
    lock_module(db)
    r0 = db.get(Reservation, rid)
    edit_lease.guard(leases, principal, [rid], [r0.group_id] if r0 else [])
    window = _window(r0) if r0 else None

    def operation():
        r, before = reservations.set_status(db, rid, payload.status, payload.version, payload.new_check_in,
                                            roster=roster)
        audit(db, principal, "stays_reservation_status", f"reservation:{r.id}",
              {"diff": reservations.diff_of(before, db, r)})
        _cleanup(db, principal, r)
        return _result(db, r)
    return run_previewed(db, operation, preview_only=preview_only, may_overbook=_may_overbook(principal),
                         window=window, duty=duty)


def cohabit(db: Session, rid: int) -> list[dict]:
    """С кем бронь может жить вместе (кандидаты на группу совместного проживания)."""
    try:
        return reservations.cohabit_candidates(db, rid)
    except reservations.ReservationInvalid as e:
        raise NotFound(str(e)) from e


def join_group(db: Session, principal: Principal, payload: JoinIn, *, leases: EditLeaseStore,
               groups: GroupStore[Reservation], preview_only: bool,
               duty: DutyPort | None = None) -> dict:
    """Совместное проживание (§3.3): брони — в одну группу, с предпросмотром размещения."""
    lock_module(db)
    ids = tuple(dict.fromkeys(payload.reservation_ids))
    bookings = groups.bookings(ids)
    selected = [bookings.get(rid) for rid in ids]
    found = [r for r in selected if r is not None]
    edit_lease.guard(leases, principal, ids, [r.group_id for r in found])

    def operation() -> dict[str, int]:
        try:
            plan = plan_join([GroupCandidate(r.id, r.status, r.category_id, r.group_id) if r is not None else None
                              for r in selected])
        except JoinGroupRuleError as error:
            raise reservations.ReservationInvalid(str(error)) from error
        gid = groups.create("") if plan.group_id is None else plan.group_id
        saved: list[tuple[Reservation, dict, int | None]] = []
        for rid in plan.reservation_ids:
            r = bookings[rid]
            old_group = r.group_id
            doc = reservations.doc_of(db, r)
            doc["group_id"] = gid
            updated, before = reservations.save_reservation(db, doc, rid, r.version)
            saved.append((updated, before, old_group))
        for r, before, old_group in saved:
            audit(db, principal, "stays_reservation", f"reservation:{r.id}",
                  {"diff": reservations.diff_of(before, db, r)})
            if old_group is not None:
                _cleanup(db, principal, r, old_group)
        return {"group_id": gid}
    return run_previewed(db, operation, preview_only=preview_only, may_overbook=_may_overbook(principal),
                         window=_span(found) if found else None, duty=duty)


def leave_group(db: Session, principal: Principal, payload: LeaveIn, *, leases: EditLeaseStore,
                groups: GroupStore[Reservation], preview_only: bool,
                duty: DutyPort | None = None) -> dict:
    lock_module(db)
    rid = payload.reservation_id
    r0 = groups.bookings([rid]).get(rid)
    edit_lease.guard(leases, principal, [rid], [r0.group_id] if r0 else [])

    def operation() -> dict:
        if r0 is None or r0.group_id is None:
            raise reservations.ReservationInvalid("Бронь не в группе совместного проживания")
        old = r0.group_id
        doc = reservations.doc_of(db, r0)
        doc["group_id"] = None
        r, before = reservations.save_reservation(db, doc, rid, r0.version)
        audit(db, principal, "stays_reservation", f"reservation:{r.id}",
              {"diff": reservations.diff_of(before, db, r)})
        _cleanup(db, principal, r, old)
        return _result(db, r)
    return run_previewed(db, operation, preview_only=preview_only, may_overbook=_may_overbook(principal),
                         window=_span([r0]) if r0 else None, duty=duty)


@transactional
def create_group(db: Session, principal: Principal, payload: GroupIn, *,
                 groups: GroupStore[Reservation]) -> dict[str, int | str]:
    gid = groups.create(payload.title)
    audit(db, principal, "stays_reservation", f"group:{gid}", {"title": payload.title})
    return {"id": gid, "title": payload.title}
