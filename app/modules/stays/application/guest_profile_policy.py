"""Правила сохранения профиля, которым достаточно входных данных."""

from app.core.errors import Conflict
from app.modules.guests.application.guest_forms import GuestProfilePatch


class GuestRevisionConflict(Conflict):
    def __init__(self) -> None:
        super().__init__("Профиль гостя уже изменился. Ваши правки остались в форме. "
                         "Скопируйте их и откройте профиль заново.")

    @property
    def detail(self) -> dict[str, str | bool]:
        return {"message": self.message, "guest_revision": True}


def require_current_revision(expected: str | None, current: str) -> None:
    if expected is not None and expected != current:
        raise GuestRevisionConflict()


def should_update_reservations(
    change: GuestProfilePatch, current_vip: int | None, *, requested: bool,
) -> bool:
    return requested and "vip_code_id" in change and change["vip_code_id"] != current_vip
