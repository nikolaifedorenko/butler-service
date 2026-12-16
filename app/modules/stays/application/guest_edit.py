"""Запись профилей гостей: профиль, связи, пожелания, объединение дублей (§3.2, §8).

Запись профиля — ``stays.edit``; батлер (часть 4 §3) правит только своих гостей и только
разрешённые поля. Операции с предпросмотром (смена кода, пожелания, объединение) идут через
``run_previewed``: предпросмотр откатывается, сохранение фиксируется.
"""
from __future__ import annotations

import datetime as dt
from collections.abc import Callable

from app.core.errors import Forbidden, NotFound
from app.core.operation import Commit
from app.core.principal import Principal
from app.core.time import local_date
from app.modules.fund.application.locking import lock_module
from app.modules.guests.application import guests
from app.modules.guests.application.guest_forms import FormerIn, GuestIn, GuestUpdateIn, LinkIn, MergeIn, PrefsIn
from app.modules.guests.application.profiles_access import profiles
from app.modules.guests.ports.profiles import Guest

from ..ports.duty import DutyPort
from ..ports.guest_reads import GuestReaders
from . import allocation, guest_merge, mine, reservations
from .context import allocation_store, booking_resources, transactional
from .guest_access import butler_id, own_guest, own_link, require_full
from .guest_card import card
from .guest_profile_policy import require_current_revision, should_update_reservations
from .ownership_access import ownership
from .previewed import run_previewed

guest_readers: Callable[[Commit], GuestReaders[Guest]]


def set_guest_readers(factory: Callable[[Commit], GuestReaders[Guest]]) -> None:
    """Подключить чтение в сессии записи, включая предпросмотр без фиксации."""
    global guest_readers
    guest_readers = factory


def _data(data: dict) -> dict:
    if "special_dates" in data:
        return {**data, "special_dates": [
            {"date": d["date"].isoformat(), "what": d["what"]} for d in data["special_dates"]
        ]}
    return data


@transactional
def create(db: Commit, principal: Principal, payload: GuestIn) -> dict:
    data = _data(payload.model_dump())
    if not ownership(db).can_edit(principal):
        # батлер заводит гостя (раздел «Гости», ревью UI 22.11.2026): VIP-код и «особый» —
        # только менеджеры; новый гость сразу «свой» (ведёт тот, кто завёл)
        if data.get("special") or data.get("vip_code_id"):
            raise Forbidden("VIP-код и «особый гость» задаёт менеджер")
        data["special"] = False
        data["vip_code_id"] = None
        g, before = guests.save_guest(db, data, None)
        g.created_by_employee_id = butler_id(principal)
    else:
        g, before = guests.save_guest(db, data, None)
    booking_resources(db).store.audit(principal, "stays_guest", f"guest:{g.id}", {"diff": guests.guest_changes(before, g)})
    return card(guest_readers(db).profile(g))


def update(db: Commit, principal: Principal, gid: int, payload: GuestUpdateIn, *, preview_only: bool,
           duty: DutyPort | None = None) -> dict:
    """Правка профиля. Код сменился и ``update_reservations`` — той же операцией код переходит в
    текущие и будущие брони, где гость главный; предпросмотр показывает, что изменится (окно — от
    сегодня до самого позднего выезда этих броней). ``diff`` — только если код менялся."""
    data = payload.patch()
    lock_module(db)
    g = profiles(db).get(gid, refresh=True)
    if g is None:
        raise guests.GuestError("Гость не найден")
    mine_mode = own_guest(guest_readers(db).access, principal, gid, "stays.edit")
    current = guests.guest_dict(g, with_revision=True)
    revision = current["revision"]
    require_current_revision(payload.revision, revision)
    if mine_mode:
        mine.check_guest_change(current, dict(data))

    resources = booking_resources(db)
    window = None
    update_reservations = should_update_reservations(data, g.vip_code_id, requested=payload.update_reservations)
    if update_reservations:
        today = local_date()
        ahead = reservations.main_reservations(resources, gid, today)
        if ahead:
            window = (today, max(r.check_out for r in ahead) - dt.timedelta(days=1))

    def operation() -> dict:
        saved, before = guests.save_guest(db, dict(data), gid)
        booking_resources(db).store.audit(principal, "stays_guest", f"guest:{saved.id}", {"diff": guests.guest_changes(before, saved)})
        done = 0
        if update_reservations:
            # под замком модуля: состав броней перечитан после записи профиля
            affected = reservations.main_reservations(resources, gid, local_date())
            for r, was in reservations.set_main_code(resources, affected, saved.vip_code_id):
                booking_resources(db).store.audit(principal, "stays_reservation", f"reservation:{r.id}",
                      {"diff": {"vip_code_id": [was, r.vip_code_id]}})
                done += 1
        profile = card(guest_readers(db).profile(saved))
        if preview_only:
            profile["revision"] = revision
        return {"guest": profile, "updated_reservations": done}

    out = run_previewed(resources, operation, preview_only=preview_only,
                        may_overbook="stays.overbook" in principal.gate_permissions,
                        window=window, duty=duty)
    return {"preview": out["preview"], **out["result"], "diff": out["diff"] if window else None,
            "overbook_refused": out["overbook_refused"]}


