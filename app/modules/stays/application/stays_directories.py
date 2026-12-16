"""Справочники шахматки: метки, настраиваемые поля, сопровождающие, настройки, VIP-коды.

Справочники не версионируются — правка действует сразу. Каждая операция — одна транзакция
вместе с записью журнала аудита. Роутер проверяет право ``stays.setup``.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal

from app.core.principal import Principal
from app.modules.fund.application import fund
from app.modules.fund.application.fund_forms import EscortIn, FieldIn, LabelIn, SeedIn, SettingsIn
from app.modules.guests.application import guest_fields, vip_codes
from app.modules.guests.ports.dictionaries import GuestDictionaries

from ..ports.dictionaries import StayCatalog
from . import stays_catalog


@dataclass(frozen=True)
class Directories:
    catalog: StayCatalog[Decimal]
    guests: GuestDictionaries[Decimal]
    reindex_guests: Callable[[], int]
    reindex_reservations: Callable[[], int]
    vip_code_in_use: Callable[[int], bool]


def overview(resources: Directories, *, with_staff: bool) -> dict:
    """Справочники одним ответом; ``with_staff`` — список сотрудников для экрана «Сопровождение»."""
    out = {"staff": None, **stays_catalog.list_fund(resources.catalog, resources.guests, with_staff=with_staff)}
    out["vip_codes"] = [vip_codes.code_dict(c) for c in resources.guests.codes()]     # и архивные
    return out


def _write(resources: Directories, principal: Principal, target: str, before: dict, after: dict) -> None:
    resources.catalog.audit(principal, "stays_fund", target, {"diff": fund.changes(before, after)})


def save_label(resources: Directories, principal: Principal, payload: LabelIn, label_id: int | None) -> dict:
    with resources.catalog.transaction():
        row, before = stays_catalog.save_label(resources.catalog, payload.model_dump(), label_id)
        after = fund.as_dict(row, stays_catalog.LABEL_FIELDS)
        _write(resources, principal, f"label:{row.id}", before, after)
        return after


def delete_label(resources: Directories, principal: Principal, label_id: int) -> dict:
    with resources.catalog.transaction():
        before = stays_catalog.delete_label(resources.catalog, label_id)
        _write(resources, principal, f"label:{label_id}", before, {k: None for k in before})
        return {"ok": True}


def save_field(resources: Directories, principal: Principal, payload: FieldIn, field_id: int | None) -> dict:
    with resources.catalog.transaction():
        row, before = guest_fields.save_field(resources.guests, payload.model_dump(), field_id)
        after = guest_fields.field_dict(row)
        if bool(before.get("searchable")) != after["searchable"]:
            resources.reindex_guests()          # флаг «искать по полю» меняет состав search_text
            resources.reindex_reservations()
        _write(resources, principal, f"field:{row.id}", before, after)
        return after


def delete_field(resources: Directories, principal: Principal, field_id: int) -> dict:
    with resources.catalog.transaction():
        before = guest_fields.delete_field(resources.guests, field_id)
        # значения удалённого поля остаются в JSON, но состав search_text меняется:
        # иначе поиск находил гостей и брони по уже удалённому полю (L4, аудит 25.10.2026).
        # Сессия без autoflush: без промежуточного flush reindex увидит ещё не удалённое поле
        # и пересоберёт индекс с его кодом.
        resources.guests.flush()
        if before["target"] == "guest":
            resources.reindex_guests()
        else:
            resources.reindex_reservations()
        _write(resources, principal, f"field:{field_id}", before, {k: None for k in before})
        return {"ok": True}


def set_escort(resources: Directories, principal: Principal, employee_id: int, payload: EscortIn) -> dict:
    with resources.catalog.transaction():
        row = stays_catalog.set_escort(resources.catalog, employee_id, payload.active)
        after = {"employee_id": employee_id, "active": row.active}
        _write(resources, principal, f"escort:{employee_id}", {}, after)
        return after


def seed_escorts(resources: Directories, principal: Principal, payload: SeedIn) -> dict:
    with resources.catalog.transaction():
        added = stays_catalog.seed_escorts_from_positions(resources.catalog, payload.position)
        _write(resources, principal, "escorts:seed", {}, {"added": added})
        return {"added": added}


def save_settings(resources: Directories, principal: Principal, payload: SettingsIn) -> dict:
    with resources.catalog.transaction():
        row, before = stays_catalog.save_settings(
            resources.catalog, payload.special_factor, payload.daily_limit, payload.replacement_codes,
        )
        after = fund.as_dict(row, stays_catalog.SETTINGS_FIELDS)
        _write(resources, principal, "settings", before, after)
        return after


# ── справочник VIP-кодов ─────────────────────────────────────────────────────


def _code_audit(resources: Directories, principal: Principal, code_id: int, before: dict, after: dict) -> None:
    resources.catalog.audit(principal, "stays_vip_code", f"vip_code:{code_id}", {"diff": fund.changes(before, after)})


def _code_state(resources: Directories, code_id: int | None) -> dict:
    row = resources.guests.code(code_id) if code_id is not None else None
    return vip_codes.code_dict(row) if row else {}


def save_vip_code(resources: Directories, principal: Principal, data: dict, code_id: int | None) -> dict:
    """``data`` — тело запроса; при правке только заданные поля (остальные остаются прежними)."""
    with resources.catalog.transaction():
        before = _code_state(resources, code_id)
        rid = vip_codes.save_code(resources.guests, data, code_id)
        after = _code_state(resources, rid)
        _code_audit(resources, principal, rid, before, after)
        return after


def archive_vip_code(resources: Directories, principal: Principal, code_id: int, archived: bool) -> dict:
    with resources.catalog.transaction():
        before = _code_state(resources, code_id)
        vip_codes.archive_code(resources.guests, code_id, archived)
        after = _code_state(resources, code_id)
        _code_audit(resources, principal, code_id, before, after)
        return after


def delete_vip_code(resources: Directories, principal: Principal, code_id: int) -> dict:
    with resources.catalog.transaction():
        before = _code_state(resources, code_id)
        vip_codes.delete_code(resources.guests, code_id, used_elsewhere=resources.vip_code_in_use(code_id))
        _code_audit(resources, principal, code_id, before, {k: None for k in before})
        return {"id": code_id}
