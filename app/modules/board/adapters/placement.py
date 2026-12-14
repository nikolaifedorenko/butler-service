"""Проекции размещения. Для поиска наружу передаётся только результат совпадения."""
from __future__ import annotations

import datetime as dt

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.auth import Principal
from app.modules.fund.application.fund_versions import FundTimeline, fund_for_stays
from app.modules.guests.application.catalog import Guest, VipCode
from app.modules.guests.application.guests import TextSearch, short_name
from app.modules.stays.application import allocation
from app.modules.stays.application.catalog import Occupant, Reservation
from app.modules.stays.application.context import allocation_store
from app.modules.stays.application.visibility import Level, level_for

from ..ports import placement as port


def reservation(r: Reservation, search: TextSearch | None) -> port.Reservation:
    return port.Reservation(r.id, r.number, r.status, r.check_in, r.check_out, r.early, r.late,
                            r.category_id, r.paid_category_id, r.label_id, r.group_id, r.vip_code_id,
                            r.escort_mode, r.created_at, r.version, r.customer, r.note, r.fields,
                            search is not None and search.reservation(r))


def guest(g: Guest, search: TextSearch | None) -> port.Guest:
    return port.Guest(g.last_name, short_name(g), bool(g.special), search is not None and search.guest(g))


def occupant(o: Occupant) -> port.Occupant:
    return port.Occupant(o.guest_id, o.role, o.date_from, o.date_to)


class SqlPlacement:
    def __init__(self, db: Session) -> None:
        self._db = db

    def level(self, principal: Principal) -> Level | None:
        return level_for(self._db, principal)

    def fund_for_stays(self, first: dt.date, last: dt.date) -> FundTimeline:
        return fund_for_stays(self._db, first, last)

    def state(self) -> allocation.AllocationState:
        return allocation.current_state(allocation_store(self._db))

    def codes(self, ids: set[int]) -> dict[int, str]:
        return dict(self._db.execute(select(VipCode.id, VipCode.code).where(VipCode.id.in_(ids))).all())
