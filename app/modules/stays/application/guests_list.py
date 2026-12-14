"""Поиск и постраничная выборка справочника гостей (addendum §3)."""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

from app.core.time import local_date
from app.modules.guests.application.guests import GuestError, format_phone

from ..ports.guest_reads import MAX_LIMIT, GuestDirectory, PageParams

SORTS = ("name", "special", "last_stay", "stays")
MAX_BIRTHDAY_DAYS = 366
NOT_STAYED = ("cancelled", "no_show")      # такие брони — не проживание: ни в счётчике, ни в периоде


@dataclass(frozen=True)
class GuestQuery(PageParams):
    def __post_init__(self) -> None:
        if self.stayed_from and self.stayed_to and self.stayed_to < self.stayed_from:
            raise GuestError("Конец периода раньше начала")
        if self.birthday_days is not None and not 0 <= self.birthday_days <= MAX_BIRTHDAY_DAYS:
            raise GuestError(f"День рождения — в ближайшие 0…{MAX_BIRTHDAY_DAYS} дней")
        if self.sort not in SORTS:
            raise GuestError("Неизвестная колонка сортировки")
        if self.dir not in ("asc", "desc"):
            raise GuestError("Направление сортировки — asc или desc")
        if self.offset < 0 or not 1 <= self.limit <= MAX_LIMIT:
            raise GuestError(f"limit — от 1 до {MAX_LIMIT}, offset — не меньше 0")


def days_to_birthday(birth: dt.date, today: dt.date) -> int:
    """Через сколько дней ближайший день рождения (сегодня — 0); 29 февраля в невисокосный
    год — 28 февраля."""
    for year in (today.year, today.year + 1):
        try:
            d = birth.replace(year=year)
        except ValueError:
            d = dt.date(year, 2, 28)
        if d >= today:
            return (d - today).days
    raise AssertionError("недостижимо")          # pragma: no cover


def list_guests(reader: GuestDirectory, q: GuestQuery) -> dict:
    total, rows = reader.page(q, local_date(), NOT_STAYED)
    return {"total": total, "rows": [
        {"id": g.id, "name": g.name, "special": bool(g.special),
         "vip_code": g.code or "", "vip_code_archived": bool(g.archived), "gender": g.gender,
         "phone": format_phone(g.phone), "last_stay": g.last.isoformat() if g.last else None, "stays": g.stays or 0}
        for g in rows
    ]}
