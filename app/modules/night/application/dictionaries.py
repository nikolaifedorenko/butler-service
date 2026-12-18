"""Справочники ночного обхода: зоны, объекты, пункты чек-листа, особенности объектов, службы.

Навигация обхода: зона → объекты → чек-лист. Чек-лист задаётся на зону
(``ZoneChecklistItem``), поэтому у однотипных объектов он общий. Особенность объекта —
``ChecklistOverride`` (своя формулировка, своя служба, отключённый пункт), свой пункт одного
объекта — ``ChecklistItem``. Служба — получатель недостатков по пункту.

Отчёт смены хранит справочник снимком. Правка справочника меняет снимок только в открытых
сменах: объект, который ещё не взят в работу, пересобирается целиком; у начатого меняются
текст и служба пунктов, а пункты с отметками не удаляются. Закрытые смены не меняются.
Каждая операция — одна транзакция вместе с записью аудита.
"""
from __future__ import annotations

import copy
from collections.abc import Callable
from functools import wraps
from typing import Concatenate

from pydantic import BaseModel

from app.core.errors import Conflict, NotFound, Rejected
from app.core.principal import Principal
from app.core.time import local_iso
from app.modules.notify.application import service_chat_ids

from ..ports.dictionaries import Area, DictionaryStore, NamedRecord, Override, Service, ServiceFields, Source


def _operation[**P, R](fn: Callable[Concatenate[DictionaryStore, P], R]) -> Callable[Concatenate[DictionaryStore, P], R]:
    """Все изменения справочника, снимков и аудита входят в одну операцию."""
    @wraps(fn)
    def run(db: DictionaryStore, *args: P.args, **kwargs: P.kwargs) -> R:
        with db.transaction():
            return fn(db, *args, **kwargs)
    return run


# ─────────────────────────── данные операций ───────────────────────────


class AreaIn(BaseModel):
    name: str
    category: str = ""
    zone_id: int | None = None     # зона обхода: её чек-лист действует для объекта
    sort_order: int = 100
    active: bool = True


class AreaBulkIn(BaseModel):
    """Однотипные объекты подряд: «Вилла », 4001, 12 штук → «Вилла 4001» … «Вилла 4012»."""

    prefix: str
    start: int
    count: int
    category: str = ""
    zone_id: int | None = None


class ZoneIn(BaseModel):
    name: str
    sort_order: int = 100
    active: bool = True


class ItemIn(BaseModel):
    """Пункт чек-листа — шаблона зоны или свой пункт объекта."""

    text: str
    sort_order: int = 100
    active: bool = True
    service_id: int | None = None   # ответственная служба: кто получает недостаток


class OverrideIn(BaseModel):
    """Особенность объекта для пункта шаблона зоны."""

    text: str = ""                       # своя формулировка ('' — как в шаблоне зоны)
    disabled: bool = False               # пункт у этого объекта не проверяется
    service_id: int | None = None     # своя служба (None — как в шаблоне зоны)


class ServiceIn(BaseModel):
    """Ответственная служба: каналы доставки и получатели.

    chat_ids — чаты из общего каталога Telegram («Настройки → Чаты и Почта»), здесь только id.
    """

    name: str
    sort_order: int = 100
    active: bool = True
    use_telegram: bool = False
    use_email: bool = False
    email_to: str = ""
    email_copy: str = ""
    chat_ids: list[int] = []
    note: str = ""


# ─────────────────────────── общие проверки ───────────────────────────

def service_dict(svc: Service, unavailable: set[int], *, items_total: int = 0) -> dict:
    """Служба справочника: каналы доставки, ящик, закреплённые чаты, число пунктов.

    ready_* — можно ли отправлять этим каналом (канал включён и заполнен получатель):
    интерфейс показывает предупреждение, пока служба не готова, а этап 5 не шлёт
    в пустоту. Чаты закрепляются из общего каталога Telegram («Настройки → Чаты и
    Почта»), поэтому здесь только их id.
    """
    chats = service_chat_ids(svc)
    missing = [cid for cid in chats if cid in unavailable]
    ready_telegram = svc.use_telegram and len(chats) > len(missing)
    ready_email = bool(svc.use_email and (svc.email_to or "").strip())
    return {
        "id": svc.id, "name": svc.name, "sort_order": svc.sort_order,
        "active": bool(svc.active),
        "use_telegram": bool(svc.use_telegram), "use_email": bool(svc.use_email),
        "email_to": svc.email_to or "", "email_copy": svc.email_copy or "",
        "chat_ids": chats, "note": svc.note or "", "items_total": items_total,
        "unavailable_chat_ids": missing,
        "ready_telegram": ready_telegram,
        "ready_email": ready_email,
        "ready": ready_telegram or ready_email,
        "created_at": local_iso(svc.created_at, "seconds"),
    }


