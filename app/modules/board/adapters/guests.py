"""Пакетные запросы к публичным операциям гостей и размещения в сессии запроса."""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.core.auth import Principal
from app.modules.guests.application import family, guests
from app.modules.guests.application.family_view import FamilyView, related_guests
from app.modules.guests.application.profiles_access import profiles
from app.modules.guests.models import Guest
from app.modules.stays.application import guest_access, guests_list, history, mine
from app.modules.stays.application.guest_card import card, mine_guest_card
from app.modules.stays.application.visibility import Level, level_for
from app.modules.stays.ports.duty import DutyPort
from app.modules.stays.ports.guest_reads import GuestReaders

from ..ports.guests import GuestHit, GuestProfile


@dataclass
class _Profile:
    _reader: GuestReaders[Guest]
    _guest: Guest

    def card(self) -> dict:
        return card(self._reader.profile(self._guest))

    def mine_card(self, employee_id: int) -> dict:
        return mine_guest_card(self._reader.profile(self._guest), self._reader.history, employee_id)


class SqlGuestReader:
    def __init__(self, db: Session, duty: DutyPort, reader: GuestReaders[Guest]) -> None:
        self._reader = reader
        self._db = db
        self._duty = duty

    def profile(self, gid: int) -> GuestProfile | None:
        g = self._db.get(Guest, gid)
        return _Profile(self._reader, g) if g is not None else None

    def level(self, principal: Principal) -> Level | None:
        return level_for(self._db, principal)

    def check_guest(self, principal: Principal, gid: int) -> bool:
        return guest_access.own_guest(self._reader.access, principal, gid, "stays.guests")

    def require_full(self, principal: Principal) -> None:
        guest_access.require_full(principal)

    def search(self, q: str, full: bool, employee_id: int | None = None) -> list[GuestHit]:
        found = (guests.search_guests(self._db, q, full=full) if employee_id is None
                 else mine.search_my_guests(self._db, employee_id, q, full))
        return [GuestHit(g.id, g.last_name, g.first_name, g.middle_name, bool(g.special), g.vip_code_id,
                         guests.short_name(g), g.phone, g.birth_date) for g in found]

    def codes(self) -> dict[int, tuple[str, bool]]:
        return guests.guest_dictionaries(self._db).code_texts()

    def tab(self, query: guests_list.GuestQuery) -> dict:
        return guests_list.list_guests(self._reader.directory, query)

    def history(self, gid: int) -> list[dict]:
        return history.guest_stays(self._reader.history, gid)

    def preferences(self, gid: int) -> list[dict]:
        return guests.prefs_of(self._db, gid)

    def family(self, gid: int, full: bool, focus_id: int | None) -> FamilyView:
        return family.family(self._db, gid, full=full, focus_id=focus_id)

    def direct_guests(self, sources: list[int]) -> list[tuple[int, str, str]]:
        return guests.direct_guests(self._db, sources)

    def related_guests(self, sources: list[int], *, full: bool) -> list[tuple[int, str, str]]:
        return related_guests(profiles(self._db).family(), sources, full=full)

    def owned(self, employee_id: int, ids: set[int]) -> set[int]:
        return mine.owned_among(self._db, employee_id, ids)

    def owns(self, employee_id: int, gid: int) -> bool:
        return mine.owns_guest(self._db, employee_id, gid)

    def today_reservations(self, employee_id: int) -> dict:
        return mine.mine_today(self._db, employee_id)

    def month(self, employee_id: int, first: dt.date, last: dt.date) -> dict:
        return mine.mine_month(self._db, employee_id, first, last, self._duty)

    def mine(self, employee_id: int, q: str, offset: int, limit: int, *, full: bool) -> dict:
        return mine.mine_guests(self._db, employee_id, q, offset, limit, full=full)
