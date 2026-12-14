"""Брони (§3.3, §4.7, §9): документ брони целиком — поля, переезды, проживающие со своими
датами, сопровождающие, логистика, закрепления; статусы с no-show; защита версией от
одновременной правки. Транзакцией управляет вызывающий сценарий."""
from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal

from app.core.external import ExternalRef
from app.core.time import local_date
from app.modules.fund.application.fund import FundError, changes
from app.modules.fund.application.fund_versions import FundSnapshot, FundTimeline, fund_day
from app.modules.guests.application.vip_codes import check_selectable
from app.modules.guests.ports.dictionaries import GuestDictionaries

from ..domain import reservation_status
from ..domain.halfday import AM, PIECE_BASE, pieces, pos, segments, validate_dates
from ..domain.reservation_document import (
    GroupSchedule,
    ReservationDocument,
    normalize_schedule,
    occupancy_error,
    valid_group_moves,
)
from ..domain.reservation_placement import PinState, effective_pin, pin_target, plan_pin
from ..domain.reservation_status import STATUS_TITLES as STATUS_TITLES
from ..ports.reservation_status import StatusRosterStore
from ..ports.reservations import Assignment, Reservation, ReservationStore
from . import allocation
from .preview import Preview


@dataclass(frozen=True)
class Resources(Preview[ReservationStore]):
    dictionaries: GuestDictionaries[Decimal]
    fund_on: Callable[[dt.date], FundSnapshot]
    fund_for_stays: Callable[[dt.date, dt.date], FundTimeline]
    category_exists: Callable[[int], bool]
    unit_exists: Callable[[int], bool]
    version_cuts: Callable[[], list[int]]
    validate_fields: Callable[[dict], dict]
    searchable_codes: Callable[[], set[str]]
    allocate: Callable[[], allocation.AllocationState]
    escort: Callable[[Reservation], dict]
    cleanup: Callable[[int, int | None], list[dict]]
    owns_reservation: Callable[[int, int], bool]
    check_change: Callable[[dict, ReservationDocument], None]
    owned_among: Callable[[int, set[int]], set[int]]
    check_no_gained: Callable[[int, set[int], set[int]], None]


SCALARS = ("number", "check_in", "check_out", "early", "late", "category_id", "paid_category_id", "label_id",
           "customer", "note", "escort_mode", "vip_code_id", "group_id")
COMPANION_KINDS = {"security", "driver", "nanny", "pet", "other"}
LOGISTICS_KINDS = {"flight", "transfer", "car"}


class ReservationError(FundError):
    """Ошибка операции с бронью."""


class ReservationConflict(ReservationError):
    """Бронь изменилась с момента открытия → 409."""

    status_code = 409

    def __init__(self, msg: str = "Бронь изменилась — обновите"):
        super().__init__(msg)


class ReservationInvalid(ReservationError):
    """Ошибка ввода → 422."""


def _d(v) -> str | None:
    return v.isoformat() if isinstance(v, dt.date) else v


def _check_paid_category(resources: Resources, doc: ReservationDocument) -> None:
    """«Оплата за» — категория, существующая в фонде на дату заезда (категории постоянны по id,
    а состав фонда зависит от версии). Совпадающая с категорией брони проверяется как она сама."""
    paid = doc.get("paid_category_id")
    if paid is None or paid == doc["category_id"]:
        return
    try:
        known = paid in resources.fund_on(doc["check_in"]).categories
    except LookupError:
        known = False
    if not known:
        raise ReservationInvalid("Категория «оплата за» отсутствует в фонде на дату заезда")


def _check_refs(resources: Resources, doc: ReservationDocument) -> None:
    if not resources.category_exists(doc["category_id"]):
        raise ReservationInvalid("Категория не найдена")
    _check_paid_category(resources, doc)
    for m in doc["moves"]:
        if not resources.category_exists(m["category_id"]):
            raise ReservationInvalid("Категория переезда не найдена")
    if (label_id := doc.get("label_id")) is not None and not resources.store.label_exists(label_id):
        raise ReservationInvalid("Метка не найдена")
    if (group_id := doc.get("group_id")) is not None and not resources.store.group_exists(group_id):
        raise ReservationInvalid("Группа совместного проживания не найдена")
    gids = {o["guest_id"] for o in doc["occupants"]}
    if gids and len(resources.store.guest_ids(gids)) != len(gids):
        raise ReservationInvalid("Гость не найден")
    n_segments = len(doc["moves"]) + 1
    for seg, uid in (doc.get("pins") or {}).items():
        if not 0 <= int(seg) < n_segments:
            raise ReservationInvalid("Закрепление для несуществующего сегмента")
        if uid is not None and not resources.unit_exists(uid):
            raise ReservationInvalid("Объект закрепления не найден")
    for c in doc["companions"]:
        if c["kind"] not in COMPANION_KINDS:
            raise ReservationInvalid("Неизвестный тип сопровождающего")
    for lg in doc["logistics"]:
        if lg["kind"] not in LOGISTICS_KINDS:
            raise ReservationInvalid("Неизвестный тип логистики")


