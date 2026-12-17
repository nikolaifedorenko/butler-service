"""Ход ночной смены: отчёт, объекты обхода, отметки пунктов, обход каров, закрытие смены.

Смену ведут батлеры: объект берут в работу, отмечают пункты и закрывают. Объект ведёт один
человек; другой может его перехватить — после подтверждения, с записью перехвата. Закрытый
объект и закрытая смена — только для чтения, пока их не переоткроют. Каждая операция — одна
транзакция вместе с записью аудита.
"""
from __future__ import annotations

import datetime as dt
from collections.abc import Sequence

from app.core.errors import ConfirmationRequired, Conflict, Forbidden, NotFound, Rejected, Validation
from app.core.media_types import UploadRef
from app.core.operation import Commit, atomic
from app.core.principal import Principal
from app.core.time import local_now, to_local
from app.modules.cars.application.cars import CarOpError, check_car_night, finish_cars_step, night_cars_state
from app.modules.exchange.application.documents import docx_to_pdf
from app.modules.notify.application.dispatch import dispatch_dict, journal_of

from ..domain.shift import initial_start_date, reopen
from ..ports.reports import CheckItem, Report, ReportExport, ReportSection
from .night import (
    apply_outcome,
    car_store,
    current_shift_date,
    defects_of,
    finalize_report,
    lock_report,
    report_dict,
    report_store,
    section_dict,
    shift_start,
)
from .night_export import render_night_report_docx

# ─────────────────────────── общие проверки ───────────────────────────

def actor_name(principal: Principal) -> str:
    """Кто ведёт обход — для отчёта; вход «как сотрудник» помечается тем, кто вошёл на самом деле."""
    name = principal.employee.display_name if principal.employee is not None else principal.user.username
    return f"{principal.user.username} → как {name}" if principal.impersonated else name


def get_report(db: Commit, report_id: int, *, for_write: bool = False,
               with_areas: bool = False) -> Report:
    if for_write:
        rep = lock_report(db, report_id, with_areas=with_areas)
    else:
        rep = report_store(db).by_id(report_id, with_areas=with_areas)
    if rep is None:
        raise NotFound("Отчёт не найден")
    return rep


def _open_report(db: Commit, report_id: int) -> Report:
    rep = get_report(db, report_id, for_write=True)
    if rep.status == "closed":
        raise Conflict(f"Смена {rep.date.strftime('%d.%m.%Y')} закрыта — правки недоступны")
    return rep


def _open_section(db: Commit, section_id: int) -> ReportSection:
    """Проверить состояние объекта только после взятия замка смены."""
    report_id = report_store(db).section_report_id(section_id)
    if report_id is None:
        raise NotFound("Область не найдена")
    _open_report(db, report_id)
    sec = report_store(db).section(section_id, refresh=True, with_items=True)
    if sec is None:
        raise NotFound("Область не найдена")
    return sec


def _item_for_marks(db: Commit, item_id: int) -> tuple[CheckItem, ReportSection]:
    """Пункт, который можно менять: смена открыта и объект не закрыт."""
    section_id = report_store(db).item_section_id(item_id)
    if section_id is None:
        raise NotFound("Пункт не найден")
    sec = _open_section(db, section_id)
    item = next((row for row in sec.items if row.id == item_id), None)
    if item is None:
        raise NotFound("Пункт не найден")
    if sec.status == "done":
        when = f" в {to_local(sec.closed_at):%H:%M}" if sec.closed_at else ""
        raise Conflict(f"Область «{sec.name}» закрыта{when} — чтобы изменить отметки, переоткройте её")
    return item, sec


def _cars_section(db: Commit, report_id: int) -> ReportSection:
    sec = report_store(db).cars_section(report_id)
    if sec is None:
        raise NotFound("Шаг «Проверка электрокаров» не найден в отчёте")
    return sec


def _take(sec: ReportSection, principal: Principal) -> None:
    sec.status = "taken"
    sec.taken_by = principal.user.id
    sec.taken_by_name = actor_name(principal)
    sec.taken_at = local_now()


# ─────────────────────────── чтение ───────────────────────────

