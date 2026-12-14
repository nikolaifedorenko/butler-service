"""Ночной отчёт: движок смен 20:00–08:00 (Europe/Moscow).

Правила (по ТЗ):
  * отчёт создаётся автоматически ровно на каждую ночную смену — в 20:00;
    если сервер был выключен, отчёт создаётся «задним числом» при старте;
  * список областей и пункты чек-листов ФИКСИРУЮТСЯ снимком на момент создания
    отчёта — правки справочников позже не ломают открытые и закрытые отчёты;
  * закрепление области за батлером рекомендательное: второй может «перехватить»,
    система предупредит и запишет факт перехвата в историю;
  * в 08:00 следующего дня отчёт закрывается сам: все области закрыты → «полный»,
    есть незакрытые → «неполный». После закрытия отчёт только для чтения;
  * менеджер может переоткрыть закрытый отчёт (например, чтобы исправить отметки):
    автозакрытие для такого отчёта выключается (reopened_at), и он закрывается
    вручную повторно — фоновая синхронизация его больше не трогает;
  * обслуживание (досоздание смен и автозакрытие) работает при старте сервера и
    задачей очереди night_sync (воркер, модуль jobs), а НЕ в GET-запросах раздела.

Моменты хранятся с поясом; границы смены (20:00, 08:00) — по времени объекта.
"""
from __future__ import annotations

import copy
import datetime as dt
from collections.abc import Callable
from typing import Any

from sqlalchemy import Exists, select
from sqlalchemy.orm import Session, selectinload

from app.core.db import transaction, transactional
from app.core.media import Photo, photos_of
from app.core.time import TZ, local_iso, local_now, to_local
from app.modules.cars.ports.store import CarStore
from app.modules.notify.application.catalog import ResponsibilityService

from ..adapters.orm import (
    ChecklistItem,
    ChecklistOverride,
    NightArea,
    NightAreaSection,
    NightCheckItem,
    NightInterception,
    NightReport,
    NightZone,
    ZoneChecklistItem,
)

_car_store: Callable[[Session], CarStore]


def set_car_store(factory: Callable[[Session], CarStore]) -> None:
    global _car_store
    _car_store = factory


def car_store(db: Session) -> CarStore:
    """Без открытия второй сессии — замки отчёта действуют до завершения всей операции."""
    return _car_store(db)


SHIFT_START = dt.time(20, 0)   # начало ночной смены
SHIFT_END = dt.time(8, 0)      # автозакрытие
CAR_AREA_NAME = "Проверка электрокаров"   # специальная область обхода каров
# насколько глубоко sync_reports() досоздаёт пропущенные смены «задним числом».
# Если сервер пролежал дольше — более старые смены НЕ восстанавливаются (осознанное
# ограничение). Раньше здесь стояла формула min(len(have) + 31, 31), которая всегда
# давала 31 и лишь имитировала более умное поведение.
BACKFILL_DAYS = 31


def shift_date_at(moment: dt.datetime) -> dt.date:
    """Дате начала смены принадлежит интервал [20:00 Д, 08:00 Д+1) по времени объекта."""
    return (to_local(moment) - dt.timedelta(hours=12)).date()


def current_shift_date(now: dt.datetime | None = None) -> dt.date:
    return shift_date_at(now or local_now())


def shift_start(shift_d: dt.date) -> dt.datetime:
    """Момент начала смены D — 20:00 по времени объекта."""
    return dt.datetime.combine(shift_d, SHIFT_START, TZ)


def close_deadline(shift_d: dt.date) -> dt.datetime:
    """Момент автозакрытия отчёта за смену D — 08:00 следующих суток по времени объекта."""
    return dt.datetime.combine(shift_d + dt.timedelta(days=1), SHIFT_END, TZ)


def services_map(db: Session) -> dict[int, str]:
    """Названия ответственных служб одним запросом: {id: name}."""
    return {s.id: s.name for s in db.scalars(select(ResponsibilityService))}