def set_prefs(db: Commit, principal: Principal, gid: int, payload: PrefsIn, *, preview_only: bool) -> dict:
    """Заменить пожелания гостя целиком. Распределение пересчитывается тут же (брони гостя могут
    переехать): предпросмотр показывает, кто переедет; новый овербукинг без права
    ``stays.overbook`` — 409. ``stays.edit`` — с полным уровнем; батлер — своему гостю."""
    if profiles(db).get(gid) is None:
        raise NotFound("Гость не найден")
    if not own_guest(guest_readers(db).access, principal, gid, "stays.edit"):
        require_full(principal)

    def operation() -> list[dict]:
        before = guests.prefs_of(db, gid)               # под замком модуля (run_operation)
        after = guests.save_prefs(db, gid, [p.model_dump() for p in payload.prefs])
        allocation.run_allocation(allocation_store(db))
        booking_resources(db).store.audit(principal, "stays_guest_prefs", f"guest:{gid}", {"diff": {"prefs": [before, after]}})
        return after

    return run_previewed(booking_resources(db), operation, preview_only=preview_only,
                         may_overbook="stays.overbook" in principal.gate_permissions)


def merge(db: Commit, principal: Principal, payload: MergeIn, *, preview_only: bool) -> dict:
    """Объединение дублей: предпросмотр — что перенесётся, тем же кодом с откатом."""
    require_full(principal)

    def operation() -> dict:
        out = guest_merge.merge_guests(db, payload.keep_id, payload.drop_id)
        booking_resources(db).store.audit(principal, "stays_guest_merge", f"guest:{payload.keep_id}",
              {"drop_id": payload.drop_id, "not_carried": out.pop("not_carried"), "moves": out["moves"]})
        return out

    done = run_previewed(booking_resources(db), operation, preview_only=preview_only,
                         may_overbook="stays.overbook" in principal.gate_permissions)
    return {"preview": done["preview"], **done["result"], "diff": done["diff"],
            "overbook_refused": done["overbook_refused"]}


@transactional
def add_link(db: Commit, principal: Principal, gid: int, payload: LinkIn) -> dict:
    """Связь, при необходимости — с новым гостем и вторым родителем: всё одной записью под
    замком модуля; отказ любой проверки — 422, не создаётся ничего. Батлер — только своему гостю;
    заведённый им новый человек становится его «своим» (часть 4 §3)."""
    butler = own_guest(guest_readers(db).access, principal, gid, "stays.edit")
    if butler:
        # существующая вторая сторона и второй родитель — тоже свои: иначе связью «прямая связь»
        # батлер открыл бы себе чужой профиль (через состав брони); новый человек — свободно
        for other_id in (payload.guest_id, payload.also_parent_id):
            if other_id is not None and not mine.owns_guest(db, butler_id(principal), other_id):
                raise Forbidden("Связать можно только со своим гостем или новым человеком")
    rows, other = guests.add_links(
        db, gid, payload.kind, other_id=payload.guest_id,
        new_guest=payload.new_guest.model_dump() if payload.new_guest else None, former=payload.former,
        other_is_parent=payload.other_is_parent, also_parent_id=payload.also_parent_id,
        expected_parent_ids=payload.expected_parent_ids, also_former_id=payload.also_former_id,
        marriage_start=payload.marriage_start, marriage_end=payload.marriage_end,
        created_by=butler_id(principal) if butler else None)    # заведённый батлером — его «свой»
    if payload.new_guest:
        booking_resources(db).store.audit(principal, "stays_guest", f"guest:{other}", {"created": payload.new_guest.model_dump()})
    for row in rows:
        booking_resources(db).store.audit(principal, "stays_guest_link", f"guest:{row.guest_a_id}",
              {"added": {"guest_id": row.guest_b_id, "kind": row.kind, "link_id": row.id,
                         **_link_audit_state(guests.link_state(row))}})
    return {"id": rows[0].id, "guest_id": other, "ids": [r.id for r in rows]}


def _link_audit_state(state: dict) -> dict:
    return {key: value.isoformat() if isinstance(value, dt.date) else value for key, value in state.items()}


@transactional
def set_link_former(db: Commit, principal: Principal, link_id: int, payload: FormerIn) -> dict:
    """«Бывшие» на линии супругов в редакторе дерева: снять — только если у обоих нет другого
    действующего супруга (422). Батлер — если хотя бы одна сторона своя."""
    own_link(guest_readers(db).access, principal, link_id)
    row, before = guests.update_link(db, link_id, payload.model_dump(exclude_unset=True))
    after = guests.link_state(row)
    old, new = _link_audit_state(before), _link_audit_state(after)
    booking_resources(db).store.audit(principal, "stays_guest_link", f"guest:{row.guest_a_id}",
          {**{key: [old[key], new[key]] for key in old if old[key] != new[key]},
           "guest_id": row.guest_b_id, "link_id": link_id})
    return {"id": row.id, **after}


@transactional
def remove_link(db: Commit, principal: Principal, link_id: int) -> dict:
    """Батлер — если хотя бы одна сторона связи своя."""
    own_link(guest_readers(db).access, principal, link_id)
    row = guests.delete_link(db, link_id)
    booking_resources(db).store.audit(principal, "stays_guest_link", f"guest:{row.guest_a_id}",
          {"removed": {"guest_id": row.guest_b_id, "kind": row.kind, "link_id": link_id}})
    return {"ok": True}