def _check_group(doc: ReservationDocument, members: list[Reservation]) -> None:
    """Переезды группы должны попадать в проживание каждого её члена."""
    for member in members:
        if not valid_group_moves(member.check_in, member.check_out, doc["moves"]):
            raise ReservationInvalid(f"Переезд группы вне дат брони {member.number or member.id}")


def reservation_snapshot(resources: Resources, r: Reservation) -> dict:
    """Плоский снимок брони для журнала «было → стало» (§3.6)."""
    moves = resources.store.moves(r.id)
    rows = resources.store.assignments(r.id, ordered=True)
    # обозначение — по фонду части (фонд меняется версиями с вечера даты)
    starts = {p.index: fund_day(p.start_pos) for p in pieces(
        segments(r.check_in, r.check_out, r.early, r.late, r.category_id, moves),
        [*resources.version_cuts(), *(a.start_pos for a in rows if a.start_pos is not None)])}
    fund = resources.fund_for_stays(r.check_in, r.check_out)
    units = [u.label if a.unit_id and (u := fund.unit(a.unit_id, starts.get(a.seg_index, r.check_in))) else None
             for a in rows]
    occ = [[o.guest_id, _d(o.date_from), _d(o.date_to), o.role] for o in
           resources.store.occupants(r.id, by_date=False)]
    return {**{k: _d(getattr(r, k)) for k in SCALARS}, "status": r.status,
            "paid_category_id": r.paid_category_id or r.category_id,
            "fields": r.fields,
            "moves": [[_d(d), c] for d, c in moves], "units": units, "occupants": occ}


def _main_on_arrival(occupants, check_in: dt.date) -> int | None:
    """Главный гость брони — с ролью «главный» на ночь заезда (§3.1)."""
    return next((o["guest_id"] for o in occupants
                 if o["role"] == "main" and o["date_from"] <= check_in < o["date_to"]), None)


def _guest_code(resources: Resources, guest_id: int | None) -> int | None:
    """VIP-код из профиля гостя; гостя нет — кода нет."""
    return resources.store.guest_code(guest_id) if guest_id is not None else None


def _vip_code(resources: Resources, r: Reservation, doc: ReservationDocument, rid: int | None) -> int | None:
    """Код брони (§3.1): ручной выбор в этом сохранении побеждает; иначе при создании и смене
    главного — код из профиля главного гостя, поверх прежнего; иначе прежний. Архивный код
    выбрать вручную нельзя (422), а код профиля главного его принимает — он уже стоит у гостя
    (форма присылает его явно, подставив при выборе главного)."""
    prev = r.vip_code_id if rid is not None else None
    main = _main_on_arrival(doc["occupants"], doc["check_in"])
    if doc.get("vip_code_id") != prev:
        code = doc.get("vip_code_id")
        own = _guest_code(resources, main)
        if code != own:
            check_selectable(resources.dictionaries, code, prev)
    elif rid is None or main != _main_on_arrival(
            [{"guest_id": o.guest_id, "role": o.role, "date_from": o.date_from, "date_to": o.date_to}
             for o in resources.store.occupants_of([rid])], r.check_in):
        code = _guest_code(resources, main)
    else:
        code = prev
    return code


def main_reservations(resources: Resources, guest_id: int, today: dt.date) -> list[Reservation]:
    """Текущие и будущие брони (check_out > сегодня), где гость — главный на ночь заезда (§3.1)."""
    cand = resources.store.main_candidates(guest_id, today)
    if not cand:
        return []
    occ: dict[int, list[dict]] = {}
    for o in resources.store.occupants_of([r.id for r in cand]):
        occ.setdefault(o.reservation_id, []).append({"guest_id": o.guest_id, "role": o.role,
                                                     "date_from": o.date_from, "date_to": o.date_to})
    return [r for r in cand if _main_on_arrival(occ.get(r.id, []), r.check_in) == guest_id]


