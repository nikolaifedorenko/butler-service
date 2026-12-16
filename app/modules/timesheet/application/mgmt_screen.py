"""Вкладка «Управленческий табель» (16.6): единственный сценарий тяжёлого конвейера.

Период — календарный месяц либо половина месяца по настройке period_granularity
(v7.1/R36). Открытие: месяц не закрыт → view_period (живой расчёт, ничего не
сохраняется; при незакрытом предыдущем — типизированное отклонение); закрыт → чтение
сохранённых SettleResult и снимка FlagsResult без пересчёта. «Закрыть месяц» →
close_period; «Пересчитать» → recalculate (только последний закрытый период).
Периоды вне трудоустройства не предлагаются и показываются отказом (R35).

Закрытие и пересчёт — «всё или ничего» по всему штату периода:
сначала предпроверка каждого (тот же расчёт, без записи); хоть одна
ошибка — не трогаем никого и отдаём полный список. Выбрать сотрудников нельзя."""
from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from typing import Literal, TypedDict

from pydantic import BaseModel, ConfigDict

from app.core.errors import Conflict, NotFound
from app.core.principal import Principal
from app.modules.exchange.application.tables import write_xlsx

from ..domain.settings.types import GRANULARITY_HALF_MONTH
from ..domain.time.local_midnight import next_midnight
from ..domain.types.entities import Employment, Period
from ..domain.types.errors import DomainError
from ..ports.batch_transaction import BatchTransaction
from ..ports.engine import EnginePorts
from ..ports.records import Employee
from ..ports.screens import EmployeeBrief
from . import exports
from .calendar_periods import period_granularity
from .close_period import check_close, close_period
from .engine_common import now_utc
from .errors import ApplicationError, PeriodConfigurationMismatchError, PreviousPeriodNotClosedError
from .months import half_month_period, month_period, period_containing
from .period_params import ensure_period
from .period_view import PeriodView
from .recalculate import check_recalculate, recalculate
from .texts import error_text
from .view_period import view_period
from .views import period_view_dict


@dataclass(frozen=True)
class ManagementPorts:
    operation: BatchTransaction
    engine: Callable[[Principal | None, dt.datetime], EnginePorts]
    employees: Callable[[dt.date, dt.date, list[int] | None], Sequence[Employee]]
    brief: Callable[[Employee], EmployeeBrief]
    permissions: Callable[[Principal], set[str]]
    lock_inputs: Callable[[Iterable[int]], None]


def _period(payload_year: int, payload_month: int, half: int | None, granularity: str) -> Period:
    if granularity == GRANULARITY_HALF_MONTH:
        return half_month_period(payload_year, payload_month, 2 if half == 2 else 1)
    return month_period(payload_year, payload_month)


# ключи строки сотрудника: у строки с отказом расчёта заполнены только employee и error
_ROW_KEYS = ("revision", "closed_by", "closed_at", "versions", "effective_period", "employment",
             "out_of_staff_days", "days", "ut", "bank", "debt", "deferred", "exceptions", "cuts", "totals",
             "trace", "state", "source")
_NOT_SAVED = {"revision": None, "closed_by": None, "closed_at": None, "versions": None}


def _row(deps: ManagementPorts, ports, emp, period: Period, now: dt.datetime, detail: bool, settings_match: bool) -> dict:
    eid = str(emp.id)
    base = {**dict.fromkeys(_ROW_KEYS), "employee": deps.brief(emp), "error": None, "error_code": None}
    try:
        state = ports.store.period_state(eid, period)
        if not state.closed and not settings_match:
            raise PeriodConfigurationMismatchError
        view = view_period(eid, period, now, ports)
        employment = view.employment
        effective_end = _effective_end(period, employment)
        can_close_now = now >= next_midnight(effective_end, ports.settings.load(period).tz)
        meta = (ports.store.saved_meta(eid, period)
                if state.closed and hasattr(ports.store, "saved_meta") else {}) or {}
        return {
            **base,
            **_NOT_SAVED,
            **meta,
            **period_view_dict(view, period, detail=detail),
            "state": {
                "closed": state.closed,
                "previous_closed": state.previous_closed,
                "next_closed": state.next_closed,
                "opening_bank_set": state.opening_bank_set,
                "can_close": (not state.closed)
                and (state.previous_closed or state.opening_bank_set)
                and can_close_now,
                "can_recalculate": state.closed and not state.next_closed and settings_match,
            },
            "source": "saved" if state.closed else "view",
        }
    except PreviousPeriodNotClosedError as exc:
        if exc.reason == "opening_bank":
            return {**base, "error": "Отсутствует начальный остаток часов", "error_code": "OPENING_BANK_REQUIRED"}
        if exc.reason == "employment_gap":
            return {**base, "error": "Проверьте данные после повторного приёма с администратором",
                    "error_code": "EMPLOYMENT_CHAIN_GAP"}
        return {**base, "error": error_text(exc), "error_code": exc.code}
    except (DomainError, ApplicationError, ValueError) as exc:
        # отказ расчёта — не ошибка запроса: текст идёт в строку сотрудника
        return {**base, "error": error_text(exc)}


