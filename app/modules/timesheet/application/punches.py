"""Отметки прихода и ухода: кнопки сотрудника, журнал посещений, статус «я на смене».

Экран отметок НЕ запускает тяжёлый конвейер (16.1 п.2): план на сегодня — из Графика
(schedule_shifts, порождён из Табеля), ожидаемые подинтервалы — доменными функциями
Графика, «на работе с …» — по последней отметке; банк — последний закрытый период из
хранилища (чтение без домена, RUL-CLOSED-PERIOD-IMMUTABLE). Точные часы, переработки и
недостача «сегодня» — только во вкладке «Управленческий табель».

Ввод отметок гарантирует чередование «пришёл»/«ушёл» на точке входа (первая линия
контроля последовательности, 7.4 п.4): повторный «пришёл» отклоняется, «ушёл» без
открытой смены — только корректировкой менеджера."""
from __future__ import annotations

import datetime as dt
import threading
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass

from pydantic import BaseModel

from app.core.errors import Conflict, Forbidden, NotFound, Validation
from app.core.operation import OperationStore
from app.core.principal import Principal
from app.core.time import from_local, local_date, local_iso, local_midnight, local_now, to_local
from app.modules.people.application import employed_on, ensure_periods, periods_of
from app.modules.people.ports.employment import EmploymentStore, Worker

from ..ports.calculations import PlanReader, PunchReaders
from ..ports.engine import EnginePorts
from ..ports.mark_store import MarkStore
from ..ports.records import (
    Punch,
)
from ..ports.settings import SettingsPort
from . import timesheet_edit
from .engine_common import last_closed_bank
from .months import month_period
from .punch_plan import plan_for_date as _plan_for_date

# Grace-период опоздания. Окно поиска открытой сессии больше не нужно:
# открытая сессия ищется по всей истории — как на доске
# (смены длительностью сутки и более — норма, см. ADR-0009)

@dataclass(frozen=True)
class PunchPorts:
    marks: MarkStore
    employment: Callable[[], EmploymentStore]
    settings: SettingsPort
    engine: Callable[[Principal], EnginePorts]
    code_rows: Callable[[dt.date], dict[str, dict]]
    has_perm: Callable[[Principal, str], bool]
    permissions: Callable[[Principal], set[str]]
    operation: OperationStore


GRACE_MINUTES = 5


def load_rules(deps: PunchPorts) -> dict:
    """Лимит опоздания для подсветки на экранах — из настроек движка (CFG-LIMITS)."""
    today = local_date()
    try:
        st = deps.settings.load(month_period(today.year, today.month))
        return {"grace_minutes": st.late_limit_minutes}
    except Exception:  # noqa: BLE001 — экран отметок не должен падать из-за настроек
        return {"grace_minutes": GRACE_MINUTES}


# как у ячейки Табеля (tabel_screen): правка последнего закрытого периода видна через пересчёт
RECALC_WARNING = "Период закрыт — изменения попадут в результат только через пересчёт"

# повторное нажатие той же кнопки в этот промежуток — дубль (двойной тап, повтор запроса)
DUPLICATE_WINDOW = dt.timedelta(seconds=60)
# сериализация отметок одного сотрудника внутри процесса: два одновременных запроса
# не должны оба увидеть «смена не открыта» и записать два IN
_emp_locks: dict[int, threading.Lock] = defaultdict(threading.Lock)
_emp_locks_guard = threading.Lock()


def _lock_for(emp_id: int) -> threading.Lock:
    with _emp_locks_guard:
        return _emp_locks[emp_id]


class PunchIn(BaseModel):
    kind: str = "auto"        # in | out | auto
    note: str = ""
    employee_id: int | None = None  # только для менеджера (ручная отметка за сотрудника)
    ts: str | None = None           # только для менеджера: отметка задним числом (ISO, локальное время)


class BackfillSessionIn(BaseModel):
    employee_id: int
    ts: str
    end_ts: str
    note: str = ""