def guest_profile_extra(resources: Resources, guest_id: int, code_id: int | None) -> dict:
    """К карточке гостя: его VIP-код (с названием) и число броней, куда смена кода дойдёт."""
    return {"vip_code": vip_code_of(resources.dictionaries, code_id),
            "main_current": len(main_reservations(resources, guest_id, local_date()))}


def set_main_code(resources: Resources, rs: list[Reservation], code_id: int | None) -> list[tuple[Reservation, int | None]]:
    """Код брони — из профиля главного гостя (смена кода в профиле, §3.1) → [(бронь, прежний код)]
    только для тех, у кого он сменился; версия растёт — открытая форма получит 409."""
    done = []
    for r in rs:
        if r.vip_code_id != code_id:
            done.append((r, r.vip_code_id))
            r.vip_code_id = code_id
            r.version += 1
    resources.store.flush()
    return done


def save_reservation(resources: Resources, doc: ReservationDocument, rid: int | None,
                     expected_version: int | None) -> tuple[Reservation, dict]:
    """Создать или заменить документ брони. Возвращает бронь и снимок «до» (пустой для новой)."""
    if rid is None:
        r = resources.store.new(doc.get("status") or "confirmed")
        if r.status not in ("tentative", "confirmed"):
            raise ReservationInvalid("Новая бронь — предварительная или подтверждённая")
        before: dict = {}
    else:
        found = resources.store.get(rid)
        if found is None:
            raise ReservationInvalid("Бронь не найдена")
        r = found
        if r.version != expected_version:
            raise ReservationConflict()
        before = reservation_snapshot(resources, r)
    group_id = doc.get("group_id")
    joining = group_id is not None and (rid is None or r.group_id != group_id)
    others = resources.store.others(group_id, rid)
    schedule = None
    if joining and others:
        first = others[0]
        schedule = GroupSchedule(first.category_id, resources.store.moves(first.id))
    doc = normalize_schedule(doc, schedule)
    errors = validate_dates(doc["check_in"], doc["check_out"], [m["move_date"] for m in doc["moves"]])
    if errors:
        raise ReservationInvalid(errors[0])
    _check_refs(resources, doc)
    if error := occupancy_error(doc["check_in"], doc["check_out"], doc["occupants"]):
        raise ReservationInvalid(error)
    _check_group(doc, others)
    fields = resources.validate_fields(doc.get("fields") or {})
    doc = {**doc, "vip_code_id": _vip_code(resources, r, doc, rid)}

    for key, value in doc.items():
        if key in SCALARS:
            setattr(r, key, value)
    r.fields = fields
    r.search_text = reservation_search_text(r, resources.searchable_codes())
    r.version += 1
    if rid is None:
        resources.store.add(r)
    resources.store.flush()
    resources.store.replace_children(r.id, doc)
    # Внутренняя частичная команда может сохранить группу, не передав group_id.
    members = others if r.group_id == group_id else resources.store.others(r.group_id, r.id)
    moves = sorted((m["move_date"], m["category_id"]) for m in doc["moves"])
    versioned = resources.store.sync_moves(members, r.category_id, moves)
    versioned.add(r.id)
    _apply_pins(resources, [r, *members], moves, doc.get("pins"), versioned)
    resources.allocate()
    return r, before


def upsert_reservation(resources: Resources, ref: ExternalRef, doc: ReservationDocument) -> tuple[Reservation, dict, bool]:
    """Бронь из внешней системы: найдена по «система, экземпляр, id» — заменяется документом, иначе
    создаётся. Версия берётся у найденной брони: внешняя система — источник истины, спор о версии
    с ней не ведётся. Возвращает бронь, снимок «до» (пустой у новой) и признак «создана»."""
    resources.store.lock()            # поиск и запись — под одним замком: два импорта не создадут двух броней
    found = resources.store.find_external(ref)
    if found is None:
        r, before = save_reservation(resources, doc, None, None)
        resources.store.set_external(r, ref)
        resources.store.flush()
        return r, before, True
    r, before = save_reservation(resources, doc, found.id, found.version)
    return r, before, False