def _effective_end(period: Period, employment: Employment) -> dt.date:
    return period.end if employment.end is None else min(period.end, employment.end)


def _blocking_predecessor(period: Period, ports: EnginePorts) -> dict | None:
    if period.start == dt.date.min:
        return None
    day = period.start - dt.timedelta(days=1)
    try:
        calendar_month = month_period(day.year, day.month)
        granularity = _saved_granularity(ports, calendar_month) or ports.settings.load(calendar_month).period_granularity
    except (Conflict, DomainError, ValueError):
        return None
    previous = period_containing(day, granularity)
    half = (1 if day.day <= 15 else 2) if granularity == GRANULARITY_HALF_MONTH else None
    return {"year": day.year, "month": day.month, "half": half,
            "start": previous.start.isoformat(), "end": previous.end.isoformat()}


def _saved_granularity(ports: EnginePorts, month: Period) -> str | None:
    modes = {period_granularity(period) for period in ports.store.closed_periods(month)}
    if len(modes) > 1 or None in modes:
        raise Conflict("Сохранённые закрытия за этот месяц имеют несовместимые границы. "
                       "Обратитесь к администратору.")
    return next(iter(modes), None)


def _context(deps: ManagementPorts, principal: Principal | None, year: int, month: int,
             half: int | None, ids: list[int] | None, *, write: bool = False):
    """Контекст вкладки: порты, гранулярность, период, сотрудники.

    Повреждённые настройки — отказ 409 с человеческим текстом: вкладка должна показать,
    что именно сломано и где это чинить.
    """
    ensure_period(year, month)
    now = now_utc()
    ports = deps.engine(principal, now)
    calendar_month = month_period(year, month)
    try:
        configured = ports.settings.load(calendar_month).period_granularity
        granularity = _saved_granularity(ports, calendar_month) or configured
        period = _period(year, month, half, granularity)
        settings_match = granularity == ports.settings.load(period).period_granularity == configured
    except ValueError as exc:
        raise Conflict(str(exc)) from exc
    if write and not settings_match:
        raise Conflict(str(PeriodConfigurationMismatchError()))
    emps = deps.employees(period.start, period.end, ids)
    return now, ports, granularity, period, emps, settings_match


def table(deps: ManagementPorts, principal: Principal, year: int, month: int, half: int | None = None,
          employee_id: int | None = None, detail: bool = False) -> dict:
    """Управленческий табель периода: по строке на сотрудника."""
    now, ports, granularity, period, emps, settings_match = _context(
        deps, principal, year, month, half, [employee_id] if employee_id else None)
    if employee_id and not emps:
        raise NotFound("Сотрудник не трудоустроен в этом периоде")
    try:
        st = ports.settings.load(period)
    except ValueError as exc:
        raise Conflict(str(exc)) from exc
    rows = [_row(deps, ports, e, period, now, detail or bool(employee_id), settings_match) for e in emps]
    result_tariffs = {tariff for row in rows for tariff in (row["totals"] or {})}
    tariffs = [*st.placement_order, *sorted(result_tariffs.difference(st.placement_order))]
    perms = deps.permissions(principal)
    previous_needed = any(r["error_code"] == PreviousPeriodNotClosedError.code for r in rows)
    blocking = {
        "previous_period": _blocking_predecessor(period, ports) if previous_needed else None,
        "opening_bank_missing": sum(r["error_code"] == "OPENING_BANK_REQUIRED" for r in rows),
    }
    selected_half = None if granularity != GRANULARITY_HALF_MONTH else (1 if period.start.day == 1 else 2)
    return {"year": year, "month": month, "half": selected_half, "granularity": granularity,
            "period": {"start": period.start.isoformat(), "end": period.end.isoformat()},
            "days": [(period.start + dt.timedelta(days=i)).isoformat()
                     for i in range((period.end - period.start).days + 1)],
            "tariffs": tariffs, "step_minutes": st.step_minutes,
            "settings_versions": list(st.versions), "now": now.isoformat(),
            "can_close": "mgmt.close" in perms, "can_recalculate": "mgmt.recalculate" in perms,
            "blocking": blocking, "rows": rows}


class PeriodAction(BaseModel):
    # без employee_ids: период закрывается и пересчитывается только у всего штата.
    # Лишние поля — 422, а не молча игнорируются: иначе старый клиент, приславший
    # employee_ids, закрыл бы период всем, думая, что закрывает одному
    model_config = ConfigDict(extra="forbid")

    year: int
    month: int
    half: int | None = None


@dataclass(frozen=True, slots=True)
class _PeriodEmployee:
    id: int
    name: str


class _PeriodDone(TypedDict):
    employee_id: int
    bank_closed: float
    deferred: int


class _PeriodError(TypedDict):
    employee_id: int
    name: str
    error: str


class PeriodActionResult(TypedDict):
    period: dict[str, str]
    total: int
    skipped_closed: int
    stage: Literal["check", "save"]
    done: list[_PeriodDone]
    errors: list[_PeriodError]
    ok: bool


