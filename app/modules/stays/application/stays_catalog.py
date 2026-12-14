"""Справочники брони: метки, список «Сопровождают гостей», настройки нагрузки (§3.1, §3.5).

Категории и объекты — версиями фонда (``fund_versions``/``fund_drafts``), настраиваемые поля и
VIP-коды — у гостей. Здесь то, что принадлежит броням. Ничего не коммитит.
"""
from __future__ import annotations

from decimal import Decimal

from app.modules.fund.application.fund import FundConflict, FundError, as_dict
from app.modules.guests.application.guest_fields import field_dict
from app.modules.guests.ports.dictionaries import GuestDictionaries

from ..ports.dictionaries import EscortRecord, LabelRecord, Settings, StayCatalog

LABEL_FIELDS = ("id", "title", "color")
SETTINGS_FIELDS = ("special_factor", "daily_limit", "replacement_codes")


def save_label(store: StayCatalog[Decimal], data: dict, lid: int | None) -> tuple[LabelRecord, dict]:
    title = data["title"].strip()
    taken = store.label_id(title)
    if taken is not None and taken != lid:
        raise FundConflict("Метка с таким названием уже есть")
    return store.save_label(lid, {**data, "title": title}, LABEL_FIELDS)


def delete_label(store: StayCatalog[Decimal], lid: int) -> dict:
    row = store.label(lid)
    if row is None:
        raise FundError("Метка не найдена")
    if store.label_used(lid):
        raise FundConflict("Метка используется в бронях")
    before = as_dict(row, LABEL_FIELDS)
    store.delete_label(row)
    return before


def set_escort(store: StayCatalog[Decimal], employee_id: int, active: bool) -> EscortRecord:
    if not store.employee_exists(employee_id):
        raise FundError("Сотрудник не найден")
    row = store.escort(employee_id)
    if row is None:
        row = store.add_escort(employee_id, active)
    else:
        row.active = active
    store.flush()
    return row


def seed_escorts_from_positions(store: StayCatalog[Decimal], position: str = "батлер") -> int:
    """Первичное заполнение: активные сотрудники, в должности которых есть position (§3.4)."""
    have = {e.employee_id for e in store.escorts()}
    added = [eid for eid, title in store.active_positions() if position.lower() in title.lower() and eid not in have]
    for eid in added:
        store.add_escort(eid, True)
    store.flush()
    return len(added)


def get_settings(store: StayCatalog[Decimal]) -> Settings[Decimal]:
    row = store.settings()
    if row is None:                 # строку заводит ревизия 0008; страховка для пустых тестовых схем
        row = store.new_settings()
        store.flush()
    return row


def save_settings(store: StayCatalog[Decimal], special_factor: float | None, daily_limit: float,
                  replacement_codes: str) -> tuple[Settings[Decimal], dict]:
    """special_factor не задан (None) — остаётся прежним."""
    if daily_limit <= 0:
        raise FundError("Лимит нагрузки должен быть больше нуля")
    if special_factor is not None and not 0.1 <= special_factor <= 99:
        raise FundError("Коэффициент особого гостя — число от 0,1 до 99")
    row = get_settings(store)
    before = as_dict(row, SETTINGS_FIELDS)
    row.daily_limit = Decimal(str(daily_limit))
    if special_factor is not None:
        row.special_factor = Decimal(str(special_factor)).quantize(Decimal('0.01'))
    row.replacement_codes = ",".join(c.strip() for c in replacement_codes.split(",") if c.strip())
    store.flush()
    return row, before


def list_fund(store: StayCatalog[Decimal], guest_store: GuestDictionaries[Decimal], with_staff: bool = False) -> dict:
    """with_staff — список активных сотрудников для экрана «Сопровождение» (только stays.setup).
    Категории, объекты, флаги и виды — в GET /fund/snapshot (фонд на дату)."""
    names = store.names()
    out = {
        "labels": [as_dict(lb, LABEL_FIELDS) for lb in store.labels()],
        "fields": [field_dict(f) for f in guest_store.fields()],
        "escorts": [{"employee_id": e.employee_id, "name": names.get(e.employee_id, ""),
                     "active": e.active} for e in store.escorts()],
        "settings": as_dict(get_settings(store), SETTINGS_FIELDS),
        # «Шахматка в эксплуатации» (§9.3): включён — начальной загрузки нет
        "in_production": bool(get_settings(store).in_production),
    }
    if with_staff:
        out["staff"] = [{"id": e.id, "name": e.full_name, "position": e.position} for e in store.active_staff()]
    return out
