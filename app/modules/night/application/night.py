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

import datetime as dt
from collections.abc import Callable
from typing import Any

from app.core.operation import Commit, atomic
from app.core.time import TZ, local_iso, local_now, to_local
from app.modules.cars.ports.store import CarStore

from ..domain import shift
from ..domain.shift import SHIFT_END as SHIFT_END
from ..ports.dictionaries import DictionaryStore
from ..ports.reports import AreaSnapshot, CheckItem, NewItem, NewSection, Report, ReportSection, ReportStore
from .dictionaries import effective_items

_report_store: Callable[[Commit], ReportStore]


def set_report_store(factory: Callable[[Commit], ReportStore]) -> None:
    global _report_store
    _report_store = factory


def report_store(db: Commit) -> ReportStore:
    return _report_store(db)


_dictionary_store: Callable[[Commit], DictionaryStore]


def set_dictionary_store(factory: Callable[[Commit], DictionaryStore]) -> None:
    global _dictionary_store
    _dictionary_store = factory


_car_store: Callable[[Commit], CarStore]


def set_car_store(factory: Callable[[Commit], CarStore]) -> None:
    global _car_store
    _car_store = factory


def car_store(db: Commit) -> CarStore:
    """Без открытия второй сессии — замки отчёта действуют до завершения всей операции."""
    return _car_store(db)


SHIFT_START = dt.time(20, 0)   # начало ночной смены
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
    return shift.close_deadline(shift_d, TZ)


@atomic(report_store)
def ensure_report(db: Commit, shift_d: dt.date, *, cars_step: bool = True) -> Report | None:
    """Создать отчёт за смену, если его ещё нет (идемпотентно).

    Снимок областей: активные области справочника + их активные пункты.
    Отчёт за текущую (ещё не начавшуюся) смену создаётся только начиная с 20:00,
    чтобы батлеры не видели «будущий» отчёт днём.
    """
    store = report_store(db)
    report = store.by_date(shift_d)
    if report:
        return report
    # Будущую смену раньше её начала не создаём. Сравниваем именно с моментом старта
    # смены (20:00 даты shift_d), а не с «сегодняшней» датой: иначе смена, идущая
    # сейчас (например 02:00 ночи), осталась бы без отчёта при старте сервера
    # после 20:00 — ночная бригада видела бы пустой раздел до самого закрытия.
    if local_now() < shift_start(shift_d):
        return None

    report = store.add_report(shift_d)
    store.flush()

    order = 10
    dictionaries = _dictionary_store(db)
    areas = list(dictionaries.areas(active_only=True))
    zones = {z.id: z.name for z in dictionaries.zones()}
    for area in areas:
        # чек-лист объекта = шаблон зоны + свои пункты − отключённые (снимком в отчёт)
        snap = effective_items(dictionaries, area)
        section = store.add_section(AreaSnapshot(
            report_id=report.id, area_id=area.id, name=area.name, category=area.category,
            zone_id=area.zone_id, zone_name=zones.get(area.zone_id or 0, area.category or ""),
            snapshot=snap, sort_order=order))
        store.flush()
        for i, s in enumerate(snap):
            store.add_item(NewItem(
                section_id=section.id, item_id=s["id"] if s["src"] == "area" else None,
                zone_item_id=s["id"] if s["src"] == "zone" else None,
                text=s["text"], sort_order=(i + 1) * 10,
                service_id=s.get("service_id"), service_name=s.get("service_name") or ""))
        order += 10

    if cars_step:
        store.add_section(NewSection(
            report_id=report.id, area_id=None, name=CAR_AREA_NAME,
            category="cars", snapshot=[], sort_order=order))
    return report


def lock_report(db: Commit, report_id: int, *, with_areas: bool = False) -> Report | None:
    """Взять общий замок операций смены до commit и перечитать состояние отчёта."""
    return report_store(db).lock_report(report_id, with_areas=with_areas)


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


def sync_reports(db: Commit, *, force: bool = False) -> dict:
    """Обслуживание отчётов (старт сервера / фоновый раунд): досоздать пропущенные
    смены с даты начала учёта в пределах окна восстановления. При первом
    запуске сохранить дату, даже если смена ещё не началась. Автозакрытие
    проверяет все открытые смены независимо от даты начала учёта.

    Вручную переоткрытые отчёты (reopened_at) НЕ закрываются: автозакрытие для них
    выключено до следующего ручного закрытия. Повторные вызовы чаще
    SYNC_INTERVAL_SECONDS пропускаются (force=True — пропустить ограничение)."""
    import time

    now_ts = time.monotonic()
    if not force and now_ts - _last_sync["ts"] < SYNC_INTERVAL_SECONDS:
        return {"created": [], "closed": [], "skipped": True}
    created: list[str] = []
    closed: list[str] = []
    store = report_store(db)
    with store.transaction():
        store.lock_schedule()
        local = local_now()
        start_date = store.start_date()
        if start_date is None:
            start_date = shift.initial_start_date(local, store.earliest_date())
            store.save_start_date(start_date)
        today = current_shift_date(local)
        have = store.dates_through(today)
        d = max(start_date, today - dt.timedelta(days=BACKFILL_DAYS))
        while d <= today:
            if d not in have:
                r = ensure_report(db, d)
                if r is not None:
                    created.append(d.isoformat())
            d += dt.timedelta(days=1)
        now = local_now()
        candidates = store.auto_close_candidates()
        due = [report_id for report_id, date in candidates if shift.due(date, now)]
        for report_id in due:
            rep = lock_report(db, report_id, with_areas=True)
            if rep is not None and shift.auto_closable(rep.status, rep.reopened_at):
                finalize_report(rep)
                closed.append(rep.date.isoformat())
    _last_sync["ts"] = now_ts
    return {"created": created, "closed": closed}


