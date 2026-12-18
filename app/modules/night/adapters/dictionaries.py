"""SQL-запросы справочника и снимков обхода. Все операции используют одну сессию запроса."""
from __future__ import annotations

from collections.abc import Iterable
from contextlib import AbstractContextManager

from sqlalchemy import Exists, NotNullable, Select, func, select
from sqlalchemy.orm import Session

from app.core.audit import audit
from app.core.auth import Principal
from app.core.db import transaction
from app.core.media import Photo, delete_photo_files
from app.core.permissions import has_perm
from app.modules.notify.application import unavailable_chat_ids
from app.modules.notify.models import ResponsibilityService

from ..ports.dictionaries import (
    Area,
    Item,
    NamedRecord,
    OpenItem,
    Override,
    Section,
    Service,
    ServiceFields,
    Source,
    ZoneItem,
)
from .orm import (
    ChecklistItem,
    ChecklistOverride,
    NightArea,
    NightAreaSection,
    NightCheckItem,
    NightReport,
    NightZone,
    ZoneChecklistItem,
)


def _open_items() -> Select[NightCheckItem]:
    return (select(NightCheckItem)
            .join(NightAreaSection, NightAreaSection.id == NightCheckItem.section_id)
            .join(NightReport, NightReport.id == NightAreaSection.report_id)
            .where(NightReport.status == "open", NightAreaSection.status != "done"))


def _has_attachment() -> Exists:
    return select(Photo.id).where(Photo.kind == "night_item", Photo.ref_id == NightCheckItem.id).exists()


