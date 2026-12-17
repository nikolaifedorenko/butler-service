from sqlalchemy import select
from sqlalchemy.orm import Session

from .identity import Role
from .roles import ROLE_ADMIN


def lock_access(db: Session) -> None:
    db.scalars(select(Role.code).where(Role.code == ROLE_ADMIN).with_for_update()).one()
    db.expire_all()
