"""Операции profiles в транзакции вызывающего сценария."""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterable, Sequence
from typing import Any, cast

from sqlalchemy import delete, or_, select, update
from sqlalchemy.orm import Session, aliased

from app.core.external import ExternalRef
from app.core.external_orm import find_external
from app.modules.fund.models import FundGroup, Unit, UnitFlag

from ..domain.family_tree import FAMILY_KINDS
from ..ports import profiles as records
from ..ports.dictionaries import Field
from ..ports.family_read import FamilyReadPort
from .family_read import SqlFamilyReader, links_touching
from .orm import CustomField, Guest, GuestLink, GuestPref

_PREF_REFS = {"group": FundGroup, "flag": UnitFlag, "unit": Unit}


class SqlProfiles:
    def __init__(self, db: Session) -> None:
        self.db = db

    def family(self) -> FamilyReadPort:
        return SqlFamilyReader(self.db)

    def touching(self, ids: set[int]) -> Sequence[records.GuestLink]:
        return links_touching(self.db, ids)

    def relations(self) -> list[tuple[int, int, str, bool, str, str]]:
        ga, gb = aliased(Guest), aliased(Guest)
        rows = self.db.execute(
            select(GuestLink.guest_a_id, GuestLink.guest_b_id, GuestLink.kind, GuestLink.former, ga.gender, gb.gender)
            .join(ga, ga.id == GuestLink.guest_a_id)
            .join(gb, gb.id == GuestLink.guest_b_id)
            .where(GuestLink.kind.in_(FAMILY_KINDS))
        ).all()
        return [(a,b,k,f,g,h) for a,b,k,f,g,h in rows]

    def fields(self, target: str) -> Iterable[Field]:
        return self.db.scalars(select(CustomField).where(CustomField.target == target))

    def codes(self, target: str) -> set[str]:
        return set(
            self.db.scalars(
                select(CustomField.code).where(CustomField.target == target, CustomField.searchable.is_(True))
            )
        )

    def all_profiles(self) -> Iterable[records.Guest]:
        return self.db.scalars(select(Guest))

    def flush(self) -> None:
        self.db.flush()

    def new(self) -> records.Guest:
        g = Guest()
        self.db.add(g)
        return g

    def get(self, gid: int, *, refresh: bool = False) -> records.Guest | None:
        return self.db.get(Guest, gid, populate_existing=refresh)

    def external(self, ref: ExternalRef) -> records.Guest | None:
        return find_external(self.db, Guest, ref)

    def active_links(self, ids: set[int]) -> Sequence[records.GuestLink]:
        return self.db.scalars(
            select(GuestLink)
            .where(GuestLink.former.is_(False),
                   or_(GuestLink.guest_a_id.in_(ids), GuestLink.guest_b_id.in_(ids)))
            .order_by(GuestLink.id)
        ).all()

    def links(self, guest_id: int) -> Sequence[records.GuestLink]:
        return self.db.scalars(
            select(GuestLink)
            .where(or_(GuestLink.guest_a_id == guest_id, GuestLink.guest_b_id == guest_id))
            .order_by(GuestLink.id)
        ).all()

    def by_ids(self, ids: set[int]) -> Iterable[records.Guest]:
        return self.db.scalars(select(Guest).where(Guest.id.in_(ids)))

    def parents(self, other_id: int) -> list[int]:
        return list(
            self.db.scalars(
                select(GuestLink.guest_a_id).where(GuestLink.kind == "parent", GuestLink.guest_b_id == other_id)
            )
        )

    def link(self, gid: int, *, refresh: bool = False) -> records.GuestLink | None:
        return self.db.get(GuestLink, gid, populate_existing=refresh)

    def linked(self, guest_id: int, other_id: int, kind: str, symmetric: bool) -> bool:
        pair = (GuestLink.guest_a_id == guest_id) & (GuestLink.guest_b_id == other_id)
        if symmetric:  # без направления
            pair = pair | ((GuestLink.guest_a_id == other_id) & (GuestLink.guest_b_id == guest_id))
        return self.db.scalar(select(GuestLink.id).where(pair, GuestLink.kind == kind)) is not None

    def new_link(self, guest_id: int, other_id: int, kind: str, former: bool) -> records.GuestLink:
        row = GuestLink(guest_a_id=guest_id, guest_b_id=other_id, kind=kind, former=former)
        self.db.add(row)
        self.db.flush()
        return row

    def married(self, guest_id: int, except_link: int) -> bool:
        return (
            self.db.scalar(
                select(GuestLink.id).where(
                    GuestLink.kind == "spouse",
                    GuestLink.former.is_(False),
                    GuestLink.id != except_link,
                    or_(GuestLink.guest_a_id == guest_id, GuestLink.guest_b_id == guest_id),
                )
            )
            is not None
        )

    def delete_link(self, row: records.GuestLink) -> None:
        self.db.delete(row)

    def delete_guest(self, row: records.Guest) -> None:
        self.db.delete(row)

    def search(
        self, needle: str, full: bool, birth: dt.date | None, within: object, limit: int
    ) -> list[records.Guest]:
        match = (Guest.search_text if full else Guest.name_text).contains(needle, autoescape=True)
        if birth is not None:
            match = or_(match, Guest.birth_date == birth)
        stmt = select(Guest).where(match)
        if within is not None:
            stmt = stmt.where(Guest.id.in_(cast(Any, within)))
        return list(self.db.scalars(stmt.order_by(Guest.last_name, Guest.first_name, Guest.id).limit(limit)))

    def preferences(self, guest_id: int) -> list[records.GuestPref]:
        return list(
            self.db.scalars(
                select(GuestPref)
                .where(GuestPref.guest_id == guest_id)
                .order_by(GuestPref.priority.desc(), GuestPref.id)
            )
        )

    def flags(self, ids: list[int]) -> dict[int, str]:
        return {f.id: f.title for f in self.db.scalars(select(UnitFlag).where(UnitFlag.id.in_(ids)))}

    def exists(self, kind: str, rid: int) -> bool:
        return self.db.get(_PREF_REFS[kind], rid) is not None

    def replace(self, guest_id: int, prefs: list[dict]) -> None:
        self.db.execute(delete(GuestPref).where(GuestPref.guest_id == guest_id))
        self.db.add_all(
            GuestPref(guest_id=guest_id, kind=p["kind"], ref_id=p["ref_id"], priority=p["priority"]) for p in prefs
        )
        self.db.flush()

    def remove(self, ids: list[int]) -> None:
        self.db.execute(delete(GuestPref).where(GuestPref.id.in_(ids)))

    def transfer(self, keep_id: int, drop_id: int) -> list[int]:
        self.db.execute(update(GuestPref).where(GuestPref.guest_id == drop_id).values(guest_id=keep_id))
        # не больше MAX_PREFS (иначе карточку нельзя сохранить): остаются самые важные
        return list(
            self.db.scalars(
                select(GuestPref.id)
                .where(GuestPref.guest_id == keep_id)
                .order_by(GuestPref.priority.desc(), GuestPref.id)
            )
        )