def report_payload(db: Commit, rep: Report) -> dict:
    """Отчёт для экрана хода смены: объекты с пунктами и фото, обход каров, перехваты."""
    data = report_dict(rep, db=db)
    item_ids = [i["id"] for s in data["areas"] for i in s.get("items", [])]
    photos = report_store(db).photos("night_item", item_ids) if item_ids else {}
    for sec in data["areas"]:
        for item in sec.get("items", []):
            item["photos"] = photos.get(item["id"], [])
    return data


def _check_start_date_access(principal: Principal) -> None:
    if "night.start_date" not in principal.gate_permissions:
        raise Forbidden("Дату начала ночных отчётов может менять только администратор")


def _effective_start_date(db: Commit) -> dt.date:
    store = report_store(db)
    return store.start_date() or initial_start_date(local_now(), store.earliest_date())


def read_start_date(db: Commit, principal: Principal) -> dt.date:
    _check_start_date_access(principal)
    return _effective_start_date(db)


@atomic(report_store)
def change_start_date(db: Commit, principal: Principal, day: dt.date, *, expected: dt.date | None = None) -> dt.date:
    _check_start_date_access(principal)
    store = report_store(db)
    store.lock_schedule()
    old = _effective_start_date(db)
    if expected is not None and old != expected:
        raise Conflict("Дата начала уже изменилась. Проверьте её и повторите сохранение.")
    store.save_start_date(day)
    store.audit(principal, "night_start_date_update", "night_start_date",
                {"old": old.isoformat(), "new": day.isoformat()})
    return day


def current_report(db: Commit) -> dict:
    """Отчёт текущей ночной смены. Чтение без записи: отчёт создаёт и закрывает фоновая
    синхронизация. Пока отчёта нет — пояснение, почему."""
    shift_d = current_shift_date()
    rep = report_store(db).by_date(shift_d, with_areas=True)
    if rep is not None:
        return {"available": True, "report": report_payload(db, rep)}
    first = _effective_start_date(db)
    if shift_d < first:
        note = f"Первая ночная смена начнётся {first:%d.%m.%Y} в 20:00."
    elif local_now() < shift_start(shift_d):
        note = (f"Ночная смена {shift_d.strftime('%d.%m.%Y')} ещё не началась — "
                f"отчёт появится в 20:00. Прошлые смены — в «Архиве».")
    else:
        note = (f"Ночная смена {shift_d.strftime('%d.%m.%Y')} началась — отчёт создаётся; "
                f"обновите страницу через минуту. Прошлые смены — в «Архиве».")
    return {"available": False, "shift_date": shift_d.isoformat(), "note": note}


def list_reports(db: Commit, limit: int = 60) -> list[dict]:
    """Архив отчётов с итогами, новые первыми; пункты объектов в список не входят."""
    reports = report_store(db).archive(max(1, min(limit, 365)))
    return [report_dict(rep, with_items=False) for rep in reports]


def report(db: Commit, report_id: int) -> dict:
    return report_payload(db, get_report(db, report_id, with_areas=True))


def cars_state(db: Commit, report_id: int) -> dict:
    """Обход электрокаров за смену: кары и отметки."""
    return night_cars_state(car_store(db), get_report(db, report_id))


# ─────────────────────────── объекты обхода ───────────────────────────

@atomic(report_store)
def take_section(db: Commit, principal: Principal, section_id: int, *, ack: bool = False) -> dict:
    """Взять объект в работу. Объект, который ведёт другой, перехватывается после
    подтверждения (``ack``). Закрытый объект переоткрывает тот, кто его закрыл, или
    сотрудник с правом night.reopen_any."""
    sec = _open_section(db, section_id)
    me = principal.user.id
    if sec.status == "taken" and sec.taken_by == me:
        return {"section": section_dict(sec), "warning": None, "already": True}
    warning = None
    if sec.status == "taken" and sec.taken_by and sec.taken_by != me:
        if not ack:
            raise ConfirmationRequired(
                f"Эту область уже проверяет {sec.taken_by_name} (с {to_local(sec.taken_at):%H:%M}). "
                f"Продолжить? Отметка перейдёт вам.", interception=True)
        report_store(db).intercept(sec, me, actor_name(principal))
        warning = f"Вы перехватили область у {sec.taken_by_name}"
    if sec.status == "done":
        if me != sec.closed_by and not report_store(db).may_reopen_any(principal):
            raise Conflict(f"Область закрыта в {to_local(sec.closed_at):%H:%M} — переоткрыть может "
                           f"тот, кто её закрыл, или супервайзер")
        sec.closed_at = None
        warning = "Область переоткрыта"
    _take(sec, principal)
    report_store(db).audit(principal, "night_section_take", f"section:{sec.id}",
          {"area": sec.name, "intercepted": bool(warning and "перехват" in warning)})
    return {"section": section_dict(sec), "warning": warning, "already": False}