def effective_items(db: DictionaryStore, area: Area) -> list[dict]:
    """Эффективный чек-лист объекта (v2): шаблон зоны + свои пункты − отключённые.

    Порядок: сначала пункты шаблона зоны (ZoneChecklistItem), затем свои пункты
    объекта (ChecklistItem.area_id) — внутри групп по sort_order. Для пункта шаблона
    учитываются индивидуальные правки объекта (ChecklistOverride): disabled — пункт
    не проверяется у этого объекта, text — своя формулировка.

    Возвращает снимок для отчёта: [{"id", "src": "zone"|"area", "text", "overridden",
    "service_id", "service_name", "service_own"}], где id — id пункта шаблона зоны
    или своего пункта (различаются по src), а служба — ответственный получатель
    недостатка по этому пункту (service_own=True — у объекта своя служба, а не
    как в шаблоне зоны).
    """
    out: list[dict] = []
    svc_names = db.service_names()
    if area.zone_id:
        zone_items = list(db.zone_items(area.zone_id, active_only=True))
        ovs = {o.zone_item_id: o for o in db.overrides_for_area(area.id)} if zone_items else {}
        for it in zone_items:
            ov = ovs.get(it.id)
            if ov is not None and ov.disabled:
                continue                       # у этого объекта пункт не проверяется
            sid = ov.service_id if (ov is not None and ov.service_id) else it.service_id
            out.append({"id": it.id, "src": "zone", "text": (ov.text if ov is not None and ov.text
                                                             else it.text),
                        "overridden": bool(ov is not None and ov.text),
                        "service_id": sid, "service_name": svc_names.get(sid or 0, ""),
                        "service_own": bool(ov is not None and ov.service_id)})
    for own in db.own_items(area.id, active_only=True):
        out.append({"id": own.id, "src": "area", "text": own.text, "overridden": False,
                    "service_id": own.service_id, "service_name": svc_names.get(own.service_id or 0, ""),
                    "service_own": False})
    return out


def zone_dict(zone: NamedRecord, *, areas_total: int = 0, items_total: int = 0) -> dict:
    """Зона справочника (для экрана настроек и списка зон)."""
    return {"id": zone.id, "name": zone.name, "sort_order": zone.sort_order,
            "active": bool(zone.active), "areas_total": areas_total,
            "items_total": items_total,
            "created_at": local_iso(zone.created_at, "seconds")}


def refresh_free_section(db: DictionaryStore, area: Area) -> int:
    """Пересобрать чек-лист объекта в ОТКРЫТЫХ сменах, где объект ещё не взят в работу.

    Применяется после правок шаблона зоны и индивидуальных правок объекта: там, где
    батлер ещё не начал проверку (status="free"), снимок безопасно пересобрать целиком;
    вложение тоже означает, что работа началась. Начатые и закрытые области
    сохраняют прежние пункты. Возвращает число пересобранных областей.
    """
    reports = db.lock_open_reports()
    snap = effective_items(db, area)
    touched = 0
    for sec in db.untouched_sections(reports, area.id):
        sec.snapshot = copy.deepcopy(snap)
        db.clear_section_items(sec)
        for i, item in enumerate(snap):
            db.add_check(sec.id, item["id"] if item["src"] == "area" else None,
                         item["id"] if item["src"] == "zone" else None, item["text"], (i + 1) * 10,
                         item.get("service_id"), item.get("service_name") or "")
        touched += 1
    return touched


def _area(db: DictionaryStore, area_id: int) -> Area:
    area = db.area(area_id)
    if area is None:
        raise NotFound("Область не найдена")
    return area


def _zone(db: DictionaryStore, zone_id: int) -> NamedRecord:
    zone = db.zone(zone_id)
    if zone is None:
        raise NotFound("Зона не найдена")
    return zone