def service_dict(svc: ResponsibilityService, *, items_total: int = 0) -> dict:
    """Служба справочника: каналы доставки, ящик, закреплённые чаты, число пунктов.

    ready_* — можно ли отправлять этим каналом (канал включён и заполнен получатель):
    интерфейс показывает предупреждение, пока служба не готова, а этап 5 не шлёт
    в пустоту. Чаты закрепляются из общего каталога Telegram («Настройки → Чаты и
    Почта»), поэтому здесь только их id.
    """
    chats = list(svc.chat_ids)
    return {
        "id": svc.id, "name": svc.name, "sort_order": svc.sort_order,
        "active": bool(svc.active),
        "use_telegram": bool(svc.use_telegram), "use_email": bool(svc.use_email),
        "email_to": svc.email_to or "", "email_copy": svc.email_copy or "",
        "chat_ids": chats, "note": svc.note or "", "items_total": items_total,
        "ready_telegram": bool(svc.use_telegram and chats),
        "ready_email": bool(svc.use_email and (svc.email_to or "").strip()),
        "ready": bool((svc.use_telegram and chats) or (svc.use_email and (svc.email_to or "").strip())),
        "created_at": local_iso(svc.created_at, "seconds"),
    }


def effective_items(db: Session, area: NightArea) -> list[dict]:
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
    svc_names = services_map(db)
    if area.zone_id:
        zone_items = list(db.scalars(
            select(ZoneChecklistItem)
            .where(ZoneChecklistItem.zone_id == area.zone_id, ZoneChecklistItem.active.is_(True))
            .order_by(ZoneChecklistItem.sort_order, ZoneChecklistItem.id)))
        ovs = ({o.zone_item_id: o for o in db.scalars(
            select(ChecklistOverride).where(ChecklistOverride.area_id == area.id))}
            if zone_items else {})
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
    for own in db.scalars(select(ChecklistItem)
                          .where(ChecklistItem.area_id == area.id, ChecklistItem.active.is_(True))
                          .order_by(ChecklistItem.sort_order, ChecklistItem.id)):
        out.append({"id": own.id, "src": "area", "text": own.text, "overridden": False,
                    "service_id": own.service_id, "service_name": svc_names.get(own.service_id or 0, ""),
                    "service_own": False})
    return out


@transactional
def ensure_report(db: Session, shift_d: dt.date, *, cars_step: bool = True) -> NightReport | None:
    """Создать отчёт за смену, если его ещё нет (идемпотентно).

    Снимок областей: активные области справочника + их активные пункты.
    Отчёт за текущую (ещё не начавшуюся) смену создаётся только начиная с 20:00,
    чтобы батлеры не видели «будущий» отчёт днём.
    """
    report = db.scalar(select(NightReport).where(NightReport.date == shift_d))
    if report:
        return report
    # Будущую смену раньше её начала не создаём. Сравниваем именно с моментом старта
    # смены (20:00 даты shift_d), а не с «сегодняшней» датой: иначе смена, идущая
    # сейчас (например 02:00 ночи), осталась бы без отчёта при старте сервера
    # после 20:00 — ночная бригада видела бы пустой раздел до самого закрытия.
    if local_now() < shift_start(shift_d):
        return None

    report = NightReport(date=shift_d)
    db.add(report)
    db.flush()

    order = 10
    areas = list(db.scalars(select(NightArea).where(NightArea.active.is_(True))
                            .order_by(NightArea.sort_order, NightArea.id)))
    zones = {z.id: z.name for z in db.scalars(select(NightZone))}
    for area in areas:
        # чек-лист объекта = шаблон зоны + свои пункты − отключённые (снимком в отчёт)
        snap = effective_items(db, area)
        section = NightAreaSection(
            report_id=report.id, area_id=area.id, name=area.name, category=area.category,
            zone_id=area.zone_id, zone_name=zones.get(area.zone_id or 0, area.category or ""),
            snapshot=snap, sort_order=order)
        db.add(section)
        db.flush()
        for i, s in enumerate(snap):
            db.add(NightCheckItem(section_id=section.id,
                                  item_id=s["id"] if s["src"] == "area" else None,
                                  zone_item_id=s["id"] if s["src"] == "zone" else None,
                                  text=s["text"], sort_order=(i + 1) * 10,
                                  service_id=s.get("service_id"),
                                  service_name=s.get("service_name") or ""))
        order += 10

    if cars_step:
        db.add(NightAreaSection(report_id=report.id, area_id=None, name=CAR_AREA_NAME,
                                category="cars", snapshot=[], sort_order=order))
    return report