def _employed_on(deps: PunchPorts, emp: Worker, date: dt.date) -> bool:
    """Работал ли сотрудник в компании в эту дату (приём → увольнение → повторный приём)."""
    store = deps.employment()
    periods = periods_of(store, emp.id) or ensure_periods(store, emp)
    return employed_on(periods, date)


def _resolve_employee(principal: Principal, employee_id: int | None, deps: PunchPorts) -> Worker:
    # отметка за другого — по ключу punches.punch_for_others (бывш. is_manager, §5.2);
    # без права — 403, а не молча своя отметка
    if employee_id and employee_id != (principal.employee.id if principal.employee else None):
        if not deps.has_perm(principal, "punches.punch_for_others"):
            raise Forbidden("Недостаточно прав: отметка за другого сотрудника")
        emp = deps.marks.employee(employee_id)
        if not emp:
            raise NotFound("Сотрудник не найден")
        return emp
    if principal.employee:
        return principal.employee
    raise Forbidden("К вашей учётной записи не привязан сотрудник")


def _open_session(deps: PunchPorts, emp_id: int) -> Punch | None:
    """Открытая сессия = последняя по времени (ts, id) отметка является «пришёл».

    Окно — вся история, ровно как на доске «кто на работе» (last_marks):
    сотрудник может легально быть на смене сутки и более (ADR-0009). Прежнее окно «план − 4 ч» обрезало длинные сессии:
    личный экран предлагал «Пришёл» при фактически открытой сессии, а расчёт
    всё равно склеивал сессии (sanitize адаптера отбрасывает повторный IN) —
    окно не защищало расчёт, а лишь разводило экраны.
    """
    last = deps.marks.latest(emp_id)

    return last if last is not None and last.kind == "IN" else None


def _backfill_kind(deps: PunchPorts, emp_id: int, ts: dt.datetime, kind: str,
                   closing_at: dt.datetime | None) -> str:
    """Проверить обе границы вставки, уже под блокировкой сотрудника."""
    store = deps.marks
    following = store.following(emp_id, ts)

    if following is not None and following.ts == ts.astimezone(dt.UTC):
        raise Conflict(f"На {ts:%d.%m %H:%M} уже есть отметка. Проверьте её в журнале.")

    previous = store.previous(emp_id, ts)
    on_shift = previous is not None and previous.kind == "IN"
    if kind == "auto":
        kind = "OUT" if on_shift else "IN"
    if previous is not None and previous.kind == kind:
        earlier = to_local(previous.ts)
        if kind == "IN":
            raise Conflict(
                f"На {ts:%d.%m %H:%M} сотрудник уже на смене с {earlier:%d.%m %H:%M}. "
                "Если смена прерывалась, сначала отметьте уход.")
        raise Conflict(f"Предыдущий уход уже отмечен {earlier:%d.%m в %H:%M}. "
                       "Проверьте в журнале, есть ли отдельная отметка прихода для этой смены.")
    if closing_at is not None and following is not None and following.ts <= closing_at:
        raise Conflict(f"В этот интервал попадает отметка {to_local(following.ts):%d.%m в %H:%M}. "
                       "Проверьте время прихода и ухода.")
    last_kind = "OUT" if closing_at is not None else kind
    if following is not None and following.kind == last_kind:
        what = "приход" if last_kind == "IN" else "уход"
        raise Conflict(f"В журнале уже есть следующий {what} {to_local(following.ts):%d.%m в %H:%M}. "
                       "Проверьте соседние отметки.")
    return kind