@atomic(report_store)
def close_section(db: Commit, principal: Principal, section_id: int, *, force_unanswered: bool = False) -> dict:
    """Завершить проверку объекта. С неотмеченными пунктами — только после подтверждения
    (``force_unanswered``): они останутся «не отмечено»."""
    sec = _open_section(db, section_id)
    unanswered = len([i for i in sec.items if not i.answer])
    if unanswered and not force_unanswered:
        raise ConfirmationRequired(
            f"Не отмечено пунктов: {unanswered}. Они останутся как «не отмечено». Закрыть всё равно?",
            unanswered=unanswered)
    sec.status = "done"
    sec.closed_at = local_now()
    sec.closed_by = principal.user.id
    report_store(db).audit(principal, "night_section_close", f"section:{sec.id}", {"area": sec.name, "unanswered": unanswered})
    return section_dict(sec)


@atomic(report_store)
def reopen_section(db: Commit, principal: Principal, section_id: int) -> dict:
    sec = _open_section(db, section_id)
    sec.status = "taken"
    sec.closed_at = None
    report_store(db).audit(principal, "night_section_reopen", f"section:{section_id}")
    return section_dict(sec)


# ─────────────────────────── пункты ───────────────────────────

@atomic(report_store)
def answer_item(db: Commit, principal: Principal, item_id: int, answer: str, comment: str = "") -> dict:
    """Отметить пункт: ``ok``, ``bad`` или пусто (снять отметку). Действует последняя отметка.
    Отметка в свободном объекте берёт его в работу."""
    item, sec = _item_for_marks(db, item_id)
    if answer not in ("ok", "bad", ""):
        raise Rejected("Неизвестный ответ")
    item.answer = answer
    item.comment = comment[:2000]
    item.answered_by = principal.user.id
    item.answered_by_name = actor_name(principal)
    item.answered_at = local_now()
    if sec.status == "free":
        _take(sec, principal)
    report_store(db).audit(principal, "night_item_answer", f"item:{item_id}", {"answer": item.answer, "section_id": sec.id})
    return {"id": item.id, "answer": item.answer, "comment": item.comment}


@atomic(report_store)
def add_item_photo(db: Commit, principal: Principal, item_id: int, ref: UploadRef) -> dict:
    """Приложить к пункту фото или видео; файл уже лежит во временном каталоге."""
    item, _ = _item_for_marks(db, item_id)
    try:
        photo_id, media_type = report_store(db).save_item_photo(item.id, ref, principal.user.id, actor_name(principal))
    except ValueError as exc:                    # файл — не изображение и не видео
        raise Rejected(str(exc)) from exc
    return {"id": photo_id, "url": f"/api/photos/{photo_id}/file", "media_type": media_type or "photo"}


# ─────────────────────────── обход электрокаров ───────────────────────────

@atomic(report_store)
def check_car(db: Commit, principal: Principal, report_id: int, car_id: int, *, found: bool,
              found_location: str, moved: bool, location: str, canopy: bool, charge: str, on_charge: bool,
              condition: str, trash: bool, clean: bool, comment: str, photo_refs: Sequence[UploadRef]) -> dict:
    """Отметить кар в обходе; действует последняя отметка. ``found_location`` — где кар найден,
    ``location`` — куда переставлен (``moved``). Отметка обновляет карточку кара; «не ОК» и
    «не найден» идут в замечания. Первая отметка берёт шаг обхода каров в работу."""
    rep = _open_report(db, report_id)
    store = car_store(db)
    car = store.lock_car(car_id)
    if car is None:
        raise NotFound("Кар не найден")
    sec = _cars_section(db, rep.id)
    try:
        result = check_car_night(store, rep, car, principal, found=found, found_location=found_location,
                                 moved=moved, location=location, canopy=canopy, charge=charge,
                                 on_charge=on_charge, condition=condition, trash=trash, clean=clean,
                                 comment=comment, photo_refs=photo_refs)
    except CarOpError as exc:
        raise Conflict(str(exc)) from exc
    except ValueError as exc:                    # файл — не изображение и не видео
        raise Rejected(str(exc)) from exc
    if sec.status == "free":
        _take(sec, principal)
    return result


