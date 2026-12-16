"""Шахматка объектов, карточки брони и гостя, лента изменений (§6, §8).

Уровень видимости персональных данных определяется правами (§8); у батлера (часть 4 §6) своя
бронь открывается целиком. Роутер проверяет право эндпоинта.
"""
from __future__ import annotations

import datetime as dt

from app.core.errors import NotFound
from app.core.principal import Principal

from ..ports.placement import Visibility
from . import guest_screen, views


def units_board(reader: views.Views, principal: Principal, first: dt.date, last: dt.date, f: views.BoardFilters) -> dict:
    """Шахматка объектов: полосы броней, блоки, OOO; поля — по уровню видимости."""
    return views.units_board(reader, first, last, f, reader.required_level(principal), reader.mine(principal))


def _level_for_reservation(reader: views.Views, principal: Principal, rid: int,
                           mine_ids: set[int] | None) -> Visibility:
    """Своя бронь батлера — целиком (часть 4 §6), даже без общего уровня; иначе уровень по правам."""
    if mine_ids is not None and rid in mine_ids:
        return "full"
    return reader.required_level(principal)


def reservation_card(reader: views.Views, principal: Principal, rid: int) -> dict:
    mine_ids = reader.mine(principal)
    level = _level_for_reservation(reader, principal, rid, mine_ids)
    try:
        card = views.reservation_card(reader, rid, level)
    except LookupError as e:
        raise NotFound(str(e)) from e
    # батлеру — «Изменить» и «Карточка» своей брони; остальным признака нет
    card["mine"] = None if mine_ids is None else rid in mine_ids
    for key in ("customer", "note", "fields", "companions", "logistics"):   # только полный уровень
        card.setdefault(key, None)
    return card


def reservation_history(reader: views.Views, principal: Principal, rid: int) -> list[dict]:
    mine_ids = reader.mine(principal)
    return reader.history(rid, _level_for_reservation(reader, principal, rid, mine_ids))


def guest_card(reader: guest_screen.Guests, principal: Principal, gid: int) -> dict:
    """Карточка гостя целиком (с историей проживаний): ``stays.guests`` — любого, ``stays.mine`` — своего."""
    g = guest_screen.guest(reader, gid)
    reader.check_guest(principal, gid)
    editable = "stays.edit" in principal.gate_permissions or (
        "stays.mine_guest_edit" in principal.gate_permissions and principal.employee is not None
        and reader.owns(principal.employee.id, gid))
    return {**g.card(), "stays": reader.history(gid), "editable": editable}