type _PeriodOperation = Callable[[str, Period, dt.datetime, EnginePorts], PeriodView]


class _BatchRejected(Exception):
    """После проверки возникли ошибки записи. Внешняя транзакция откатывается."""


def _error_row(emp: _PeriodEmployee, exc: Exception) -> _PeriodError:
    return {"employee_id": emp.id, "name": emp.name, "error": error_text(exc)}


def _audit_batch(deps: ManagementPorts, principal: Principal, action: str, target: str, out: PeriodActionResult) -> None:
    deps.operation.audit(principal, action, target, {"employees": [d["employee_id"] for d in out["done"]],
                                          "stage": out["stage"], "errors": out["errors"]})


def _run_all(deps: ManagementPorts, principal: Principal, payload: PeriodAction, check: _PeriodOperation,
             action: _PeriodOperation, audit_action: str, *, skip_closed: bool) -> PeriodActionResult:
    """Предпроверка всех, затем атомарное сохранение результатов всего штата."""
    store = deps.operation
    now, ports, _granularity, period, emps, _match = _context(
        deps, principal, payload.year, payload.month, payload.half, None, write=True)
    out: PeriodActionResult = {"period": {"start": period.start.isoformat(), "end": period.end.isoformat()},
                               "total": len(emps), "skipped_closed": 0, "stage": "check",
                               "done": [], "errors": [], "ok": False}
    todo = []
    for emp in emps:
        eid = str(emp.id)
        if skip_closed and ports.store.period_state(eid, period).closed:
            out["skipped_closed"] += 1
            continue
        employee = _PeriodEmployee(emp.id, emp.display_name)
        try:
            check(eid, period, now, ports)
            todo.append(employee)
        except (DomainError, ApplicationError, ValueError) as exc:
            if skip_closed and ports.store.period_state(eid, period).closed:
                out["skipped_closed"] += 1
            else:
                out["errors"].append(_error_row(employee, exc))
    store.rollback()  # предпроверка только читала
    target = f"{payload.year}-{payload.month:02d}"
    if not out["errors"]:
        try:
            with store.transaction():
                _save_all(deps, principal, period, now, deps.engine(principal, now), todo, action, audit_action, out,
                          skip_closed=skip_closed)
                _audit_batch(deps, principal, audit_action, target, out)
        except _BatchRejected:
            pass  # ошибка сотрудника уже сохранена в ответе, записи штата откачены
        else:
            out["ok"] = True
            return out
    with store.transaction():
        _audit_batch(deps, principal, audit_action, target, out)
    return out


def _save_all(deps: ManagementPorts, principal: Principal, period: Period, now: dt.datetime, ports: EnginePorts,
              todo: list[_PeriodEmployee], action: _PeriodOperation, audit_action: str,
              out: PeriodActionResult, *, skip_closed: bool) -> None:
    """Порядок блокировок совпадает с массовыми правками входных данных."""
    out["stage"] = "save"
    ports.store.lock_period_settings()
    deps.lock_inputs(emp.id for emp in todo)
    done: list[_PeriodDone] = []
    for emp in todo:
        eid = str(emp.id)
        try:
            view = action(eid, period, now, ports)
        except (DomainError, ApplicationError, ValueError) as exc:
            if skip_closed and ports.store.period_state(eid, period).closed:
                out["skipped_closed"] += 1  # другое закрытие завершилось до получения блокировки
            else:
                out["errors"].append(_error_row(emp, exc))
            continue
        deps.operation.audit(principal, audit_action, f"employee:{emp.id}",
              {"period": f"{period.start.isoformat()}..{period.end.isoformat()}"})
        done.append({"employee_id": emp.id, "bank_closed": round(view.settle.bank_closed_minutes / 60, 2),
                     "deferred": len(view.settle.deferred_blocks)})
    if out["errors"]:
        raise _BatchRejected
    out["done"] = done


def close(deps: ManagementPorts, principal: Principal, payload: PeriodAction) -> PeriodActionResult:
    """Закрыть период у всего штата; у кого он уже закрыт — пропустить."""
    return _run_all(deps, principal, payload, check_close, close_period, "period_close", skip_closed=True)


def recalc(deps: ManagementPorts, principal: Principal, payload: PeriodAction) -> PeriodActionResult:
    """Пересчитать последний закрытый период у всего штата."""
    return _run_all(deps, principal, payload, check_recalculate, recalculate, "period_recalculate",
                    skip_closed=False)


def export_xlsx(deps: ManagementPorts, principal: Principal, year: int, month: int,
                half: int | None = None) -> tuple[bytes, str]:
    """УТ в Excel — форма ``exports.mgmt_sheet``. Возвращает (файл, имя файла)."""
    data = table(deps, principal, year, month, half)
    half = data["half"]
    name = f"upr_tabel_{year}_{month:02d}{'_h' + str(half) if half else ''}.xlsx"
    return write_xlsx([exports.mgmt_sheet(data, year, month)]), name