@atomic(report_store)
def finish_cars(db: Commit, principal: Principal, report_id: int, *, ack: bool = False) -> dict:
    """Завершить шаг «Проверка электрокаров». С непроверенными карами — только после
    подтверждения (``ack``)."""
    rep = _open_report(db, report_id)
    store = car_store(db)
    state = night_cars_state(store, rep)
    if state["unchecked"] > 0 and not ack:
        raise ConfirmationRequired(f"Не проверено каров: {state['unchecked']}. Завершить шаг всё равно?",
                                   interception=False)
    try:
        result = finish_cars_step(store, rep, principal)
    except CarOpError as exc:
        raise Conflict(str(exc)) from exc
    sec = _cars_section(db, rep.id)
    if sec.status != "done":
        sec.status = "done"
        sec.closed_at = local_now()
        sec.closed_by = principal.user.id
    report_store(db).audit(principal, "night_cars_finish", f"report:{rep.id}",
          {"checked": state["checked"], "unchecked": state["unchecked"]})
    return result


# ─────────────────────────── закрытие смены ───────────────────────────

@atomic(report_store)
def close_report(db: Commit, principal: Principal, report_id: int, *, force: bool = False) -> dict:
    """Закрыть смену вручную. Незакрытые объекты или незавершённый обход каров — только
    после подтверждения (``force``): итог смены будет «неполный»."""
    rep = get_report(db, report_id, for_write=True, with_areas=True)
    finalize_report(rep, reason="manual", force=force)
    report_store(db).audit(principal, "night_report_close", f"report:{rep.id}", {"result": rep.result})
    return report_payload(db, rep)


@atomic(report_store)
def reopen_report(db: Commit, principal: Principal, report_id: int) -> dict:
    """Переоткрыть закрытую смену для правок. Автозакрытие для неё выключается: повторно её
    закрывают вручную."""
    rep = get_report(db, report_id, for_write=True, with_areas=True)
    apply_outcome(rep, reopen(rep.status, local_now()))
    report_store(db).audit(principal, "night_report_reopen", f"report:{rep.id}", {})
    return report_payload(db, rep)


# ─────────────────────────── выгрузка ───────────────────────────

def export_source(db: Commit) -> ReportExport:
    """Экспорт использует те же данные о карах и перехватах, что и экран смены."""
    return ReportExport(
        reader=report_store(db),
        describe=lambda rep: report_dict(rep, db=db),
        defects=lambda rep: defects_of(db, rep),
        journal=lambda rid: [dispatch_dict(d) for d in journal_of(db, "night", rid, limit=200)],
    )


def _docx(db: Commit, rep: Report) -> bytes:
    source = export_source(db)
    company = source.reader.company()
    photos = source.reader.photos("night_item", [i.id for s in rep.areas for i in s.items])
    return render_night_report_docx(source, rep.id, company=company, photos_map=photos)


def export_docx(db: Commit, report_id: int) -> tuple[bytes, str]:
    """Отчёт смены в DOCX: содержимое и имя файла."""
    rep = get_report(db, report_id)
    return _docx(db, rep), f"night-{rep.date.isoformat()}.docx"


def export_pdf(db: Commit, report_id: int) -> tuple[bytes, str]:
    """Отчёт смены в PDF: содержимое и имя файла."""
    rep = get_report(db, report_id)
    name = f"night-{rep.date.isoformat()}.pdf"
    pdf, error = docx_to_pdf(_docx(db, rep), filename=name)
    if pdf is None:
        raise Validation(error or "PDF недоступен на этом сервере")
    return pdf, name