def lock_report(db: Session, report_id: int, *, with_areas: bool = False) -> NightReport | None:
    """Взять общий замок операций смены до commit и перечитать состояние отчёта."""
    options = (selectinload(NightReport.areas).selectinload(NightAreaSection.items),) if with_areas else ()
    # FOR NO KEY UPDATE сериализует правки, оставляя доступными проверки внешних ключей.
    return db.get(NightReport, report_id, options=options, populate_existing=True,
                  with_for_update={"key_share": True})


def lock_open_reports(db: Session) -> list[int]:
    """Закрытие смены и загрузка файлов используют те же замки отчётов."""
    return list(db.scalars(select(NightReport.id).where(NightReport.status == "open")
                           .order_by(NightReport.id).with_for_update(key_share=True)))


def item_has_attachment() -> Exists:
    return select(Photo.id).where(Photo.kind == "night_item", Photo.ref_id == NightCheckItem.id).exists()


# sync_reports() — обслуживание раздела: раньше он выполнялся прямо в GET /today и
# GET /reports (на каждый тик поллинга), теперь GET-запросы
# читают базу без побочных записей, а синхронизация работает:
#   * при старте сервера — init_db() под замком startup_lock (app/main.py);
#   * задачей очереди night_sync каждые settings.night_sync_seconds — воркер модуля jobs
#     (несколько воркеров безопасны: задача берётся FOR UPDATE SKIP LOCKED).
# Внутренний троттлинг оставлен страховкой от частых РУЧНЫХ вызовов (force=True
# его пропускает — стартовый прогон, фоновые раунды и тесты).
SYNC_INTERVAL_SECONDS = 120
_last_sync: dict[str, float] = {"ts": 0.0}


def sync_reports(db: Session, *, force: bool = False) -> dict:
    """Обслуживание отчётов (старт сервера / фоновый раунд): досоздать пропущенные
    смены (сервер был выключен) и закрыть наступившие.

    Вручную переоткрытые отчёты (reopened_at) НЕ закрываются: автозакрытие для них
    выключено до следующего ручного закрытия. Повторные вызовы чаще
    SYNC_INTERVAL_SECONDS пропускаются (force=True — пропустить ограничение)."""
    import time

    now_ts = time.monotonic()
    if not force and now_ts - _last_sync["ts"] < SYNC_INTERVAL_SECONDS:
        return {"created": [], "closed": [], "skipped": True}
    created: list[str] = []
    closed: list[str] = []
    with transaction(db):
        today = current_shift_date()
        have = {d for (d,) in db.execute(select(NightReport.date).where(NightReport.date <= today))}
        # «задним числом» досоздаём максимум последних BACKFILL_DAYS смен
        d = today - dt.timedelta(days=BACKFILL_DAYS)
        while d <= today:
            if d not in have:
                r = ensure_report(db, d)
                if r is not None:
                    created.append(d.isoformat())
            d += dt.timedelta(days=1)
        now = local_now()
        candidates = db.execute(select(NightReport.id, NightReport.date)
                                .where(NightReport.status == "open", NightReport.reopened_at.is_(None))
                                .order_by(NightReport.id))
        due = [report_id for report_id, date in candidates if now >= close_deadline(date)]
        for report_id in due:
            rep = lock_report(db, report_id, with_areas=True)
            if rep is not None and rep.status == "open" and rep.reopened_at is None:
                finalize_report(rep)
                closed.append(rep.date.isoformat())
    _last_sync["ts"] = now_ts
    return {"created": created, "closed": closed}


def finalize_report(rep: NightReport, *, reason: str = "auto") -> str:
    """Закрыть отчёт: посчитать результат full/partial. Возвращает result.

    reason — причина закрытия ("auto" | "manual") для архива и DOCX-выгрузки:
    автозакрытие по дедлайну 08:00 раньше не проставляло close_reason, и выгрузка
    подписывала закрытый отчёт «Открыт · закроется 08:00»."""
    rep.status = "closed"
    rep.closed_at = local_now()
    rep.close_reason = reason
    unfinished = [s for s in rep.areas if s.status != "done"]
    if unfinished or not rep.cars_step_done:
        rep.result = "partial"
    else:
        rep.result = "full"
    return rep.result


# ─────────────────────────── сериализация ───────────────────────────

ANSWER_TITLES = {"": "не отмечено", "ok": "ОК", "bad": "Не ОК"}
SECTION_TITLES = {"free": "свободна", "taken": "в работе", "done": "закрыта"}