def _check_service(db: DictionaryStore, service_id: int | None) -> None:
    """Служба пункта обязана существовать, иначе недостаток останется без получателя."""
    if service_id and db.service(service_id) is None:
        raise Rejected("Ответственная служба не найдена")


def _check_zone(db: DictionaryStore, zone_id: int | None) -> None:
    if zone_id and db.zone(zone_id) is None:
        raise Rejected("Зона обхода не найдена")


def _remove_unused_items(db: DictionaryStore, reports: list[int], source: Source, item_id: int) -> int:
    """Убрать из заблокированных отчётов пункты без отметок и вложений."""
    items = list(db.open_items(reports, source, item_id, unused_only=True))
    for item in items:
        item.section.snapshot = [entry for entry in item.section.snapshot
                                 if (entry.get("src", "area"), entry.get("id")) != (source, item_id)]
        db.delete_item(item)
    return len(items)


# ─────────────────────────── объекты ───────────────────────────

def list_areas(db: DictionaryStore) -> list[dict]:
    """Объекты обхода со своими пунктами. effective_total — пунктов в чек-листе объекта:
    шаблон зоны и свои."""
    zones = {z.id: z.name for z in db.zones()}
    svc_names = db.service_names()
    out = []
    zone_counts = db.items_by_zone()
    for area in db.areas():
        items = [{"id": it.id, "text": it.text, "sort_order": it.sort_order, "active": it.active,
                  "service_id": it.service_id, "service_name": svc_names.get(it.service_id or 0, "")}
                 for it in db.own_items(area.id)]
        zone_items = zone_counts.get(area.zone_id or 0, 0)
        own_active = len([i for i in items if i["active"]])
        out.append({"id": area.id, "name": area.name, "category": area.category, "zone_id": area.zone_id,
                    "zone_name": zones.get(area.zone_id or 0, area.category or ""),
                    "sort_order": area.sort_order, "active": area.active,
                    "items": items, "items_total": own_active, "effective_total": zone_items + own_active})
    return out


@_operation
def create_areas_bulk(db: DictionaryStore, principal: Principal, data: AreaBulkIn) -> int:
    """Создать объекты подряд; объект с уже занятым названием пропускается. Возвращает число созданных."""
    if data.count < 1 or data.count > 200:
        raise Rejected("Количество должно быть от 1 до 200")
    _check_zone(db, data.zone_id)
    created = 0
    for n in range(data.start, data.start + data.count):
        name = f"{data.prefix}{n}".strip()
        if db.area_named(name) is not None:
            continue
        db.add_area(name, data.category, data.zone_id, n % 1000 + 100, True)
        created += 1
    db.audit(principal, "night_areas_bulk", f"created:{created}", data.model_dump())
    return created


@_operation
def create_area(db: DictionaryStore, principal: Principal, data: AreaIn) -> int:
    name = data.name.strip()
    if not name:
        raise Rejected("Введите название области")
    if db.area_named(name) is not None:
        raise Conflict("Такая область уже есть")
    _check_zone(db, data.zone_id)
    area = db.add_area(name, data.category.strip(), data.zone_id, data.sort_order, data.active)
    db.audit(principal, "night_area_create", f"area:{area.id}", {"name": name})
    return area.id


@_operation
def update_area(db: DictionaryStore, principal: Principal, area_id: int, data: AreaIn) -> int:
    """Правка объекта. Смена зоны меняет чек-лист: он пересобирается в сменах, где объект ещё
    не начат. Возвращает число пересобранных объектов отчётов."""
    area = _area(db, area_id)
    name = data.name.strip()
    if name and name != area.name and db.area_named(name) not in (None, area_id):
        raise Conflict("Такая область уже есть")
    _check_zone(db, data.zone_id)
    old = {"name": area.name, "category": area.category, "active": area.active, "zone_id": area.zone_id}
    zone_changed = data.zone_id != area.zone_id
    area.name = name or area.name
    area.category = data.category.strip()
    area.zone_id = data.zone_id
    area.sort_order = data.sort_order
    area.active = data.active
    db.flush()
    touched = refresh_free_section(db, area) if zone_changed else 0
    db.audit(principal, "night_area_update", f"area:{area.id}",
             {"old": old, "new": data.model_dump(), "sections_refreshed": touched})
    return touched


