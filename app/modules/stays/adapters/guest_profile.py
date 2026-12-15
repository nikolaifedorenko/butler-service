"""Профиль уже прочитанного гостя, включая несохранённые правки предпросмотра."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.modules.guests.application.guests import guest_dict, links_of
from app.modules.guests.models import GuestLink
from app.modules.guests.ports.profiles import Guest


def link_guests(db: Session, link_id: int) -> tuple[int, int] | None:
    row = db.get(GuestLink, link_id)
    return (row.guest_a_id, row.guest_b_id) if row is not None else None


@dataclass
class SqlGuestProfile:
    db: Session
    guest: Guest
    profile_extra: Callable[[Session, Guest], dict]

    @property
    def id(self) -> int:
        return self.guest.id

    def profile(self) -> dict:
        return guest_dict(self.guest, with_revision=True)

    def extra(self) -> dict:
        return self.profile_extra(self.db, self.guest)

    def links(self) -> list[dict]:
        return links_of(self.db, self.id)
