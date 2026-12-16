"""Правила выдачи, смены держателя, возврата и обслуживания электрокара."""
import datetime as dt
from dataclasses import dataclass

from app.core.errors import Rejected

STATUS_TITLES = {
    "free": "свободен",
    "busy": "занят",
    "charging": "на зарядке",
    "maintenance": "на обслуживании",
    "disabled": "отключён",
}


class CarOpError(Rejected):
    """Операция с каром отклонена правилом."""


def require_available(status: str, holder_name: str, *, take: bool) -> None:
    verb = "взять" if take else "выдать"
    if status == "maintenance":
        raise CarOpError(f"Кар на обслуживании — {verb} нельзя (снять с обслуживания может менеджер)")
    if status == "disabled":
        raise CarOpError(f"Кар отключён — {verb} нельзя")
    if take and status not in ("free", "charging"):
        raise CarOpError(f"Кар {STATUS_TITLES.get(status, status)}"
                         f" ({holder_name or 'держатель не указан'}) — сначала оформите возврат")


def require_no_other(number: str | None, label: str | None = None) -> None:
    if number is None:
        return
    if label is None:
        raise CarOpError(f"У вас уже есть кар №{number} — по правилу «один сотрудник — один кар» сначала верните его")
    raise CarOpError(f"У {label} уже есть кар №{number} (один сотрудник — один кар)")


def needs_ack(assigned: int, employee: int | None, confirmed: bool) -> bool:
    return assigned != employee and not confirmed


def require_transferable(status: str) -> None:
    if status not in ("busy", "charging"):
        raise CarOpError("Передать можно занятый кар (или стоящий на зарядке у держателя)")


def require_holder(holder: int | None, actor: int, *, override: bool, handover: bool) -> None:
    if not override and holder and holder != actor:
        if handover:
            raise CarOpError("Передать кар может сотрудник, у которого он сейчас "
                             "(или супервайзер/менеджер/администратор)")
        raise CarOpError("Возврат отмечает сотрудник, который брал кар (или супервайзер/менеджер/администратор)")


def require_new_holder(holder: int | None, recipient: int | None) -> None:
    if recipient == holder:
        raise CarOpError("Кар уже за этим сотрудником")


@dataclass(frozen=True)
class Possession:
    holder_user_id: int | None
    holder_name: str
    last_taken_at: dt.datetime
    has_key: bool
    on_charge: bool
    status: str = "busy"


def issue(uid: int | None, name: str, now: dt.datetime, *, with_key: bool, on_charge: bool, take: bool) -> Possession:
    return Possession(uid, name, now, with_key, on_charge and not take)


@dataclass(frozen=True)
class Return:
    status: str
    on_charge: bool
    has_key: bool
    action: str
    holder_user_id: int | None = None
    holder_name: str = ""


def park(condition: str, *, trash: bool, clean: bool, on_charge: bool, key_returned: bool | None,
         handover: bool, holder: int | None, actor: int) -> Return:
    bad = condition != "ok" or trash or not clean
    status = "maintenance" if bad else ("charging" if on_charge else "free")
    action = "handover_return" if handover and holder == actor else "return"
    return Return(status, status == "charging", key_returned is False, action)


@dataclass(frozen=True)
class StatusChange:
    on_charge: bool
    charge: str
    action: str


def change_status(old: str, new: str, holder: int | None, name: str, *,
                  maintenance: bool, charge: str, on_charge: bool) -> StatusChange:
    if new not in STATUS_TITLES:
        raise CarOpError(f"Неизвестный статус: {new}")
    if new == "busy" and not holder and not name:
        raise CarOpError("Нельзя сделать кар «занят» без держателя — используйте «выдать»")
    if new in ("free", "disabled", "maintenance") and holder:
        raise CarOpError("Сначала оформите возврат: кар держит сотрудник")
    if new == "maintenance" and not maintenance:
        raise CarOpError("Завести кар на обслуживание может только менеджер или администратор")
    leaving = old == "maintenance" and new != "maintenance"
    if leaving and not maintenance:
        raise CarOpError("Снять кар с обслуживания может только менеджер или администратор")
    if new == "charging":
        on_charge = True
        charge = charge or "half"
    elif new != "busy":
        on_charge = False
    return StatusChange(on_charge, charge, "maintenance_off" if leaving else "status")


def after_check(status: str, condition: str) -> str:
    return "maintenance" if condition == "bad" and status in ("free", "charging") else status
