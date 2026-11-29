"""Чтение профилей и первичных семейных связей из PostgreSQL."""

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ..domain.family_tree import FAMILY_KINDS
from ..ports.family_read import FamilyEdge, FamilyPerson
from .orm import Guest, GuestLink, VipCode


def links_touching(db: Session, ids: set[int]) -> list[GuestLink]:
    return list(db.scalars(select(GuestLink).where(
        GuestLink.kind.in_(FAMILY_KINDS),
        or_(GuestLink.guest_a_id.in_(ids), GuestLink.guest_b_id.in_(ids)),
    ).order_by(GuestLink.id)))


def _edge(link: GuestLink) -> FamilyEdge:
    return FamilyEdge(link.id, link.kind, link.guest_a_id, link.guest_b_id, bool(link.former),
                      link.marriage_start, link.marriage_end)


class SqlFamilyReader:
    def __init__(self, db: Session):
        self.db = db

    def touching(self, ids: set[int]) -> list[FamilyEdge]:
        return [_edge(link) for link in links_touching(self.db, ids)]

    def within(self, ids: set[int]) -> list[FamilyEdge]:
        links = self.db.scalars(select(GuestLink).where(
            GuestLink.kind.in_(FAMILY_KINDS), GuestLink.guest_a_id.in_(ids), GuestLink.guest_b_id.in_(ids),
        ).order_by(GuestLink.id))
        return [_edge(link) for link in links]

    def profiles(self, ids: set[int]) -> list[FamilyPerson]:
        rows = self.db.execute(select(Guest.id, Guest.last_name, Guest.first_name, Guest.middle_name, Guest.phone,
                                      Guest.birth_date, Guest.gender, Guest.special, VipCode.code)
                               .outerjoin(VipCode, VipCode.id == Guest.vip_code_id).where(Guest.id.in_(ids)))
        return [FamilyPerson(gid, last, first, middle, phone, birth_date, gender, bool(special), code or "")
                for gid, last, first, middle, phone, birth_date, gender, special, code in rows]