def item_dict(it: NightCheckItem) -> dict:
    return {
        "id": it.id, "item_id": it.item_id, "text": it.text, "sort_order": it.sort_order,
        # ответственная служба — снимком: переименование службы не меняет закрытые смены
        "service_id": it.service_id, "service_name": it.service_name or "",
        "answer": it.answer, "answer_title": ANSWER_TITLES.get(it.answer, it.answer),
        "comment": it.comment or "",
        "answered_by_name": it.answered_by_name or "",
        "answered_at": local_iso(it.answered_at, "seconds"),
    }


def progress_of(sections: list[NightAreaSection]) -> dict:
    total = len(sections)
    done = sum(1 for s in sections if s.status == "done")
    taken = sum(1 for s in sections if s.status == "taken")
    return {"total": total, "done": done, "taken": taken, "free": total - done - taken}


def section_dict(sec: NightAreaSection, *, with_items: bool = True) -> dict:
    items = sorted(sec.items, key=lambda x: (x.sort_order, x.id))
    answered = sum(1 for i in items if i.answer)
    data: dict[str, Any] = {
        "id": sec.id, "area_id": sec.area_id, "name": sec.name, "category": sec.category,
        # зона — снимком: у старых отчётов zone_name пустой, тогда группируем по категории
        "zone_id": sec.zone_id, "zone_name": sec.zone_name or sec.category or "",
        "is_cars": sec.area_id is None and sec.category == "cars",
        "status": sec.status, "status_title": SECTION_TITLES.get(sec.status, sec.status),
        "taken_by": sec.taken_by, "taken_by_name": sec.taken_by_name or "",
        "taken_at": local_iso(sec.taken_at, "seconds"),
        "closed_at": local_iso(sec.closed_at, "seconds"),
        "items_total": len(items), "items_answered": answered,
        "items_bad": sum(1 for i in items if i.answer == "bad"),
        "items_unanswered": len(items) - answered,
    }
    if with_items:
        data["items"] = [item_dict(i) for i in items]
    return data


def refresh_free_section(db: Session, area: NightArea) -> int:
    """Пересобрать чек-лист объекта в ОТКРЫТЫХ сменах, где объект ещё не взят в работу.

    Применяется после правок шаблона зоны и индивидуальных правок объекта: там, где
    батлер ещё не начал проверку (status="free"), снимок безопасно пересобрать целиком;
    вложение тоже означает, что работа началась. Начатые и закрытые области
    сохраняют прежние пункты. Возвращает число пересобранных областей.
    """
    reports = lock_open_reports(db)
    snap = effective_items(db, area)
    has_attachments = (select(NightCheckItem.id)
                       .where(NightCheckItem.section_id == NightAreaSection.id, item_has_attachment()).exists())
    touched = 0
    for sec in db.scalars(select(NightAreaSection)
                          .where(NightAreaSection.area_id == area.id,
                                 NightAreaSection.report_id.in_(reports),
                                 NightAreaSection.status == "free",
                                 ~has_attachments).execution_options(populate_existing=True)):
        sec.snapshot = copy.deepcopy(snap)
        for ni in list(sec.items):
            db.delete(ni)
        db.flush()
        for i, item in enumerate(snap):
            db.add(NightCheckItem(section_id=sec.id,
                                  item_id=item["id"] if item["src"] == "area" else None,
                                  zone_item_id=item["id"] if item["src"] == "zone" else None,
                                  text=item["text"], sort_order=(i + 1) * 10,
                                  service_id=item.get("service_id"),
                                  service_name=item.get("service_name") or ""))
        touched += 1
    return touched


def zones_progress(section_dicts: list[dict]) -> list[dict]:
    """Прогресс по зонам — считается из уже сериализованных областей отчёта (без SQL).

    Зона «Без зоны» (zone_id None) собирается для объектов, у которых зона не задана;
    шаг «Проверка электрокаров» в зоны не входит — это отдельный шаг.
    """
    order: list = []
    by: dict = {}
    for s in section_dicts:
        if s.get("is_cars"):
            continue
        zid = s.get("zone_id")
        z = by.get(zid)
        if z is None:
            z = by[zid] = {"zone_id": zid, "name": s.get("zone_name") or "Без зоны",
                           "areas_total": 0, "done": 0, "taken": 0, "free": 0,
                           "items_total": 0, "items_answered": 0, "items_bad": 0,
                           "items_unanswered": 0}
            order.append(zid)
        z["areas_total"] += 1
        status = s.get("status")
        if status in ("done", "taken", "free"):
            z[status] += 1
        z["items_total"] += s.get("items_total", 0)
        z["items_answered"] += s.get("items_answered", 0)
        z["items_bad"] += s.get("items_bad", 0)
        z["items_unanswered"] += s.get("items_unanswered", 0)
    return [by[k] for k in order]


