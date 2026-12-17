"""Запросы и блокировки ночного отчёта. Транзакцией управляет сценарий смены."""
from __future__ import annotations

import datetime as dt
from collections.abc import Iterable
from contextlib import AbstractContextManager

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, selectinload

from app.core.audit import audit
from app.core.auth import Principal
from app.core.db import transaction
from app.core.media import BASE_DIR, Photo, photos_of, save_photo_ref
from app.core.media_types import UploadRef
from app.core.permissions import has_perm
from app.core.settings_store import Setting

from ..ports.reports import NewItem, NewSection, ReportSection
from .orm import NightAreaSection, NightCheckItem, NightInterception, NightReport

_START_DATE = "night_start_date"
_REPORT_SECTIONS = selectinload(NightReport.areas).selectinload(NightAreaSection.items)


class SqlReportStore:
    def __init__(self, db: Session) -> None:
        self.db = db

    def lock_schedule(self) -> None:
        # Общий замок до конца транзакции действует и до появления строки настройки.
        self.db.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(_START_DATE, 0))))

    def start_date(self) -> dt.date | None:
        value = self.db.scalar(select(Setting.value).where(Setting.key == _START_DATE))
        return dt.date.fromisoformat(value) if value is not None else None

    def earliest_date(self) -> dt.date | None:
        return self.db.scalar(select(func.min(NightReport.date)))

    def save_start_date(self, day: dt.date) -> None:
        stmt = insert(Setting).values(key=_START_DATE, value=day.isoformat())
        self.db.execute(stmt.on_conflict_do_update(index_elements=[Setting.key], set_={"value": stmt.excluded.value}))

    def by_id(self, report_id: int, *, with_areas: bool = False) -> NightReport | None:
        options = (_REPORT_SECTIONS,) if with_areas else ()
        return self.db.get(NightReport, report_id, options=options)

    def lock_report(self, report_id: int, *, with_areas: bool) -> NightReport | None:
        # FOR NO KEY UPDATE сериализует правки, оставляя доступными проверки внешних ключей.
        options = (_REPORT_SECTIONS,) if with_areas else ()
        return self.db.get(NightReport, report_id, options=options, populate_existing=True,
                           with_for_update={"key_share": True})

    def by_date(self, day: dt.date, *, with_areas: bool = False) -> NightReport | None:
        query = select(NightReport).where(NightReport.date == day)
        if with_areas:
            query = query.options(_REPORT_SECTIONS)
        return self.db.scalar(query)

    def archive(self, limit: int) -> Iterable[NightReport]:
        return self.db.scalars(select(NightReport).options(_REPORT_SECTIONS)
                               .order_by(NightReport.date.desc()).limit(limit))

    def dates_through(self, day: dt.date) -> set[dt.date]:
        return set(self.db.scalars(select(NightReport.date).where(NightReport.date <= day)))

    def auto_close_candidates(self) -> Iterable[tuple[int, dt.date]]:
        rows = self.db.execute(select(NightReport.id, NightReport.date)
                               .where(NightReport.status == "open", NightReport.reopened_at.is_(None))
                               .order_by(NightReport.id))
        return [(report_id, day) for report_id, day in rows]

    def add_report(self, day: dt.date) -> NightReport:
        report = NightReport(date=day)
        self.db.add(report)
        return report

    def add_section(self, snapshot: NewSection) -> NightAreaSection:
        section = NightAreaSection(**snapshot)
        self.db.add(section)
        return section

    def add_item(self, snapshot: NewItem) -> None:
        self.db.add(NightCheckItem(**snapshot))

    def flush(self) -> None:
        self.db.flush()

    def section_report_id(self, section_id: int) -> int | None:
        return self.db.scalar(select(NightAreaSection.report_id).where(NightAreaSection.id == section_id))

    def item_section_id(self, item_id: int) -> int | None:
        return self.db.scalar(select(NightCheckItem.section_id).where(NightCheckItem.id == item_id))

    def section(self, section_id: int, *, refresh: bool = False, with_items: bool = False) -> NightAreaSection | None:
        options = (selectinload(NightAreaSection.items),) if with_items else ()
        return self.db.get(NightAreaSection, section_id, populate_existing=refresh, options=options)

    def item(self, item_id: int) -> NightCheckItem | None:
        return self.db.get(NightCheckItem, item_id)

    def cars_section(self, report_id: int) -> NightAreaSection | None:
        return self.db.scalar(select(NightAreaSection)
                              .where(NightAreaSection.report_id == report_id, NightAreaSection.area_id.is_(None),
                                     NightAreaSection.category == "cars")
                              .order_by(NightAreaSection.sort_order, NightAreaSection.id)
                              .limit(1).execution_options(populate_existing=True))

    def intercept(self, section: ReportSection, user_id: int, name: str) -> None:
        self.db.add(NightInterception(report_id=section.report_id, section_id=section.id,
                                      from_user_id=section.taken_by, from_user_name=section.taken_by_name,
                                      to_user_id=user_id, to_user_name=name))

    def interceptions(self, report_id: int) -> Iterable[NightInterception]:
        return self.db.scalars(select(NightInterception).where(NightInterception.report_id == report_id)
                               .order_by(NightInterception.ts, NightInterception.id))

    def lock_items(self, ids: list[int]) -> Iterable[NightCheckItem]:
        return self.db.scalars(select(NightCheckItem).where(NightCheckItem.id.in_(ids))
                               .order_by(NightCheckItem.id).with_for_update()
                               .execution_options(populate_existing=True))

    def release_group(self, group_id: int) -> None:
        self.db.execute(update(NightCheckItem).where(NightCheckItem.dispatch_id == group_id)
                        .values(dispatch_id=None, dispatched_at=None))

    def expire_all(self) -> None:
        self.db.expire_all()

    def photos(self, kind: str, ids: list[int]) -> dict[int, list[dict]]:
        return photos_of(self.db, kind, ids)

    def photo_paths(self, ids: list[int]) -> dict[int, str]:
        rows = self.db.scalars(select(Photo).where(Photo.id.in_(ids)))
        return {p.id: str(BASE_DIR / p.path) if p.path else "" for p in rows}

    def company(self) -> str:
        setting = self.db.get(Setting, "doc_company")
        return setting.value if setting and setting.value else ""

    def transaction(self) -> AbstractContextManager[None]:
        return transaction(self.db)

    def audit(self, principal: Principal, action: str, target: str, payload: dict | None = None) -> None:
        audit(self.db, principal, action, target, payload)

    def may_reopen_any(self, principal: Principal) -> bool:
        return has_perm(self.db, principal, "night.reopen_any")

    def save_item_photo(self, item_id: int, ref: UploadRef, user_id: int, name: str) -> tuple[int, str]:
        photo = save_photo_ref(self.db, kind="night_item", ref_id=item_id, ref=ref, user_id=user_id, user_name=name)
        return photo.id, photo.media_type