@_operation
def delete_area(db: DictionaryStore, principal: Principal, area_id: int) -> int:
    """Отключить объект: из отчётов открытых смен он убирается вместе с фото пунктов, история
    закрытых смен остаётся. Возвращает число убранных объектов отчётов."""
    area = _area(db, area_id)
    removed = db.remove_open_sections(area_id)
    area.active = False
    db.audit(principal, "night_area_delete", f"area:{area.id}", {"sections_removed": removed})
    return removed


# ─────────────────────────── свои пункты объекта ───────────────────────────

@_operation
def add_item(db: DictionaryStore, principal: Principal, area_id: int, data: ItemIn) -> dict:
    """Свой пункт объекта. В открытых сменах добавляется только туда, где объект ещё не начат."""
    area = _area(db, area_id)
    text = data.text.strip()
    if not text:
        raise Rejected("Введите текст пункта")
    _check_service(db, data.service_id)
    item = db.add_own_item(area.id, text[:300], data.sort_order, data.active, data.service_id)
    service_name = db.service_names().get(item.service_id or 0, "")
    added = 0
    for sec in db.free_sections(area_id):
        db.add_check(sec.id, item.id, None, item.text, item.sort_order, item.service_id, service_name)
        sec.snapshot = [*sec.snapshot, {"id": item.id, "src": "area", "text": item.text, "overridden": False,
                                        "service_id": item.service_id, "service_name": service_name}]
        added += 1
    db.audit(principal, "night_item_create", f"item:{item.id}", {"area": area.name, "added_to": added})
    return {"id": item.id, "added_to_open_sections": added}


@_operation
def update_item(db: DictionaryStore, principal: Principal, item_id: int, data: ItemIn) -> None:
    """Правка своего пункта: текст, порядок и служба уходят в незакрытые объекты открытых смен;
    выключенный пункт без отметки и вложений оттуда убирается."""
    item = db.own_item(item_id)
    if item is None:
        raise NotFound("Пункт не найден")
    old_text = item.text
    _check_service(db, data.service_id)
    reports = db.lock_open_reports()
    item.text = data.text.strip()[:300] or item.text
    item.sort_order = data.sort_order
    item.active = data.active
    item.service_id = data.service_id
    service_name = db.service_names().get(item.service_id or 0, "")
    for ni in db.open_items(reports, "area", item.id):
        ni.text = item.text
        ni.sort_order = item.sort_order
        ni.service_id = item.service_id
        ni.service_name = service_name
    if not item.active:
        _remove_unused_items(db, reports, "area", item.id)
    db.audit(principal, "night_item_update", f"item:{item.id}", {"text": old_text, **data.model_dump()})


@_operation
def delete_item(db: DictionaryStore, principal: Principal, item_id: int) -> int:
    """Выключить свой пункт. В отчёте остаются отметки, вложения и закрытые объекты."""
    item = db.own_item(item_id)
    if item is None:
        raise NotFound("Пункт не найден")
    reports = db.lock_open_reports()
    item.active = False
    removed = _remove_unused_items(db, reports, "area", item.id)
    db.audit(principal, "night_item_delete", f"item:{item_id}", {"removed_from_open": removed})
    return removed


# ─────────────────────────── зоны ───────────────────────────

def list_zones(db: DictionaryStore) -> list[dict]:
    """Зоны обхода: сколько в зоне действующих объектов и пунктов шаблона."""
    areas_cnt = db.areas_by_zone()
    items_cnt = db.items_by_zone()
    return [zone_dict(z, areas_total=areas_cnt.get(z.id, 0), items_total=items_cnt.get(z.id, 0))
            for z in db.zones()]


@_operation
def create_zone(db: DictionaryStore, principal: Principal, data: ZoneIn) -> dict:
    name = data.name.strip()
    if not name:
        raise Rejected("Введите название зоны")
    if db.zone_named(name) is not None:
        raise Conflict("Такая зона уже есть")
    zone = db.add_zone(name[:160], data.sort_order, data.active)
    db.audit(principal, "night_zone_create", f"zone:{zone.id}", data.model_dump())
    return zone_dict(zone)