def zone_dict(zone: NightZone, *, areas_total: int = 0, items_total: int = 0) -> dict:
    """Зона справочника (для экрана настроек и списка зон)."""
    return {"id": zone.id, "name": zone.name, "sort_order": zone.sort_order,
            "active": bool(zone.active), "areas_total": areas_total,
            "items_total": items_total,
            "created_at": local_iso(zone.created_at, "seconds")}


def duty_of(rep: NightReport) -> str:
    """Ночные батлеры смены для плейсхолдера {duty} в сообщении службам.

    Берём тех, кто реально вёл обход: закреплял области и отмечал пункты. График
    здесь не источник истины — смену мог подменить другой батлер (перехват области),
    а получателю важно, к кому идти с вопросом.
    """
    names = {s.taken_by_name for s in rep.areas if s.taken_by_name}
    for sec in rep.areas:
        for it in sec.items:
            if it.answered_by_name:
                names.add(it.answered_by_name)
    return ", ".join(sorted(names)) or "—"


def defects_of(db: Session, rep: NightReport) -> dict:
    """Недостатки смены для консолидированной отправки службам (этап 5).

    В отчёт попадают три рода позиций:
      * «Не ОК» — батлер отметил замечание (комментарий обязателен по смыслу обхода,
        но не по схеме: отправляем и без него);
      * «Не проверено» — пункт остался без ответа (включать
        в отчёт отдельным блоком);
      * «Исправлено после отправки» — пункт уже уходил службе, а потом батлер
        отметил «ОК». Из отчёта такая позиция НЕ исчезает (иначе получатель
        остался бы с неизвестно чем), но повторно ничего не отправляем и сообщение
        не отзываем.

    Отправленное помечается (dispatched_at/dispatch_id) и повторно не уходит.

    Возвращает {"items": [...], "counts": {...}}; группировку по службам делает
    app/notify/recipients.py — домен не знает про транспорт.
    """
    sections = [s for s in sorted(rep.areas, key=lambda x: (x.sort_order, x.id))
                if not (s.area_id is None and s.category == "cars")]
    rows: list[NightCheckItem] = []
    for sec in sections:
        rows.extend(sorted(sec.items, key=lambda x: (x.sort_order, x.id)))
    media = photos_of(db, "night_item", [r.id for r in rows]) or {}

    items: list[dict] = []
    for ni in rows:
        unchecked = not ni.answer
        dispatched = bool(ni.dispatched_at)
        if ni.answer != "bad" and not unchecked and not dispatched:
            continue
        fixed_after = bool(dispatched and ni.answer == "ok")
        kind = "bad" if ni.answer == "bad" else ("unchecked" if unchecked else "fixed")
        items.append({
            "id": ni.id,
            "kind": kind,
            "kind_title": {"bad": "Не ОК", "unchecked": "Не проверено",
                           "fixed": "Исправлено после отправки"}[kind],
            "section_id": ni.section_id,
            "area_id": ni.section.area_id if ni.section else None,
            "area": ni.section.name if ni.section else "",
            "zone": (ni.section.zone_name or ni.section.category or "") if ni.section else "",
            "text": ni.text,
            "comment": ni.comment or "",
            "service_id": ni.service_id,
            "service_name": ni.service_name or "",
            "answered_by_name": ni.answered_by_name or "",
            "answered_at": local_iso(ni.answered_at, "seconds"),
            "media": media.get(ni.id, []),
            "dispatched": dispatched,
            "dispatched_at": local_iso(ni.dispatched_at, "seconds"),
            "dispatch_id": ni.dispatch_id,
            "fixed_after_dispatch": fixed_after,
            # отправляем только то, что ещё не уходило и не исправлено после отправки
            "sendable": not dispatched and not fixed_after,
        })
    return {
        "items": items,
        "counts": {
            "total": len(items),
            "bad": sum(1 for i in items if i["kind"] == "bad"),
            "unchecked": sum(1 for i in items if i["kind"] == "unchecked"),
            "fixed_after_dispatch": sum(1 for i in items if i["kind"] == "fixed"),
            "sendable": sum(1 for i in items if i["sendable"]),
            "dispatched": sum(1 for i in items if i["dispatched"]),
            "without_service": sum(1 for i in items if i["sendable"] and not i["service_id"]),
        },
    }


