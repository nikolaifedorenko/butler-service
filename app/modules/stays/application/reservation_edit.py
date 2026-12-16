"""Брони: документ, статусы с no-show, группы совместного проживания (§3.3, §4.7, §9).

Каждая операция пересчитывает распределение по объектам и пишет журнал «было → стало»;
устаревшая версия брони — 409. Предпросмотр — тот же код с откатом (``run_previewed``).
Батлер (часть 4 §4) правит только свою бронь и только разрешённые поля.
"""
from __future__ import annotations

import datetime as dt

from app.core.errors import NotFound, Validation
from app.core.principal import Principal

from ..domain.reservation_groups import GroupCandidate, JoinGroupRuleError, plan_join
from ..ports.duty import DutyPort
from ..ports.edit_lease import EditLeaseStore
from ..ports.reservation_groups import GroupStore
from ..ports.reservation_status import StatusRosterStore
from ..ports.reservations import Reservation
from . import edit_lease, mine, reservations
from .guest_access import butler_id
from .previewed import run_previewed
from .reservation_forms import GroupIn, JoinIn, LeaveIn, ReservationIn, StatusIn
from .reservations import Resources

EDIT_PERMISSIONS = ("stays.edit", "stays.mine_res_edit")


def mine_mode(resources: Resources, principal: Principal, rid: int) -> bool:
    """Без ``stays.edit`` — батлер: только своя бронь (строка покрытия за всё время, часть 4 §4)."""
    if "stays.edit" in principal.gate_permissions:
        return False
    if principal.employee is None or not resources.owns_reservation(principal.employee.id, rid):
        raise mine.MineForbidden("Это не ваша бронь: вы не ведёте её гостей")
    return True


def _result(resources: Resources, r: Reservation) -> dict:
    return reservations.reservation_dict(resources, r, resources.state())


def _window(r: Reservation | None, *docs) -> tuple[dt.date, dt.date]:
    """Дни, на которые операция может повлиять: старые и новые даты брони."""
    starts = [d["check_in"] for d in docs] + ([r.check_in] if r else [])
    ends = [d["check_out"] for d in docs] + ([r.check_out] if r else [])
    return min(starts), max(max(ends) - dt.timedelta(days=1), min(starts))


def _span(rs: list[Reservation]) -> tuple[dt.date, dt.date]:
    return _window(None, *({"check_in": r.check_in, "check_out": r.check_out} for r in rs))


def _cleanup(resources: Resources, principal: Principal, r: Reservation, old_group_id: int | None = None) -> None:
    """Строки покрытия на дни, когда гостей брони уже нет, снимаются с записью в журнал (§4.2)."""
    removed = resources.cleanup(r.id, old_group_id)
    if removed:
        resources.store.audit(principal, "stays_coverage_cleanup", f"reservation:{r.id}", {"days": removed})


def _may_overbook(principal: Principal) -> bool:
    return "stays.overbook" in principal.gate_permissions


def _editable_reservation(resources: Resources, principal: Principal, rid: int) -> Reservation:
    r = resources.store.get(rid)
    if r is None:
        raise NotFound("Бронь не найдена")
    mine_mode(resources, principal, rid)
    return r


def editable_guest_ids(resources: Resources, principal: Principal, rid: int) -> list[int]:
    """Все прежние проживающие в порядке документа, включая завершённые интервалы."""
    row = _editable_reservation(resources, principal, rid)
    return list(dict.fromkeys(o.guest_id for o in resources.store.occupants(row.id, by_date=True)))


def get(resources: Resources, principal: Principal, rid: int) -> dict:
    return reservations.reservation_dict(resources, _editable_reservation(resources, principal, rid))


def editor(resources: Resources, principal: Principal, rid: int, *, leases: EditLeaseStore) -> dict[str, str | None]:
    r = _editable_reservation(resources, principal, rid)
    return {"editor": edit_lease.editor(leases, rid, r.group_id)}


def start_edit(resources: Resources, principal: Principal, rid: int, *, leases: EditLeaseStore) -> dict[str, str]:
    with resources.store.transaction():
        resources.store.lock()
        r = _editable_reservation(resources, principal, rid)
        return {"token": edit_lease.reserve(leases, principal, rid, r.group_id)}


def renew_edit(resources: Resources, principal: Principal, rid: int, token: str, *, leases: EditLeaseStore) -> None:
    with resources.store.transaction():
        resources.store.lock()
        r = _editable_reservation(resources, principal, rid)
        edit_lease.renew(leases, principal, rid, r.group_id, token)


def finish_edit(resources: Resources, principal: Principal, rid: int, token: str, *, leases: EditLeaseStore) -> None:
    with resources.store.transaction():
        resources.store.lock()
        edit_lease.release(leases, principal, rid, token)


def create(resources: Resources, principal: Principal, payload: ReservationIn, *, leases: EditLeaseStore, preview_only: bool,
           duty: DutyPort | None = None) -> dict:
    doc = payload.to_document()

    def operation():
        if payload.group_id is not None:
            edit_lease.guard(leases, principal, [], [payload.group_id])
        r, before = reservations.save_reservation(resources, doc, None, None)
        resources.store.audit(principal, "stays_reservation", f"reservation:{r.id}",
                              {"diff": reservations.diff_of(before, resources, r)})
        return _result(resources, r)
    return run_previewed(resources, operation, preview_only=preview_only, may_overbook=_may_overbook(principal),
                         window=_window(None, doc), duty=duty)