@_operation
def update_zone(db: DictionaryStore, principal: Principal, zone_id: int, data: ZoneIn) -> dict:
    """Правка зоны. Новое название уходит в отчёты открытых смен, закрытые хранят прежнее."""
    zone = _zone(db, zone_id)
    name = data.name.strip()
    if not name:
        raise Rejected("Введите название зоны")
    if db.zone_named(name) not in (None, zone_id):
        raise Conflict("Такая зона уже есть")
    old = {"name": zone.name, "sort_order": zone.sort_order, "active": zone.active}
    zone.name = name[:160]
    zone.sort_order = data.sort_order
    zone.active = data.active
    for sec in db.open_sections(zone.id):
        sec.zone_name = zone.name
    db.audit(principal, "night_zone_update", f"zone:{zone.id}", {"old": old, "new": data.model_dump()})
    return zone_dict(zone)


@_operation
def delete_zone(db: DictionaryStore, principal: Principal, zone_id: int) -> int:
    """Отключить зону: она перестаёт предлагаться в справочниках, её объекты и история смен
    остаются. Возвращает число действующих объектов зоны."""
    zone = _zone(db, zone_id)
    zone.active = False
    areas = db.areas_by_zone().get(zone.id, 0)
    db.audit(principal, "night_zone_delete", f"zone:{zone_id}", {"areas_left": areas})
    return areas


# ─────────────────────────── шаблон чек-листа зоны ───────────────────────────

def zone_items(db: DictionaryStore, zone_id: int) -> dict:
    """Шаблон чек-листа зоны и её объекты. overrides — у скольких объектов пункт изменён."""
    zone = _zone(db, zone_id)
    rows = list(db.areas(zone_id))
    areas = [{"id": a.id, "name": a.name, "active": bool(a.active)} for a in rows]
    area_ids = [a.id for a in rows]
    overrides = db.override_counts(area_ids) if area_ids else {}
    svc_names = db.service_names()
    items = [{"id": i.id, "text": i.text, "sort_order": i.sort_order, "active": bool(i.active),
              "overrides": overrides.get(i.id, 0), "service_id": i.service_id,
              "service_name": svc_names.get(i.service_id or 0, "")}
             for i in db.zone_items(zone_id)]
    return {"zone": zone_dict(zone, areas_total=len(areas), items_total=len([i for i in items if i["active"]])),
            "items": items, "areas": areas}


@_operation
def add_zone_item(db: DictionaryStore, principal: Principal, zone_id: int, data: ItemIn) -> dict:
    """Пункт шаблона зоны: попадает в чек-листы всех её объектов. В открытых сменах — только
    туда, где объект ещё не начат."""
    zone = _zone(db, zone_id)
    text = data.text.strip()
    if not text:
        raise Rejected("Введите текст пункта")
    _check_service(db, data.service_id)
    item = db.add_zone_item(zone.id, text[:300], data.sort_order, data.active, data.service_id)
    refreshed = sum(refresh_free_section(db, area) for area in db.areas(zone.id, active_only=True))
    db.audit(principal, "night_zone_item_create", f"zone:{zone.id}",
             {**data.model_dump(), "sections_refreshed": refreshed})
    return {"id": item.id, "sections_refreshed": refreshed}


@_operation
def update_zone_item(db: DictionaryStore, principal: Principal, item_id: int, data: ItemIn) -> int:
    """Правка пункта шаблона: текст и служба уходят в незакрытые объекты открытых смен, кроме
    объектов со своей формулировкой или своей службой. Возвращает число убранных пунктов
    отчётов (если пункт выключен)."""
    item = db.zone_item(item_id)
    if item is None:
        raise NotFound("Пункт не найден")
    _check_service(db, data.service_id)
    reports = db.lock_open_reports()
    old_text = item.text
    item.text = data.text.strip()[:300] or item.text
    item.sort_order = data.sort_order
    item.active = data.active
    item.service_id = data.service_id
    service_name = db.service_names().get(item.service_id or 0, "")
    overrides: dict[int | None, Override] = {o.area_id: o for o in db.overrides_for_item(item.id)}
    for ni in db.open_items(reports, "zone", item.id):
        ov = overrides.get(ni.section.area_id)
        if ov is None or not ov.text:
            ni.text = item.text
        ni.sort_order = item.sort_order
        if ov is None or not ov.service_id:
            ni.service_id = item.service_id
            ni.service_name = service_name
    removed = _remove_unused_items(db, reports, "zone", item.id) if not item.active else 0
    db.audit(principal, "night_zone_item_update", f"zone_item:{item.id}",
             {"old_text": old_text, **data.model_dump(), "removed_from_open": removed})
    return removed