def _punch_permissions(deps: PunchPorts, emp_id: int,
                       now: dt.datetime) -> tuple[bool, bool, str | None]:
    """Можно ли сейчас нажать «Пришёл»/«Ушёл» — и текст статуса для подсказки.

    Два слоя, оба соблюдает СЕРВЕР (прежде флаги
    читал только фронтенд, прямой запрос к API обходил запрет):

    * покрывающее согласованное отсутствие — режим из словарного вида
      (например, «Отпросился»);
    * код Табеля сегодняшнего дня — режим из карточки кода (punch_in/punch_out):
      отпуск «ОТ» отмечается заявлением, а не отметками. Отсутствующий ключ
      в старой версии справочников — разрешение (RUL-ALL-MARKS-COUNTED)."""
    store = deps.marks
    in_ok, out_ok, hint = True, True, None
    row = store.absence(emp_id, now)
    if row is not None and row.kind is not None:
        in_ok = bool(row.kind.punch_in_allowed)
        out_ok = bool(row.kind.punch_out_allowed)
        if not (in_ok and out_ok):
            hint = f"сейчас статус: {row.kind.name}"
    day = to_local(now).date()
    trow = store.day(emp_id, day)

    if trow is not None:
        crow = deps.code_rows(day).get(trow.code)
        if crow is not None and not (crow["punch_in"] and crow["punch_out"]):
            in_ok = in_ok and crow["punch_in"]
            out_ok = out_ok and crow["punch_out"]
            if hint is None:
                hint = f"сейчас статус: {crow['title'] or trow.code}"
    return in_ok, out_ok, hint


def _today_punched_hours(deps: PunchPorts, emp_id: int, day: dt.date) -> float:
    """Часы «сегодня» по отметкам (спаренные IN/OUT внутри дня) — справочно для экрана;
    точный расчёт — в Управленческом табеле (16.1 п.2)."""
    lo = local_midnight(day)
    rows = deps.marks.marks(emp_id, lo, local_midnight(day + dt.timedelta(days=1)))
    total, open_since = 0.0, None
    now = local_now()
    for p in rows:
        if p.kind == "IN":
            open_since = p.ts
        elif open_since is not None:
            total += (p.ts - open_since).total_seconds() / 3600.0
            open_since = None
    if open_since is not None:
        total += (now - open_since).total_seconds() / 3600.0
    return round(total, 1)


def _status_payload(deps: PunchPorts, emp: Worker, readers: PunchReaders) -> dict:
    rules = load_rules(deps)
    today = local_date()
    shift, p_start, p_end, plan_date, subs = _plan_for_date(readers.plan, emp.id, today)
    open_in = _open_session(deps, emp.id)
    now = local_now()
    last_punch = deps.marks.recent(emp.id)

    elapsed = round((now - open_in.ts).total_seconds() / 3600.0, 1) if open_in else None
    first_expected = subs[0][0] if subs else None
    is_late = bool(first_expected and not open_in
                   and now > first_expected + dt.timedelta(minutes=rules["grace_minutes"]))
    in_ok, out_ok, hint = _punch_permissions(deps, emp.id, now)
    bank_hours, bank_period = last_closed_bank(readers.closing, emp.id)

    return {
        "now": local_iso(now),
        "today": today.isoformat(),
        "plan_date": plan_date.isoformat(),
        "punch_in_allowed": in_ok,
        "punch_out_allowed": out_ok,
        "punch_status_hint": hint,
        "shift": shift,
        "planned_start": local_iso(p_start, "minutes"),
        "planned_end": local_iso(p_end, "minutes"),
        "expected": [[to_local(a).strftime("%H:%M"), to_local(b).strftime("%H:%M")]
                     for a, b in subs],
        "on_shift": open_in is not None,
        "session_start": local_iso(open_in.ts, "minutes") if open_in else None,
        "elapsed_hours": elapsed,
        "is_late": is_late,
        "last_punch": None if not last_punch else {
            "kind": last_punch.kind, "ts": local_iso(last_punch.ts, "minutes"),
            "source": last_punch.source},
        "today_hours": _today_punched_hours(deps, emp.id, today),
        "balance_hours": bank_hours if bank_hours is not None else 0.0,
        "balance_period": None if bank_period is None else
        {"start": bank_period.start.isoformat(), "end": bank_period.end.isoformat()},
        "balance_note": "банк последнего закрытого периода; живой итог — в «Управленческом табеле»",
    }


def my_status(deps: PunchPorts, readers: PunchReaders, principal: Principal) -> dict:
    """Состояние для личного кабинета: план на сегодня, на смене ли я, сколько отработал."""
    emp = _resolve_employee(principal, None, deps)
    return _status_payload(deps, emp, readers)


def _need(principal: Principal, deps: PunchPorts, key: str) -> None:
    if not deps.has_perm(principal, key):
        raise Forbidden(f"Недостаточно прав: {key}")