def car_checks_of(db: Session, rep: NightReport) -> tuple[list[dict], list[dict]]:
    """Снимок обхода электрокаров за смену + перехваты (нужны и API, и выгрузке DOCX)."""
    out = []
    checks = car_store(db).report_checks(rep.id)
    pmap = photos_of(db, "car_check", [check.id for check, _ in checks])
    for c, last_taken_at in checks:
        taken_after = bool(c.car_id and last_taken_at and c.checked_at and last_taken_at > c.checked_at)
        out.append({
            "id": c.id, "car_id": c.car_id, "car_number": c.car_number,
            "checker_name": c.checker_name or "",
            "checked_at": local_iso(c.checked_at, "seconds"),
            "found": bool(c.found), "location": c.location or "",
            "found_location": c.found_location or "", "moved": bool(c.moved),
            "canopy": bool(c.canopy), "charge": c.charge or "", "on_charge": bool(c.on_charge),
            "condition": c.condition or "ok", "trash": bool(c.trash), "clean": bool(c.clean),
            "comment": c.comment or "", "taken_after_check": taken_after,
            "photos": pmap.get(c.id, []),
        })
    interceptions = []
    sections_by_id = {s.id: s for s in rep.areas}
    for x in db.scalars(select(NightInterception).where(NightInterception.report_id == rep.id)
                       .order_by(NightInterception.ts, NightInterception.id)):
        sec = sections_by_id.get(x.section_id)
        interceptions.append({
            "id": x.id,
            "ts": local_iso(x.ts, "seconds"),
            "area_name": sec.name if sec else f"область #{x.section_id}",
            "from_user_name": x.from_user_name or "", "to_user_name": x.to_user_name or "",
        })
    return out, interceptions


def report_dict(rep: NightReport, *, with_items: bool = True, db=None) -> dict:
    sections = sorted(rep.areas, key=lambda s: (s.sort_order, s.id))
    prog = progress_of(sections)
    data: dict[str, Any] = {
        "id": rep.id, "date": rep.date.isoformat(), "shift_label": rep.shift_label,
        "status": rep.status, "result": rep.result,
        "result_title": {"full": "полный", "partial": "неполный"}.get(rep.result, "—"),
        "closed_at": local_iso(rep.closed_at, "seconds"),
        "close_reason": rep.close_reason,
        # переоткрыт вручную → автозакрытие выключено (интерфейс и DOCX это показывают)
        "reopened_at": local_iso(rep.reopened_at, "seconds"),
        "deadline": local_iso(close_deadline(rep.date)),
        "readonly": rep.status == "closed",
        "cars_step_done": rep.cars_step_done,
        "progress": prog,
        "areas": [section_dict(s, with_items=with_items) for s in sections],
    }
    data["zones"] = zones_progress(data["areas"])
    if db is not None:
        data["car_checks"], data["interceptions"] = car_checks_of(db, rep)
    return data


def photo_delete_blocker(db: Session, photo) -> str | None:
    """Фото закрытого ночного отчёта не удаляется: ошибочное —
    сначала переоткрыть отчёт; фото закрытой области — сначала взять её в работу.
    None — удалять можно (core/media.delete_photo)."""
    report_id = None
    sec = None
    if photo.kind == "night_item":
        item = db.get(NightCheckItem, photo.ref_id)
        sec = db.get(NightAreaSection, item.section_id) if item else None
        report_id = sec.report_id if sec else None
    elif photo.kind == "car_check":
        check = car_store(db).check_by_id(photo.ref_id)
        report_id = check.report_id if check else None
    rep = lock_report(db, report_id) if report_id is not None else None
    if sec is not None:
        sec = db.get(NightAreaSection, sec.id, populate_existing=True)
        if sec is not None and sec.status == "done":
            return f"Область «{sec.name}» закрыта — переоткройте её, чтобы удалить фото"
    if rep is not None and rep.status == "closed":
        return f"Отчёт за {rep.date:%d.%m.%Y} закрыт — переоткройте его, чтобы удалить фото"
    return None