def apply_outcome(rep: Report, outcome: shift.Outcome) -> None:
    rep.status = outcome.status
    rep.result = outcome.result
    rep.closed_at = outcome.closed_at
    rep.close_reason = outcome.close_reason
    rep.reopened_at = outcome.reopened_at


def finalize_report(rep: Report, *, reason: str = "auto", force: bool = False) -> str:
    """Сохранить итог в заблокированной записи в текущей транзакции."""
    outcome = shift.close(rep.status, (s.status for s in rep.areas), rep.cars_step_done, local_now(),
                          reason=reason, force=force, reopened_at=rep.reopened_at)
    apply_outcome(rep, outcome)
    return outcome.result


# ─────────────────────────── сериализация ───────────────────────────

ANSWER_TITLES = {"": "не отмечено", "ok": "ОК", "bad": "Не ОК"}
SECTION_TITLES = {"free": "свободна", "taken": "в работе", "done": "закрыта"}


def item_dict(it: CheckItem) -> dict:
    return {
        "id": it.id, "item_id": it.item_id, "text": it.text, "sort_order": it.sort_order,
        # ответственная служба — снимком: переименование службы не меняет закрытые смены
        "service_id": it.service_id, "service_name": it.service_name or "",
        "answer": it.answer, "answer_title": ANSWER_TITLES.get(it.answer, it.answer),
        "comment": it.comment or "",
        "answered_by_name": it.answered_by_name or "",
        "answered_at": local_iso(it.answered_at, "seconds"),
    }


def progress_of(sections: list[ReportSection]) -> dict:
    total = len(sections)
    done = sum(1 for s in sections if s.status == "done")
    taken = sum(1 for s in sections if s.status == "taken")
    return {"total": total, "done": done, "taken": taken, "free": total - done - taken}


def section_dict(sec: ReportSection, *, with_items: bool = True) -> dict:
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


def duty_of(rep: Report) -> str:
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


def defects_of(db: Commit, rep: Report) -> dict:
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
    rows: list[CheckItem] = []
    for sec in sections:
        rows.extend(sorted(sec.items, key=lambda x: (x.sort_order, x.id)))
    media = report_store(db).photos("night_item", [r.id for r in rows]) or {}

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


def car_checks_of(db: Commit, rep: Report) -> tuple[list[dict], list[dict]]:
    """Снимок обхода электрокаров за смену + перехваты (нужны и API, и выгрузке DOCX)."""
    out = []
    checks = car_store(db).report_checks(rep.id)
    pmap = report_store(db).photos("car_check", [check.id for check, _ in checks])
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
    for x in report_store(db).interceptions(rep.id):
        sec = sections_by_id.get(x.section_id)
        interceptions.append({
            "id": x.id,
            "ts": local_iso(x.ts, "seconds"),
            "area_name": sec.name if sec else f"область #{x.section_id}",
            "from_user_name": x.from_user_name or "", "to_user_name": x.to_user_name or "",
        })
    return out, interceptions


def report_dict(rep: Report, *, with_items: bool = True, db: Commit | None = None) -> dict:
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


def photo_delete_blocker(db: Commit, photo) -> str | None:
    """Фото закрытого ночного отчёта не удаляется: ошибочное —
    сначала переоткрыть отчёт; фото закрытой области — сначала взять её в работу.
    None — удалять можно (core/media.delete_photo)."""
    report_id = None
    sec = None
    if photo.kind == "night_item":
        item = report_store(db).item(photo.ref_id)
        sec = report_store(db).section(item.section_id) if item else None
        report_id = sec.report_id if sec else None
    elif photo.kind == "car_check":
        check = car_store(db).check_by_id(photo.ref_id)
        report_id = check.report_id if check else None
    rep = lock_report(db, report_id) if report_id is not None else None
    if sec is not None:
        sec = report_store(db).section(sec.id, refresh=True)
        if sec is not None and sec.status == "done":
            return f"Область «{sec.name}» закрыта — переоткройте её, чтобы удалить фото"
    if rep is not None and rep.status == "closed":
        return f"Отчёт за {rep.date:%d.%m.%Y} закрыт — переоткройте его, чтобы удалить фото"
    return None