def punch(deps: PunchPorts, readers: PunchReaders, principal: Principal, payload: PunchIn, *, end_ts: str | None = None) -> dict:
    """Кнопки «Пришёл на работу» / «Ушёл с работы».

    Права: отметка за себя — me.punch; чужая отметка или отметка задним числом — punches.manage.
    """
    self_id = principal.employee.id if principal.employee else None
    if payload.ts or (payload.employee_id is not None and payload.employee_id != self_id):
        _need(principal, deps, "punches.manage")
    else:
        _need(principal, deps, "me.punch")
    emp = _resolve_employee(principal, payload.employee_id, deps)
    with _lock_for(emp.id):
        return _punch_locked(deps, readers, principal, payload, emp, end_ts=end_ts)


def backfill_session(deps: PunchPorts, readers: PunchReaders, principal: Principal, payload: BackfillSessionIn) -> dict:
    """Сохранить обе забытые отметки одним действием."""
    if not payload.ts or not payload.end_ts:
        raise Validation("Укажите время прихода и ухода")
    return punch(deps, readers, principal, PunchIn(kind="in", employee_id=payload.employee_id, ts=payload.ts,
                                       note=payload.note), end_ts=payload.end_ts)


def _backfill_timestamp(value: str, now: dt.datetime) -> dt.datetime:
    try:
        ts = dt.datetime.fromisoformat(value.replace("Z", ""))
    except ValueError as exc:
        raise Validation("Некорректный формат времени (ожидается ISO, например 2026-09-20T08:00)") from exc
    if ts.tzinfo is not None:
        raise Validation("Время должно быть локальным, без часового пояса")
    ts = from_local(ts)
    if ts > now:
        raise Validation("Отметка не может быть в будущем")
    if now - ts > dt.timedelta(days=62):
        raise Validation("Слишком старая отметка (максимум 2 месяца)")
    return ts


def _entry_plan(deps: PunchPorts, plan: PlanReader, principal: Principal, emp: Worker, ts: dt.datetime) -> tuple[dt.date, bool, bool]:
    date = ts.date()
    needs_recalculate = timesheet_edit.ensure_unlocked(str(emp.id), date, deps.engine(principal))
    shift, _p_start, _p_end, plan_date, _subs = _plan_for_date(plan, emp.id, date, at_ts=ts)
    if not _employed_on(deps, emp, plan_date):
        raise Conflict("Отметку поставить нельзя: в эту дату сотрудник не работал в компании "
                       "(до приёма или после увольнения)")
    return plan_date, shift is None, needs_recalculate


def _punch_summary(p: Punch) -> dict:
    return {"id": p.id, "kind": p.kind, "ts": local_iso(p.ts, "minutes"), "source": p.source}