@_operation
def delete_zone_item(db: DictionaryStore, principal: Principal, item_id: int) -> int:
    """Выключить пункт шаблона. В отчёте остаются отметки, вложения и закрытые объекты."""
    item = db.zone_item(item_id)
    if item is None:
        raise NotFound("Пункт не найден")
    reports = db.lock_open_reports()
    item.active = False
    removed = _remove_unused_items(db, reports, "zone", item.id)
    db.audit(principal, "night_zone_item_delete", f"zone_item:{item_id}", {"removed_from_open": removed})
    return removed


# ─────────────────────────── чек-лист объекта и его особенности ───────────────────────────

def area_checklist(db: DictionaryStore, area_id: int) -> dict:
    """Чек-лист объекта для настроек: шаблон зоны с особенностями объекта, свои пункты и итог."""
    area = _area(db, area_id)
    zone = db.zone(area.zone_id) if area.zone_id else None
    overrides = {o.zone_item_id: o for o in db.overrides_for_area(area.id)}
    svc_names = db.service_names()
    template = []
    if zone is not None:
        for i in db.zone_items(zone.id, active_only=True):
            ov = overrides.get(i.id)
            sid = ov.service_id if (ov and ov.service_id) else i.service_id
            template.append({
                "id": i.id, "text": i.text, "sort_order": i.sort_order,
                "override_text": ov.text if ov else "", "disabled": bool(ov.disabled) if ov else False,
                "effective_text": (ov.text if ov and ov.text else i.text),
                "in_checklist": not (ov.disabled if ov else False),
                "service_id": i.service_id, "service_name": svc_names.get(i.service_id or 0, ""),
                "override_service_id": ov.service_id if ov else None,
                "override_service_name": svc_names.get(ov.service_id or 0, "") if ov else "",
                "effective_service_id": sid, "effective_service_name": svc_names.get(sid or 0, "")})
    own = [{"id": i.id, "text": i.text, "sort_order": i.sort_order, "active": bool(i.active),
            "service_id": i.service_id, "service_name": svc_names.get(i.service_id or 0, "")}
           for i in db.own_items(area.id, active_only=True)]
    return {"area": {"id": area.id, "name": area.name, "zone_id": area.zone_id,
                     "zone_name": zone.name if zone else (area.category or ""), "active": bool(area.active)},
            "zone_items": template, "own_items": own, "effective": effective_items(db, area)}


@_operation
def set_override(db: DictionaryStore, principal: Principal, area_id: int, zone_item_id: int, data: OverrideIn) -> dict:
    """Особенность объекта для пункта шаблона зоны. Пустая формулировка, пункт не отключён и
    служба не задана — «как в шаблоне»: запись особенности удаляется. Применяется к сменам,
    где объект ещё не начат."""
    area = _area(db, area_id)
    item = db.zone_item(zone_item_id)
    if item is None:
        raise NotFound("Пункт шаблона зоны не найден")
    if item.zone_id != area.zone_id:
        raise Rejected("Пункт не из шаблона зоны этого объекта")
    _check_service(db, data.service_id)
    text = data.text.strip()[:300]
    ov = db.override(area.id, item.id)
    if not text and not data.disabled and not data.service_id:
        if ov is not None:
            db.delete_override(ov)
    elif ov is None:
        db.add_override(area.id, item.id, text, bool(data.disabled), data.service_id)
    else:
        ov.text = text
        ov.disabled = bool(data.disabled)
        ov.service_id = data.service_id
    db.flush()
    touched = refresh_free_section(db, area)
    db.audit(principal, "night_override_set", f"area:{area.id}",
             {"zone_item_id": item.id, "text": text, "disabled": bool(data.disabled),
           "service_id": data.service_id, "sections_refreshed": touched})
    return {"sections_refreshed": touched, "effective": effective_items(db, area)}