class SqlDictionaryStore:
    def __init__(self, db: Session) -> None:
        self.db = db

    def active_zones(self) -> dict[int, str]:
        return {z.id: z.name for z in self.db.scalars(select(NightZone).where(NightZone.active.is_(True)))}

    def areas_by_zone(self) -> dict[int, int]:
        return dict(self.db.execute(select(NotNullable(NightArea.zone_id), func.count(NightArea.id))
                                    .where(NightArea.active.is_(True), NightArea.zone_id.is_not(None))
                                    .group_by(NightArea.zone_id)).all())

    def zones_with_items(self) -> set[int]:
        return set(self.db.scalars(select(ZoneChecklistItem.zone_id)
                                   .where(ZoneChecklistItem.active.is_(True)).distinct()))

    def transaction(self) -> AbstractContextManager[None]:
        return transaction(self.db)

    def audit(self, principal: Principal, action: str, target: str, payload: dict) -> None:
        audit(self.db, principal, action, target, payload)

    def can_edit(self, principal: Principal) -> bool:
        return has_perm(self.db, principal, "night.edit")

    def flush(self) -> None:
        self.db.flush()

    def area(self, area_id: int) -> Area | None:
        return self.db.get(NightArea, area_id)

    def zone(self, zone_id: int) -> NamedRecord | None:
        return self.db.get(NightZone, zone_id)

    def service(self, service_id: int) -> Service | None:
        return self.db.get(ResponsibilityService, service_id)

    def own_item(self, item_id: int) -> Item | None:
        return self.db.get(ChecklistItem, item_id)

    def zone_item(self, item_id: int) -> ZoneItem | None:
        return self.db.get(ZoneChecklistItem, item_id)

    def zones(self) -> Iterable[NamedRecord]:
        return self.db.scalars(select(NightZone).order_by(NightZone.sort_order, NightZone.id))

    def areas(self, zone_id: int | None = None, *, active_only: bool = False) -> Iterable[Area]:
        query = select(NightArea).order_by(NightArea.sort_order, NightArea.id)
        if zone_id is not None:
            query = query.where(NightArea.zone_id == zone_id)
        if active_only:
            query = query.where(NightArea.active.is_(True))
        return self.db.scalars(query)

    def own_items(self, area_id: int, *, active_only: bool = False) -> Iterable[Item]:
        query = select(ChecklistItem).where(ChecklistItem.area_id == area_id)
        if active_only:
            query = query.where(ChecklistItem.active.is_(True))
        return self.db.scalars(query.order_by(ChecklistItem.sort_order, ChecklistItem.id))

    def zone_items(self, zone_id: int, *, active_only: bool = False) -> Iterable[ZoneItem]:
        query = select(ZoneChecklistItem).where(ZoneChecklistItem.zone_id == zone_id)
        if active_only:
            query = query.where(ZoneChecklistItem.active.is_(True))
        return self.db.scalars(query.order_by(ZoneChecklistItem.sort_order, ZoneChecklistItem.id))

    def items_by_zone(self) -> dict[int, int]:
        return dict(self.db.execute(select(ZoneChecklistItem.zone_id, func.count(ZoneChecklistItem.id))
                                    .where(ZoneChecklistItem.active.is_(True))
                                    .group_by(ZoneChecklistItem.zone_id)).all())

    def area_named(self, name: str) -> int | None:
        return self.db.scalar(select(NightArea.id).where(NightArea.name == name))

    def zone_named(self, name: str) -> int | None:
        return self.db.scalar(select(NightZone.id).where(NightZone.name == name))

    def add_area(self, name: str, category: str, zone_id: int | None, sort_order: int, active: bool) -> Area:
        area = NightArea(name=name, category=category, zone_id=zone_id, sort_order=sort_order, active=active)
        self.db.add(area)
        self.db.flush()
        return area

    def add_zone(self, name: str, sort_order: int, active: bool) -> NamedRecord:
        zone = NightZone(name=name, sort_order=sort_order, active=active)
        self.db.add(zone)
        self.db.flush()
        return zone

    def add_own_item(self, area_id: int, text: str, sort_order: int, active: bool, service_id: int | None) -> Item:
        item = ChecklistItem(area_id=area_id, text=text, sort_order=sort_order, active=active, service_id=service_id)
        self.db.add(item)
        self.db.flush()
        return item

    def add_zone_item(self, zone_id: int, text: str, sort_order: int, active: bool, service_id: int | None) -> ZoneItem:
        item = ZoneChecklistItem(zone_id=zone_id, text=text, sort_order=sort_order, active=active, service_id=service_id)
        self.db.add(item)
        self.db.flush()
        return item

    def overrides_for_area(self, area_id: int) -> Iterable[Override]:
        return self.db.scalars(select(ChecklistOverride).where(ChecklistOverride.area_id == area_id))

    def overrides_for_item(self, item_id: int) -> Iterable[Override]:
        return self.db.scalars(select(ChecklistOverride).where(ChecklistOverride.zone_item_id == item_id))

    def override_counts(self, area_ids: list[int]) -> dict[int, int]:
        return dict(self.db.execute(select(ChecklistOverride.zone_item_id, func.count(ChecklistOverride.id))
                                    .where(ChecklistOverride.area_id.in_(area_ids))
                                    .group_by(ChecklistOverride.zone_item_id)).all())

    def override(self, area_id: int, zone_item_id: int) -> Override | None:
        return self.db.scalar(select(ChecklistOverride).where(ChecklistOverride.area_id == area_id,
                                                              ChecklistOverride.zone_item_id == zone_item_id))

    def add_override(self, area_id: int, zone_item_id: int, text: str, disabled: bool, service_id: int | None) -> None:
        self.db.add(ChecklistOverride(area_id=area_id, zone_item_id=zone_item_id, text=text,
                                      disabled=disabled, service_id=service_id))

    def delete_override(self, override: Override) -> None:
        self.db.delete(override)

    def unavailable_chat_ids(self) -> set[int]:
        return unavailable_chat_ids(self.db)

    def services(self) -> Iterable[Service]:
        return self.db.scalars(select(ResponsibilityService)
                               .order_by(ResponsibilityService.sort_order, ResponsibilityService.id))

    def service_names(self) -> dict[int, str]:
        return dict(self.db.execute(select(ResponsibilityService.id, ResponsibilityService.name)).all())

    def add_service(self, fields: ServiceFields) -> Service:
        svc = ResponsibilityService(**fields)
        self.db.add(svc)
        self.db.flush()
        return svc

    def counts_by_service(self, source: Source) -> dict[int, int]:
        model = ZoneChecklistItem if source == "zone" else ChecklistItem
        return dict(self.db.execute(select(NotNullable(model.service_id), func.count(model.id))
                                    .where(model.active.is_(True), model.service_id.is_not(None))
                                    .group_by(model.service_id)).all())

    def service_items(self, service_id: int) -> Iterable[OpenItem]:
        return self.db.scalars(_open_items().where(NightCheckItem.service_id == service_id))

    def lock_open_reports(self) -> list[int]:
        return list(self.db.scalars(select(NightReport.id).where(NightReport.status == "open")
                                    .order_by(NightReport.id).with_for_update(key_share=True)))

    def open_items(self, reports: list[int], source: Source, item_id: int, *, unused_only: bool = False) -> Iterable[OpenItem]:
        column = NightCheckItem.item_id if source == "area" else NightCheckItem.zone_item_id
        query = _open_items().where(NightAreaSection.report_id.in_(reports), column == item_id)
        if unused_only:
            query = query.where(NightCheckItem.answer == "", ~_has_attachment())
        return self.db.scalars(query)

    def delete_item(self, item: OpenItem) -> None:
        self.db.delete(item)

    def open_sections(self, zone_id: int) -> Iterable[Section]:
        return self.db.scalars(select(NightAreaSection).join(NightReport, NightReport.id == NightAreaSection.report_id)
                               .where(NightAreaSection.zone_id == zone_id, NightReport.status == "open"))

    def free_sections(self, area_id: int) -> Iterable[Section]:
        return self.db.scalars(select(NightAreaSection).join(NightReport, NightReport.id == NightAreaSection.report_id)
                               .where(NightReport.status == "open", NightAreaSection.area_id == area_id,
                                      NightAreaSection.status == "free"))

    def untouched_sections(self, reports: list[int], area_id: int) -> Iterable[Section]:
        attached = select(NightCheckItem.id).where(NightCheckItem.section_id == NightAreaSection.id,
                                                    _has_attachment()).exists()
        return self.db.scalars(select(NightAreaSection).where(NightAreaSection.area_id == area_id,
                                                              NightAreaSection.report_id.in_(reports),
                                                              NightAreaSection.status == "free",
                                                              ~attached).execution_options(populate_existing=True))

    def clear_section_items(self, section: Section) -> None:
        for item in self.db.scalars(select(NightCheckItem).where(NightCheckItem.section_id == section.id)):
            self.db.delete(item)
        self.db.flush()

    def add_check(self, section_id: int, item_id: int | None, zone_item_id: int | None, text: str, sort_order: int,
                  service_id: int | None, service_name: str) -> None:
        self.db.add(NightCheckItem(section_id=section_id, item_id=item_id, zone_item_id=zone_item_id, text=text,
                                   sort_order=sort_order, service_id=service_id, service_name=service_name))

    def remove_open_sections(self, area_id: int) -> int:
        sections = list(self.db.scalars(select(NightAreaSection).join(NightReport)
                                        .where(NightReport.status == "open", NightAreaSection.area_id == area_id)))
        for section in sections:
            delete_photo_files(self.db, "night_item", [i.id for i in section.items])
            self.db.delete(section)
        return len(sections)
