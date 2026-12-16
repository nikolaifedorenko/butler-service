"""Чтение профилей гостей: подбор, раздел «Гости», карточка, история, пожелания, семья (§3.2, §4, §8).

Список с фамилиями — ``stays.view``, карточка целиком — ``stays.guests``; батлер (часть 4 §3) —
только свои гости. Роутер проверяет право эндпоинта, остальные проверки — здесь.
"""
from __future__ import annotations

import datetime as dt
from typing import Literal, TypedDict

from app.core.errors import Forbidden, NotFound
from app.core.principal import Principal
from app.modules.guests.application.family_view import FamilyView
from app.modules.guests.application.guests import format_phone
from app.modules.stays.application import reservation_edit
from app.modules.stays.application.guests_list import GuestQuery
from app.modules.stays.application.reservations import Resources
from app.modules.stays.application.visibility import Level, at_least

from ..ports.guests import GuestProfile, GuestReader

type Guests = GuestReader[GuestQuery, FamilyView]


CARD_PERMISSIONS = ("stays.guests", "stays.mine", "stays.mine_guest_edit")
FAMILY_PERMISSIONS = ("stays.view", "stays.occupancy", *CARD_PERMISSIONS)


class LinkedGuest(TypedDict):
    guest_id: int
    name: str
    label: str


class LinkedGuests(TypedDict):
    guests: list[LinkedGuest]
    partial: bool


def linked_guests(resources: Resources, reader: Guests, principal: Principal, rid: int) -> LinkedGuests:
    """Состав доступной для правки брони. Отказ на чтение источника не раскрываем."""
    occupants = reservation_edit.editable_guest_ids(resources, principal, rid)
    present = set(occupants)
    perms = principal.gate_permissions
    full = "stays.guests" in perms
    # Та же принадлежность, что check_guest, сразу для всех проживающих.
    owned = (reader.owned(principal.employee.id, present)
             if not full and principal.employee is not None and not perms.isdisjoint(CARD_PERMISSIONS) else set())
    cards = [gid for gid in occupants if full or gid in owned]
    families: list[int] = []
    if not perms.isdisjoint(FAMILY_PERMISSIONS):
        if full or at_least(reader.level(principal), "names"):
            families = occupants
        elif "stays.mine_guest_edit" in perms:
            families = cards

    found: dict[int, LinkedGuest] = {}
    partial = False
    if cards:
        try:
            for gid, name, label in reader.direct_guests(cards):
                if gid not in present:
                    found[gid] = {"guest_id": gid, "name": name, "label": label}
        except NotFound:
            partial = True
    if families:
        try:
            for gid, name, label in reader.related_guests(families, full=full):
                if gid not in present and gid not in found:
                    found[gid] = {"guest_id": gid, "name": name, "label": label}
        except NotFound:
            partial = True
    return {"guests": list(found.values()), "partial": partial}


def guest(reader: Guests, gid: int) -> GuestProfile:
    g = reader.profile(gid)
    if g is None:
        raise NotFound("Гость не найден")
    return g


def search(reader: Guests, principal: Principal, q: str, mine_only: bool, *, details: bool = False) -> list[dict]:
    """Телефон и дата рождения для подбора запрашиваются с details=1 и полным доступом к профилям.
    Полный уровень ищет по ФИО, телефону, дате рождения, почте и полям с поиском.
    Ниже полного уровня поиск только по ФИО (решение 8).
    ``mine_only`` — только свои гости батлера (редактор связей, часть 4 §3)."""
    full = "stays.guests" in principal.gate_permissions
    if mine_only:
        found = [] if principal.employee is None else reader.search(q, full, principal.employee.id)
    else:
        found = reader.search(q, full)
    codes = reader.codes() if any(g.vip_code_id for g in found) else {}
    return [{"id": g.id, "last_name": g.last_name, "first_name": g.first_name,
             "middle_name": g.middle_name, "special": bool(g.special),
             "vip_code_id": g.vip_code_id, "vip_code": codes.get(g.vip_code_id or 0, ("", False))[0],
             "short": g.short,
             **({"phone": format_phone(g.phone) or None, "birth_date": g.birth_date}
                if details and full else {})}
            for g in found]


def tab(reader: Guests, principal: Principal, *, q: str, special: bool, vip_code_id: int | None,
        stayed_from: dt.date | None, stayed_to: dt.date | None, birthday_days: int | None, sort: str,
        direction: Literal["asc", "desc"], offset: int, limit: int) -> dict:
    """Раздел «Гости»: только полный уровень, остальным — 403; затем проверка самого запроса (422)."""
    reader.require_full(principal)
    query = GuestQuery(q, special, vip_code_id, stayed_from, stayed_to, birthday_days, sort,
                                   direction, offset, limit)
    return reader.tab(query)


def get_card(reader: Guests, principal: Principal, gid: int) -> dict:
    g = guest(reader, gid)
    reader.check_guest(principal, gid)
    return g.card()


def stays_of(reader: Guests, principal: Principal, gid: int) -> list[dict]:
    """История проживаний гостя: все брони, где он жил, с объектами по фонду дня и батлерами."""
    reader.require_full(principal)
    guest(reader, gid)
    return reader.history(gid)


def prefs(reader: Guests, principal: Principal, gid: int) -> list[dict]:
    """Пожелания гостя к объекту (часть 2 §5): полный уровень или свой гость батлера."""
    guest(reader, gid)
    if not reader.check_guest(principal, gid):
        reader.require_full(principal)
    return reader.preferences(gid)


def family(reader: Guests, principal: Principal, gid: int, *, focus_id: int | None = None) -> FamilyView:
    """Семейное дерево (§4): уровень «с фамилиями» и выше; телефоны и даты рождения — только
    полный уровень. Граф — до 3 поколений вверх и вниз и через брак."""
    level: Level | None
    if "stays.guests" in principal.gate_permissions:
        level = "full"
    else:
        level = reader.level(principal)
    if not at_least(level, "names") and "stays.mine_guest_edit" in principal.gate_permissions:
        reader.check_guest(principal, gid)
        level = "names"
    if not at_least(level, "names"):
        raise Forbidden("Семейное дерево — с уровня «с фамилиями»")
    guest(reader, gid)
    out = reader.family(gid, at_least(level, "full"), focus_id)
    perms = principal.gate_permissions
    full_card = "stays.guests" in perms
    full_edit = "stays.edit" in perms
    mine_edit = "stays.mine_guest_edit" in perms
    owned = (reader.owned(principal.employee.id, {p["id"] for p in out["people"]})
             if principal.employee is not None and (mine_edit or "stays.mine" in perms) else set())
    for person in out["people"]:
        person["can_open_card"] = full_card or (person["id"] in owned)
        person["editable"] = full_edit or (mine_edit and person["id"] in owned)
    for link in out["links"]:
        shares_owned_guest = link["a"] in owned or link["b"] in owned
        link["editable"] = full_edit or (mine_edit and shares_owned_guest)
        if not (full_card or full_edit or shares_owned_guest):
            link["marriage_start"] = link["marriage_end"] = None
    return out