@_operation
def reset_override(db: DictionaryStore, principal: Principal, area_id: int, zone_item_id: int) -> int:
    """Убрать особенность: пункт у объекта снова как в шаблоне зоны. Возвращает число
    пересобранных объектов отчётов."""
    area = _area(db, area_id)
    ov = db.override(area.id, zone_item_id)
    touched = 0
    if ov is not None:
        db.delete_override(ov)
        db.flush()              # чек-лист пересобирается уже без особенности
        touched = refresh_free_section(db, area)
    db.audit(principal, "night_override_reset", f"area:{area.id}",
             {"zone_item_id": zone_item_id, "sections_refreshed": touched})
    return touched


# ─────────────────────────── ответственные службы ───────────────────────────

def list_services(db: DictionaryStore) -> list[dict]:
    """Службы: каналы, получатели и сколько действующих пунктов за каждой закреплено."""
    zone_counts = db.counts_by_service("zone")
    own_counts = db.counts_by_service("area")
    unavailable = db.unavailable_chat_ids()
    return [service_dict(s, unavailable, items_total=zone_counts.get(s.id, 0) + own_counts.get(s.id, 0))
            for s in db.services()]


def _service_name_taken(db: DictionaryStore, name: str, exclude_id: int | None = None) -> bool:
    """Занято ли название службы — без учёта регистра."""
    want = name.strip().casefold()
    return any(n.strip().casefold() == want for sid, n in db.service_names().items() if sid != exclude_id)


def _service_fields(db: DictionaryStore, data: ServiceIn, exclude_id: int | None = None) -> ServiceFields:
    """Проверенные поля службы: название свободно, выбран канал, у письма есть ящик."""
    name = data.name.strip()[:160]
    if not name:
        raise Rejected("Введите название службы")
    if _service_name_taken(db, name, exclude_id):
        raise Conflict("Служба с таким названием уже есть")
    if any(cid >= 0 for cid in data.chat_ids):
        raise Rejected("Для службы разрешены только группы и каналы Telegram")
    if not data.use_telegram and not data.use_email:
        raise Rejected("Выберите хотя бы один канал: чат Telegram и/или письмо")
    if data.use_email and "@" not in (data.email_to or ""):
        raise Rejected("Укажите почтовый ящик службы (канал «письмо» включён)")
    return {"name": name, "sort_order": data.sort_order, "active": data.active,
            "use_telegram": data.use_telegram, "use_email": data.use_email,
            "email_to": data.email_to.strip()[:200], "email_copy": data.email_copy.strip()[:400],
            "chat_ids": list(data.chat_ids), "note": data.note.strip()[:300]}


@_operation
def create_service(db: DictionaryStore, principal: Principal, data: ServiceIn) -> dict:
    svc = db.add_service(_service_fields(db, data))
    db.audit(principal, "night_service_create", f"service:{svc.id}", data.model_dump())
    return service_dict(svc, db.unavailable_chat_ids())


@_operation
def update_service(db: DictionaryStore, principal: Principal, service_id: int, data: ServiceIn) -> dict:
    """Правка службы. Новое название уходит в незакрытые объекты открытых смен, закрытые
    хранят прежнее."""
    svc = db.service(service_id)
    if svc is None:
        raise NotFound("Служба не найдена")
    fields = _service_fields(db, data, exclude_id=svc.id)
    unavailable = db.unavailable_chat_ids()
    old = service_dict(svc, unavailable)
    for key, value in fields.items():
        setattr(svc, key, value)
    db.flush()
    updated = 0
    for ni in db.service_items(svc.id):
        ni.service_name = svc.name
        updated += 1
    new = service_dict(svc, unavailable)
    db.audit(principal, "night_service_update", f"service:{svc.id}",
             {"old": old, "new": new, "open_items_updated": updated})
    return {"service": new, "open_items_updated": updated}


@_operation
def delete_service(db: DictionaryStore, principal: Principal, service_id: int) -> int:
    """Отключить службу: она не предлагается в справочнике и не участвует в новых отправках;
    пункты и история закрытых смен остаются. Возвращает число пунктов шаблонов зон, которые
    за ней закреплены, — их стоит переназначить."""
    svc = db.service(service_id)
    if svc is None:
        raise NotFound("Служба не найдена")
    svc.active = False
    items_total = db.counts_by_service("zone").get(svc.id, 0)
    db.audit(principal, "night_service_delete", f"service:{service_id}",
             {"name": svc.name, "items_total": items_total})
    return items_total
