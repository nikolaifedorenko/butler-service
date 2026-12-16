"""Переходы карточки кара без хранилища."""
import datetime as dt

import pytest

from app.modules.cars.domain import custody as cars

NOW = dt.datetime(2026, 1, 1, tzinfo=dt.UTC)


@pytest.mark.parametrize("status", ["maintenance", "disabled"])
@pytest.mark.parametrize("take", [True, False])
def test_unavailable_for_every_issue(status: str, take: bool) -> None:
    with pytest.raises(cars.CarOpError, match="взять" if take else "выдать"):
        cars.require_available(status, "А", take=take)


def test_only_direct_issue_can_replace_busy_holder() -> None:
    cars.require_available("busy", "А", take=False)
    with pytest.raises(cars.CarOpError, match="А"):
        cars.require_available("busy", "А", take=True)
    with pytest.raises(cars.CarOpError, match="держатель не указан"):
        cars.require_available("busy", "", take=True)
    for status in ("free", "charging"):
        cars.require_available(status, "", take=True)


def test_one_car_per_user() -> None:
    cars.require_no_other(None)
    with pytest.raises(cars.CarOpError, match="вас уже есть кар №7"):
        cars.require_no_other("7")
    with pytest.raises(cars.CarOpError, match="Анны уже есть кар №8"):
        cars.require_no_other("8", "Анны")


def test_assignment_warning_can_be_confirmed() -> None:
    assert cars.needs_ack(1, None, False)
    assert cars.needs_ack(1, 2, False)
    assert not cars.needs_ack(1, 2, True)
    assert not cars.needs_ack(1, 1, False)


def test_only_holder_or_override_unless_external() -> None:
    for holder, override in [(1, False), (2, True), (None, False)]:
        cars.require_holder(holder, 1, override=override, handover=True)
        cars.require_holder(holder, 1, override=override, handover=False)
    with pytest.raises(cars.CarOpError, match="Передать"):
        cars.require_holder(2, 1, override=False, handover=True)
    with pytest.raises(cars.CarOpError, match="Возврат"):
        cars.require_holder(2, 1, override=False, handover=False)


def test_handover_requires_taken_car_and_different_user() -> None:
    for status in ("busy", "charging"):
        cars.require_transferable(status)
    with pytest.raises(cars.CarOpError):
        cars.require_transferable("free")
    cars.require_new_holder(1, None)
    cars.require_new_holder(None, 1)
    for user in (1, None):
        with pytest.raises(cars.CarOpError):
            cars.require_new_holder(user, user)


def test_take_stops_charging_but_issue_and_handover_preserve_it() -> None:
    assert cars.issue(1, "А", NOW, with_key=True, on_charge=True, take=True) == cars.Possession(1, "А", NOW, True, False, "busy")
    assert cars.issue(None, "Б", NOW, with_key=False, on_charge=True, take=False) == cars.Possession(None, "Б", NOW, False, True, "busy")


@pytest.mark.parametrize(("condition", "trash", "clean", "charging", "status"), [
    ("bad", False, True, True, "maintenance"), ("ok", True, True, True, "maintenance"),
    ("ok", False, False, True, "maintenance"), ("ok", False, True, True, "charging"),
    ("ok", False, True, False, "free"),
])
def test_return_priority(condition: str, trash: bool, clean: bool, charging: bool, status: str) -> None:
    result = cars.park(condition, trash=trash, clean=clean, on_charge=charging, key_returned=None,
                       handover=True, holder=1, actor=1)
    assert result.status == status
    assert result.on_charge == (status == "charging")
    assert result.action == "handover_return"
    assert not result.has_key
    assert (result.holder_user_id, result.holder_name) == (None, "")


@pytest.mark.parametrize(("handover", "holder", "returned"), [(False, 1, True), (True, 2, False)])
def test_return_action_and_key(handover: bool, holder: int, returned: bool) -> None:
    result = cars.park("ok", trash=False, clean=True, on_charge=False, key_returned=returned,
                       handover=handover, holder=holder, actor=1)
    assert result.action == "return"
    assert result.has_key is not returned


@pytest.mark.parametrize(("old", "new", "holder", "error"), [
    ("free", "?", None, "Неизвестный"), ("free", "busy", None, "без держателя"),
    ("busy", "free", 1, "возврат"), ("busy", "disabled", 1, "возврат"), ("busy", "maintenance", 1, "возврат"),
    ("free", "maintenance", None, "Завести"), ("maintenance", "free", None, "Снять"),
])
def test_invalid_manual_transitions(old: str, new: str, holder: int | None, error: str) -> None:
    with pytest.raises(cars.CarOpError, match=error):
        cars.change_status(old, new, holder, "", maintenance=False, charge="", on_charge=False)


@pytest.mark.parametrize(("old", "new", "charge", "active", "action", "level"), [
    ("free", "charging", "", True, "status", "half"), ("busy", "charging", "full", True, "status", "full"),
    ("charging", "busy", "", True, "status", ""), ("charging", "maintenance", "half", False, "status", "half"),
    ("maintenance", "free", "", False, "maintenance_off", ""), ("maintenance", "maintenance", "", False, "status", ""),
])
def test_manual_status_effect(old: str, new: str, charge: str, active: bool, action: str, level: str) -> None:
    result = cars.change_status(old, new, None, "А", maintenance=True, charge=charge, on_charge=True)
    assert (result.on_charge, result.action, result.charge) == (active, action, level)


def test_night_check_only_sends_available_damaged_cars_to_maintenance() -> None:
    assert cars.after_check("free", "bad") == "maintenance"
    assert cars.after_check("charging", "bad") == "maintenance"
    assert cars.after_check("busy", "bad") == "busy"
    assert cars.after_check("free", "ok") == "free"