def _punch_locked(deps: PunchPorts, readers: PunchReaders, principal: Principal, payload: PunchIn, emp: Worker,
                  *, end_ts: str | None = None) -> dict:
    # Межпроцессное взаимное исключение: threading.Lock в punch() защищает только внутри
    # процесса. При нескольких воркерах гонку «прочитал состояние — вставил отметку»
    # закрывает блокировка строки сотрудника (lock_employee); она же сериализует отметку
    # с закрытием периода (TOCTOU).
    with deps.operation.transaction():
        store = deps.marks
        store.lock_employee(emp.id)
        now = local_now()
        backfill = bool(payload.ts)
        ts = now
        closing_at = None

        perms = deps.permissions(principal)
        if payload.ts:
            if "punches.backfill" not in perms:
                raise Forbidden("Отметка задним числом требует права "
                                           "«Отметки: отметка задним числом»")
            ts = _backfill_timestamp(payload.ts, now)
            if end_ts is not None:
                closing_at = _backfill_timestamp(end_ts, now)
                if closing_at <= ts:
                    raise Validation("Время ухода должно быть позже времени прихода")

        plan_date, off_schedule, needs_recalculate = _entry_plan(deps, readers.plan, principal, emp, ts)
        if closing_at is not None:
            _, end_off_schedule, end_needs_recalculate = _entry_plan(deps, readers.plan, principal, emp, closing_at)
            off_schedule = off_schedule or end_off_schedule
            needs_recalculate = needs_recalculate or end_needs_recalculate

        kind = payload.kind
        if kind != "auto":
            kind = kind.upper()
        if kind not in ("IN", "OUT", "auto"):
            raise Validation("kind должен быть in/out/auto")
        if backfill:
            kind = _backfill_kind(deps, emp.id, ts, kind, closing_at)
        else:
            open_in = _open_session(deps, emp.id)
            if kind == "auto":
                kind = "OUT" if open_in else "IN"
            # Режим отметок соблюдается на сервере: флаги вида
            # отсутствия и карточки кода Табеля раньше читал только фронтенд — прямой
            # запрос к API позволял отметиться в отпуске. Корректировка задним числом
            # (backfill, инструмент менеджера) этому ограничению не подлежит.
            in_ok, out_ok, hint = _punch_permissions(deps, emp.id, now)
            if (kind == "IN" and not in_ok) or (kind == "OUT" and not out_ok):
                what = "приход" if kind == "IN" else "уход"
                raise Conflict(f"Отметку поставить нельзя: {hint or 'отметки ограничены'}"
                                           f" — отмечать {what} запрещено")
            if kind == "OUT" and not open_in:
                raise Conflict("Нет открытой смены: сначала нажмите «Пришёл на работу»")
            if kind == "IN" and open_in:
                raise Conflict(f"Вы уже на смене с {to_local(open_in.ts):%H:%M} — повторная отметка прихода не нужна")
            # «auto» сам выбирает направление, поэтому двойной тап превратился бы в IN+OUT за секунду;
            # явные in/out от дублей уже защищены проверками выше
            last = store.recent(emp.id) if payload.kind == "auto" else None

            if last and abs(now - last.ts) < DUPLICATE_WINDOW:
                what = "приход" if last.kind == "IN" else "уход"
                raise Conflict(f"Отметка уже принята: {what} в {to_local(last.ts):%H:%M}. "
                                           "Следующую можно поставить через минуту")

        # Ворот отметок нет (RUL-ALL-MARKS-COUNTED): все реальные отметки участвуют в расчёте.

        source = "manual" if backfill or principal.impersonated or (
            "punches.punch_for_others" in perms and payload.employee_id
            and payload.employee_id != (principal.employee.id if principal.employee else None)) \
            else "web"
        note = payload.note or ("корректировка менеджером" if backfill else "")
        if principal.impersonated:
            # «как сотрудник» — отметка ручная, с автором
            note = f"поставил {principal.user.username} в режиме «как сотрудник»" + (f": {note}" if note else "")
        marks = [(ts, kind)]
        if closing_at is not None:
            marks.append((closing_at, "OUT"))
        inserted = []
        for at, mark_kind in marks:
            p = store.add(emp.id, at, mark_kind, source, principal.user.id, note[:255])
            inserted.append(p)
            deps.operation.audit(principal, "punch_" + mark_kind.lower() + ("_backfill" if backfill else ""),
                  f"employee:{emp.id}", {"ts": local_iso(at, "minutes"), "source": source})
        store.flush()      # номера отметок нужны ответу

        warnings = []
        if backfill:
            warnings.append("Отметка добавлена задним числом — действие записано в журнал аудита")
        if needs_recalculate:
            warnings.append(RECALC_WARNING)
        if off_schedule:
            warnings.append("По Графику в этот день смены нет — отметка сохранена; работа без плана "
                            "учитывается как переработка (коды ДЯ/ДН), руководитель увидит флаг "
                            "«Работа вне Графика»")
        status = _status_payload(deps, emp, readers)
        day_prefix = "" if ts.date() == now.date() else f"{ts:%d.%m} "
        message = (f"Отмечен приход {day_prefix}в {ts:%H:%M}" if kind == "IN"
                   else f"Отмечен уход {day_prefix}в {ts:%H:%M}")
        result = {"ok": True, "message": message, "backfill": backfill, "plan_date": plan_date.isoformat(),
                  "punch": _punch_summary(inserted[0]), "warnings": warnings, "status": status}
        if closing_at is not None:
            result["message"] = f"Отмечены приход {ts:%d.%m в %H:%M} и уход {closing_at:%d.%m в %H:%M}"
            result["end_punch"] = _punch_summary(inserted[1])
        return result