def update(resources: Resources, principal: Principal, rid: int, payload: ReservationIn, *, leases: EditLeaseStore,
           preview_only: bool,
           duty: DutyPort | None = None) -> dict:
    if payload.version is None:
        raise Validation("Не указана версия брони")
    doc = payload.to_document()
    resources.store.lock()
    r0 = resources.store.get(rid)
    if r0 is None:
        raise reservations.ReservationInvalid("Бронь не найдена")
    mine_mode(resources, principal, rid)
    butler: int | None = None             # батлер правит свою бронь (часть 4 §4)
    had: set[int] = set()
    if "stays.edit" not in principal.gate_permissions:
        butler = butler_id(principal)
        current = reservations.reservation_dict(resources, r0, with_escort=False)
        had = {o["guest_id"] for o in current["occupants"]}
        resources.check_change(current, doc)
    lease = edit_lease.guard(leases, principal, [rid], [r0.group_id, payload.group_id],
                             editing_id=rid, token=payload.edit_token)
    window = _window(r0, doc)
    old_group = r0.group_id

    def operation():
        owned_before = resources.owned_among(butler, had) if butler is not None else set()
        r, before = reservations.save_reservation(resources, doc, rid, payload.version)
        resources.store.audit(principal, "stays_reservation", f"reservation:{r.id}",
                              {"diff": reservations.diff_of(before, resources, r)})
        _cleanup(resources, principal, r, old_group)
        if butler is not None:
            resources.check_no_gained(butler, had, owned_before)       # решение 9 — 403
        if lease is not None and not preview_only:
            leases.remove(rid)
        return _result(resources, r)
    return run_previewed(resources, operation, preview_only=preview_only, may_overbook=_may_overbook(principal),
                         window=window, duty=duty)


def change_status(resources: Resources, principal: Principal, rid: int, payload: StatusIn, *, leases: EditLeaseStore,
                  roster: StatusRosterStore, preview_only: bool,
                  duty: DutyPort | None = None) -> dict:
    resources.store.lock()
    r0 = resources.store.get(rid)
    edit_lease.guard(leases, principal, [rid], [r0.group_id] if r0 else [])
    window = _window(r0) if r0 else None

    def operation():
        r, before = reservations.set_status(resources, rid, payload.status, payload.version, payload.new_check_in,
                                            roster=roster)
        resources.store.audit(principal, "stays_reservation_status", f"reservation:{r.id}",
                              {"diff": reservations.diff_of(before, resources, r)})
        _cleanup(resources, principal, r)
        return _result(resources, r)
    return run_previewed(resources, operation, preview_only=preview_only, may_overbook=_may_overbook(principal),
                         window=window, duty=duty)


def cohabit(resources: Resources, rid: int) -> list[dict]:
    """С кем бронь может жить вместе (кандидаты на группу совместного проживания)."""
    try:
        return reservations.cohabit_candidates(resources, rid)
    except reservations.ReservationInvalid as e:
        raise NotFound(str(e)) from e


def join_group(resources: Resources, principal: Principal, payload: JoinIn, *, leases: EditLeaseStore,
               groups: GroupStore[Reservation], preview_only: bool,
               duty: DutyPort | None = None) -> dict:
    """Совместное проживание (§3.3): брони — в одну группу, с предпросмотром размещения."""
    resources.store.lock()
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
            doc = reservations.doc_of(resources, r)
            doc["group_id"] = gid
            updated, before = reservations.save_reservation(resources, doc, rid, r.version)
            saved.append((updated, before, old_group))
        for r, before, old_group in saved:
            resources.store.audit(principal, "stays_reservation", f"reservation:{r.id}",
                                  {"diff": reservations.diff_of(before, resources, r)})
            if old_group is not None:
                _cleanup(resources, principal, r, old_group)
        return {"group_id": gid}
    return run_previewed(resources, operation, preview_only=preview_only, may_overbook=_may_overbook(principal),
                         window=_span(found) if found else None, duty=duty)


def leave_group(resources: Resources, principal: Principal, payload: LeaveIn, *, leases: EditLeaseStore,
                groups: GroupStore[Reservation], preview_only: bool,
                duty: DutyPort | None = None) -> dict:
    resources.store.lock()
    rid = payload.reservation_id
    r0 = groups.bookings([rid]).get(rid)
    edit_lease.guard(leases, principal, [rid], [r0.group_id] if r0 else [])

    def operation() -> dict:
        if r0 is None or r0.group_id is None:
            raise reservations.ReservationInvalid("Бронь не в группе совместного проживания")
        old = r0.group_id
        doc = reservations.doc_of(resources, r0)
        doc["group_id"] = None
        r, before = reservations.save_reservation(resources, doc, rid, r0.version)
        resources.store.audit(principal, "stays_reservation", f"reservation:{r.id}",
                              {"diff": reservations.diff_of(before, resources, r)})
        _cleanup(resources, principal, r, old)
        return _result(resources, r)
    return run_previewed(resources, operation, preview_only=preview_only, may_overbook=_may_overbook(principal),
                         window=_span([r0]) if r0 else None, duty=duty)


def create_group(resources: Resources, principal: Principal, payload: GroupIn, *,
                 groups: GroupStore[Reservation]) -> dict[str, int | str]:
    with resources.store.transaction():
        gid = groups.create(payload.title)
        resources.store.audit(principal, "stays_reservation", f"group:{gid}", {"title": payload.title})
        return {"id": gid, "title": payload.title}