def _apply_pins(resources: Resources, members: list[Reservation], moves: list[tuple[dt.date, int]],
                pins: dict[int, int | None] | None, versioned: set[int]) -> None:
    """Закрепление группы применяется к частям каждого её члена."""
    if not pins:
        return
    rows: dict[tuple[int, int], dict[int, Assignment]] = {}
    starts: dict[int, list[int]] = {}
    for row in resources.store.pin_rows([member.id for member in members]):
        rows.setdefault((row.reservation_id, row.seg_index // PIECE_BASE), {})[row.seg_index] = row
        if row.start_pos is not None:
            starts.setdefault(row.reservation_id, []).append(row.start_pos)
    cuts, morning = resources.version_cuts(), pos(local_date(), AM)
    for member in members:
        changed = False
        live: dict[int, list[int]] = {}
        stays = segments(member.check_in, member.check_out, member.early, member.late, member.category_id, moves)
        for piece in pieces(stays, allocation.own_cuts(cuts, starts, member.id)):
            if piece.end_pos >= morning:
                live.setdefault(piece.seg_index, []).append(piece.index)
        for seg, unit_id in pins.items():
            index = int(seg)
            parts = rows.get((member.id, index), {})
            states = {i: PinState(part.unit_id, part.pinned, part.pin_unit_id) for i, part in parts.items()}
            plan = plan_pin(states, live.get(index, []), unit_id)
            if plan.assignments or plan.clear_ids:
                resources.store.apply_pins(member.id, parts, plan)
                changed = True
        if changed and member.id not in versioned:
            member.version += 1
    resources.store.flush()


def set_status(resources: Resources, rid: int, status: str, expected_version: int,
               new_check_in: dt.date | None = None, *, roster: StatusRosterStore) -> tuple[Reservation, dict]:
    r = resources.store.get(rid)
    if r is None:
        raise ReservationInvalid("Бронь не найдена")
    if r.version != expected_version:
        raise ReservationConflict()
    try:
        late = reservation_status.check_transition(r.status, status, check_in=r.check_in, today=local_date())
        before = reservation_snapshot(resources, r)
        if late:
            arrival = reservation_status.late_arrival_date(r.check_in, new_check_in)
            if errors := validate_dates(arrival, r.check_out, roster.move_dates(rid)):
                raise ReservationInvalid(errors[0])
            plan = reservation_status.plan_arrival_roster(arrival, r.check_out, roster.occupants(rid))
            roster.apply(rid, plan)
            r.check_in = arrival
    except reservation_status.StatusRuleError as error:
        raise ReservationInvalid(str(error)) from error
    r.status = status
    r.version += 1
    resources.store.flush()
    resources.allocate()
    return r, before


def reservation_search_text(r: Reservation, searchable: set[str]) -> str:
    fields = r.fields
    parts = [r.number, r.customer, *(str(v) for k, v in fields.items() if k in searchable)]
    return " ".join(p for p in parts if p).lower()[:1000]


def reindex_search(resources: Resources) -> int:
    """Пересчёт ``search_text`` броней после изменения флага «искать по полю»."""
    codes = resources.searchable_codes()
    n = 0
    for r in resources.store.all_bookings():
        r.search_text = reservation_search_text(r, codes)
        n += 1
    resources.store.flush()
    return n


def vip_code_of(dictionaries: GuestDictionaries[Decimal], code_id: int | None) -> dict | None:
    """Код брони для формы и карточки; архивный — с пометкой (остаётся, где стоит)."""
    c = dictionaries.code(code_id) if code_id is not None else None
    return {"id": c.id, "code": c.code, "title": c.title, "archived": bool(c.archived)} if c else None


def reservation_dict(resources: Resources, r: Reservation, state: allocation.AllocationState | None = None,
                     with_escort: bool = True) -> dict:
    """Документ брони для формы правки (уровень «полный», только stays.edit). with_escort —
    сопровождение по ночам (контекст покрытия на даты брони); операциям поверх документа не нужно."""
    moves = resources.store.moves(r.id)
    segs = segments(r.check_in, r.check_out, r.early, r.late, r.category_id, moves)
    # сегмент формы: закреплён, если закреплена любая часть, — объект закрепления по тому же
    # правилу, что у распределения (effective_pin: последняя живая закреплённая часть); его форма шлёт
    # обратно, и _apply_pins видит «без изменений». Иначе — объект первой части
    morning = pos(local_date(), AM)
    rows = resources.store.assignments(r.id, ordered=False)
    live = {p.index for p in pieces(segs, [*resources.version_cuts(), *(a.start_pos for a in rows if a.start_pos is not None)])
            if p.end_pos >= morning}
    first: dict[int, int | None] = {}
    pin_rows: dict[int, dict[int, int]] = {}
    for a in rows:
        if a.seg_index % PIECE_BASE == 0:
            first[a.seg_index // PIECE_BASE] = a.unit_id
        if (t := pin_target(a.unit_id, a.pinned, a.pin_unit_id)) is not None:
            pin_rows.setdefault(a.seg_index // PIECE_BASE, {})[a.seg_index] = t
    pinned = {seg: effective_pin(rows, live) for seg, rows in pin_rows.items()}
    occ = resources.store.occupants(r.id, by_date=True)
    names = resources.store.guests({o.guest_id for o in occ}) if occ else {}
    return {
        "id": r.id, "version": r.version, "status": r.status, "status_title": STATUS_TITLES[r.status],
        **{k: _d(getattr(r, k)) for k in SCALARS}, "fields": r.fields, "external": resources.store.external(r),
        "paid_category_id": r.paid_category_id or r.category_id,
        "moves": [{"move_date": _d(d), "category_id": c} for d, c in moves],
        "segments": [{"index": s.index, "category_id": s.category_id, "start": _d(s.start), "end": _d(s.end),
                      "unit_id": pinned[s.index] if s.index in pinned else first.get(s.index),
                      "pinned": s.index in pinned} for s in segs],
        "occupants": [{"id": o.id, "guest_id": o.guest_id, "date_from": _d(o.date_from),
                       "date_to": _d(o.date_to), "role": o.role,
                       "name": names[o.guest_id].name if o.guest_id in names else "",
                       "special": bool(names[o.guest_id].special) if o.guest_id in names else False,
                       "vip_code_id": names[o.guest_id].vip_code_id if o.guest_id in names else None}
                      for o in occ],
        "companions": [{"kind": c.kind, "description": c.description} for c in
                       resources.store.companions(r.id)],
        "logistics": [{"kind": lg.kind, "date": _d(lg.date), "time": lg.time, "description": lg.description}
                      for lg in resources.store.logistics(r.id)],
        "warnings": allocation.warnings_for(state or resources.state(), r.id),
        "vip_code": vip_code_of(resources.dictionaries, r.vip_code_id),
        **({"escort": resources.escort(r)} if with_escort else {}),
    }


def diff_of(before: dict, resources: Resources, r: Reservation) -> dict:
    return changes(before, reservation_snapshot(resources, r))


def doc_of(resources: Resources, r: Reservation) -> ReservationDocument:
    """Документ брони как его прислала бы форма — для операций поверх save_reservation."""
    d = reservation_dict(resources, r, with_escort=False)
    day = dt.date.fromisoformat
    return {"number": r.number, "check_in": r.check_in, "check_out": r.check_out, "early": r.early, "late": r.late,
            "category_id": r.category_id, "paid_category_id": d["paid_category_id"], "label_id": r.label_id,
            "customer": r.customer, "note": r.note, "escort_mode": r.escort_mode, "vip_code_id": r.vip_code_id,
            "fields": r.fields, "group_id": r.group_id, "pins": None,
            "moves": [{"move_date": day(m["move_date"]), "category_id": m["category_id"]} for m in d["moves"]],
            "occupants": [{"id": o["id"], "guest_id": o["guest_id"], "role": o["role"],
                           "date_from": day(o["date_from"]), "date_to": day(o["date_to"])} for o in d["occupants"]],
            "companions": d["companions"],
            "logistics": [{"kind": lg["kind"], "date": day(lg["date"]) if lg["date"] else None,
                           "time": lg["time"], "description": lg["description"]} for lg in d["logistics"]]}


def cohabit_candidates(resources: Resources, rid: int) -> list[dict]:
    """С кем бронь может проживать вместе (§3.3): та же категория, даты пересекаются."""
    r = resources.store.get(rid)
    if r is None:
        raise ReservationInvalid("Бронь не найдена")
    rows = resources.store.overlapping(r, reservation_status.OCCUPYING)
    mains: dict[int, int] = {}
    if rows:
        for o in resources.store.mains([x.id for x in rows]):
            mains.setdefault(o.reservation_id, o.guest_id)
    names = {gid: guest.name for gid, guest in resources.store.guests(set(mains.values())).items()} if mains else {}
    return [{"reservation_id": x.id, "number": x.number, "check_in": _d(x.check_in), "check_out": _d(x.check_out),
             "group_id": x.group_id, "main_guest": names.get(mains.get(x.id, 0), "")} for x in rows]