def list_punches(deps: PunchPorts, principal: Principal, date: dt.date | None = None,
                 year: int | None = None, month: int | None = None,
                 employee_id: int | None = None) -> list[dict]:
    """Журнал отметок. Сотрудник видит только свои, менеджер — всех."""
    store = deps.marks
    window = None
    # день или месяц сами ограничивают объём; раньше месяц обрезался на 2000 строк, и при
    # ~35 сотрудниках журнал молча терял начало месяца
    limit = None
    # журнал всех сотрудников — по ключу punches.view_all (бывш. is_manager, §5.2)
    visible_employee: int | None
    if "punches.view_all" not in deps.permissions(principal):
        if not principal.employee:
            raise Forbidden("Нет привязанного сотрудника")
        visible_employee = principal.employee.id
    else:
        visible_employee = employee_id or None
    if date:
        window = (local_midnight(date), local_midnight(date + dt.timedelta(days=1)))
    elif year and month:
        hi = dt.date(year + 1, 1, 1) if month == 12 else dt.date(year, month + 1, 1)
        window = (local_midnight(dt.date(year, month, 1)), local_midnight(hi))
    else:
        limit = 500  # без фильтра по дате — только последние отметки

    punches = store.journal(visible_employee, window, limit)
    # R6: вместо relationship Punch.employee (lazy=joined) —
    # один батч-запрос сотрудников на страницу журнала.
    emp_ids = {p.employee_id for p in punches if p.employee_id}
    emps = {e.id: e for e in store.employees(emp_ids)} if emp_ids else {}

    return [{
        "id": p.id, "employee_id": p.employee_id,
        "employee": emps[p.employee_id].display_name if p.employee_id in emps else "",
        "position": emps[p.employee_id].position if p.employee_id in emps else "",
        "ts": local_iso(p.ts, "minutes"), "kind": p.kind,
        "source": p.source, "note": p.note,
        "created_by": p.created_by,
    } for p in punches]


def delete_punch(deps: PunchPorts, principal: Principal, punch_id: int) -> str | None:
    """Отменить ошибочную отметку. Возвращает предупреждение, если период
    отметки закрыт и отмена попадёт в результат только через пересчёт."""
    with deps.operation.transaction():
        store = deps.marks
        p = store.punch(punch_id)
        if not p:
            raise NotFound("Отметка не найдена")
        ts, emp_id = p.ts, p.employee_id
        store.lock_employee(emp_id)            # отметка — вход закрытия периода (TOCTOU)
        needs_recalculate = timesheet_edit.ensure_unlocked(str(emp_id), to_local(ts).date(),
                                                           deps.engine(principal))
        deps.operation.audit(principal, "punch_delete", f"punch:{punch_id}",
              {"employee_id": emp_id, "ts": local_iso(ts, "minutes"), "kind": p.kind})
        store.delete(p)
        # открытый период движок считает при чтении; закрытый результат отмену ещё учитывает
        return RECALC_WARNING if needs_recalculate else None


class NoteIn(BaseModel):
    note: str


def set_punch_note(deps: PunchPorts, principal: Principal, punch_id: int, payload: NoteIn) -> str:
    """Описание переработки: с кем работал и что делал (ставит сотрудник или менеджер).
    Возвращает сохранённый текст."""
    with deps.operation.transaction():
        store = deps.marks
        p = store.punch(punch_id)
        if not p:
            raise NotFound("Отметка не найдена")
        if ("punches.view_all" not in deps.permissions(principal)
                and (not principal.employee or principal.employee.id != p.employee_id)):
            raise Forbidden("Можно комментировать только свои отметки")
        note_max = store.note_limit()
        p.note = payload.note.strip()[:note_max]
        deps.operation.audit(principal, "punch_note", f"punch:{punch_id}", {"note": p.note})
        return p.note
