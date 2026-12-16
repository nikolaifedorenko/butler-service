"""«Мои гости» батлера: «Сегодня», «Мой месяц», все свои гости, карточка своего гостя (часть 4 §5).

Нужно ``stays.mine`` и сотрудник, привязанный к учётной записи; чужой гость — 403.
"""
from __future__ import annotations

import datetime as dt

from app.core.errors import NotFound
from app.core.principal import Principal
from app.modules.stays.application import mine

from ..ports.guests import GuestReader
from .guest_screen import guest


def _me(principal: Principal) -> int:
    if principal.employee is None:
        raise NotFound("К учётной записи не привязан сотрудник")
    return principal.employee.id


def today_reservations(reader: GuestReader, principal: Principal) -> dict:
    """Брони, где батлер ведёт гостей в эту ночь."""
    return reader.today_reservations(_me(principal))


def month(reader: GuestReader, principal: Principal, first: dt.date, last: dt.date) -> dict:
    """Свои брони полосами, нагрузка по дням и отсутствия по Графику (не больше 62 дней)."""
    return reader.month(_me(principal), first, last)


def guests(reader: GuestReader, principal: Principal, q: str, offset: int, limit: int) -> dict:
    """Свои гости за всё время, поиск по ФИО (с полным уровнем — как подбор гостя), по 50."""
    return reader.mine(_me(principal), q, offset, limit, full=reader.level(principal) == "full")


def guest_card(reader: GuestReader, principal: Principal, gid: int) -> dict:
    """Профиль целиком и история проживаний с тем, кто гостя вёл."""
    me = _me(principal)
    g = guest(reader, gid)
    if not reader.owns(me, gid):
        raise mine.MineForbidden("Это не ваш гость: вы не ведёте его брони")
    return g.mine_card(me)
