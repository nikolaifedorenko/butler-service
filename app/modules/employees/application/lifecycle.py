"""Жизненный цикл сотрудника: перевод, смена блока графика, увольнение, повторный приём —
с произвольной даты.

История должностей, блоков графика и периодов работы с даты операции перезаписывается, до
неё — сохраняется. Каждая операция — одна транзакция вместе с записью аудита.
"""
from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from functools import wraps
from typing import Concatenate

from app.core.errors import Conflict, NotFound, Validation
from app.core.principal import Principal
from app.core.roles import ROLE_EMPLOYEE
from app.core.time import local_date
from app.modules.cars.application.catalog import release_assignments
from app.modules.cars.ports.store import CarAssignments
from app.modules.people.application import GROUP_META, close_period, normalize_group, open_period, periods_of
from app.modules.people.ports.employment import EmploymentStore
from app.modules.timesheet.application.base_schedule import clean_pattern, validate_pattern_label

from ..domain.lifecycle import (
    BlockChange,
    BlockSpan,
    individual_pattern,
    normalized_ends,
    resumes,
)
from ..domain.lifecycle import (
    parse_date as parse_date,
)
from ..ports.store import Employee, EmployeeStore

type Directory = EmployeeStore[EmploymentStore, CarAssignments]


def operation[**P, R](fn: Callable[Concatenate[Directory, P], R]) -> Callable[Concatenate[Directory, P], R]:
    """В одной транзакции меняются сотрудник, доступ, закрепления и журнал."""
    @wraps(fn)
    def run(db: Directory, *args: P.args, **kwargs: P.kwargs) -> R:
        with db.transaction():
            return fn(db, *args, **kwargs)
    return run


def touch_position(db: Directory, emp: Employee, new_position: str, since: dt.date) -> None:
    """Закрыть текущую запись истории должностей и открыть новую (повышение/понижение/перевод)."""
    if (emp.position or "") == (new_position or ""):
        return
    cur = db.current_position(emp.id)
    if cur:
        cur.end_date = since - dt.timedelta(days=1)
    db.add_position(emp.id, new_position, since)


def normalize_block_history(db: Directory, emp: Employee) -> None:
    """Инвариант истории блоков: периоды не пересекаются, идут подряд,
    соседние периоды одной группы склеиваются. Чинит в т.ч. старые «рваные» истории."""
    recs = db.blocks(emp.id)
    if not recs:
        return
    ends = normalized_ends([BlockSpan(r.start_date, r.end_date, r.group) for r in recs])
    for i, rec in enumerate(recs):
        if i in ends:
            rec.end_date = ends[i]
        else:
            db.delete_block(rec)
    db.flush()


def touch_block(db: Directory, emp: Employee, new_group: str, since: dt.date,
                pattern: dict | None = None) -> None:
    """
    Перевод между блоками с произвольной датой: история с даты перевода перезаписывается.
    Все периоды, начинающиеся не раньше `since`, заменяются новым открытым периодом;
    период, накрывающий `since`, обрезается по `since-1` (или склеивается, если группа та же).
    `pattern` — индивидуальный шаблон блока (выходные пятидневки, цикл 3/3 и т.п.).
    """
    new_group = normalize_group(new_group)
    if (normalize_group(emp.schedule_group) or "") == (new_group or ""):
        if pattern:
            cur = db.open_block(emp.id)
            if cur is not None:
                cur.pattern = dict(pattern)
                db.flush()
        return
    doomed = db.blocks_since(emp.id, since)
    for rec in doomed:
        db.delete_block(rec)
    straddling = db.open_before(emp.id, since)
    if straddling is not None:
        if normalize_group(straddling.group) == new_group:
            if pattern:
                straddling.pattern = dict(pattern)
                db.flush()
            return                      # он и так уже в этой группе с более ранней даты
        straddling.end_date = since - dt.timedelta(days=1)
    prev = db.previous_block(emp.id, since)
    if prev is not None and normalize_group(prev.group) == new_group \
            and prev.end_date == since - dt.timedelta(days=1):
        prev.end_date = None            # склеиваем с предыдущим периодом той же группы
        if pattern:
            prev.pattern = dict(pattern)
        db.flush()
        return
    # открытый период раньше `since` — это straddling выше: он уже закрыт или вернул управление
    db.add_block(emp.id, new_group, since, dict(pattern or {}))
    db.flush()
    normalize_block_history(db, emp)


def build_pattern(data: BlockChange) -> dict:
    """Собрать и проверить индивидуальный шаблон блока из данных перевода."""
    group = normalize_group(data.group.strip())
    pattern = individual_pattern(data, GROUP_META.get(group, {}).get("kind") or "base")
    if not pattern:
        return {}
    try:
        label = validate_pattern_label(pattern)
    except ValueError as exc:
        raise Validation(str(exc)) from exc
    if not pattern.get("label"):
        pattern["label"] = label
    return clean_pattern(pattern)


# ─────────────────────────────── use-case'ы ───────────────────────────────

@operation
def position_change(db: Directory, principal: Principal, employee_id: int,
                    position: str, date: str | None) -> Employee:
    """Перевод/повышение/понижение с произвольной даты."""
    emp = db.employee(employee_id)
    if not emp:
        raise NotFound("Сотрудник не найден")
    if not position.strip():
        raise Validation("Укажите новую должность")
    since = parse_date(date) or local_date()
    touch_position(db, emp, position.strip(), since)
    emp.position = position.strip()
    db.audit(principal, "position_change", f"employee:{emp.id}",
          {"position": emp.position, "since": since.isoformat()})
    db.flush()
    return emp


@operation
def block_change(db: Directory, principal: Principal, employee_id: int,
                 data: BlockChange, date: str | None) -> Employee:
    """Перевод между блоками графика (Смена 1 ↔ Смена 2) с произвольной даты."""
    emp = db.employee(employee_id)
    if not emp:
        raise NotFound("Сотрудник не найден")
    if not data.group.strip():
        raise Validation("Укажите блок графика")
    since = parse_date(date) or local_date()
    group = normalize_group(data.group.strip())
    pattern = build_pattern(data)
    touch_block(db, emp, group, since, pattern=pattern)
    emp.schedule_group = group
    # цикл сотрудника для «Продолжить график»: из индивидуального шаблона
    if data.kind == "cycle" or pattern.get("kind") == "cycle":
        emp.schedule_pattern = data.cycle.strip() or "3/3"
        emp.schedule_anchor = parse_date(data.anchor) or since
    elif group == "Пятидневка":
        emp.schedule_pattern = emp.schedule_pattern or "5/2"
    db.audit(principal, "block_change", f"employee:{emp.id}",
          {"group": emp.schedule_group, "since": since.isoformat(), "pattern": pattern})
    db.flush()
    return emp


@operation
def dismiss(db: Directory, principal: Principal, employee_id: int,
            date: str | None) -> Employee:
    """Увольнение (деактивация) с произвольной даты; история сохраняется."""
    db.lock_access()
    emp = db.employee(employee_id)
    if not emp:
        raise NotFound("Сотрудник не найден")
    db.check_access(principal, emp.user, ROLE_EMPLOYEE)
    since = parse_date(date) or local_date()
    emp.dismissed_at = since
    emp.active = False
    if emp.user:
        emp.user.is_active = False
        # сессии завершаются: иначе после повторного приёма в пределах срока жизни токена
        # старая cookie снова работала бы
        db.block_access(emp.user.id,emp.id)
    # При увольнении все закрепления электрокаров снимаются автоматически (ТЗ, ч.3)
    release_assignments(db.cars, emp.id)
    close_period(db.periods, emp, until=since, note="увольнение")
    db.audit(principal, "employee_dismiss", f"employee:{emp.id}",
          {"since": since.isoformat(), "note": "дата считается последним рабочим днём"})
    db.flush()
    return emp


@operation
def rehire(db: Directory, principal: Principal, employee_id: int, date: str | None,
           position: str, block: BlockChange | None) -> Employee:
    """Повторный приём уволенного сотрудника с произвольной даты.

    В графике будут видны: смены ДО увольнения, неактивные дни между периодами
    и активные дни после повторного приёма. Вся прошлая история сохраняется."""
    db.lock_access()
    emp = db.employee(employee_id)
    if not emp:
        raise NotFound("Сотрудник не найден")
    if emp.deleted_at:
        raise Conflict("Сотрудник помечен удалённым — сначала восстановите запись")
    since = parse_date(date) or local_date()

    periods = periods_of(db.periods, emp.id)
    last = periods[-1] if periods else None
    if last is not None and resumes(last.start_date, last.end_date, since):
        # дата приёма вплотную к увольнению (или раньше) — просто возобновляем период
        last.end_date = None
        last.note = (last.note + "; " if last.note else "") + f"повторный приём с {since.isoformat()}"
    else:
        open_period(db.periods, emp, since, note="повторный приём", user_id=principal.user.id)

    emp.active = True
    emp.dismissed_at = None
    if emp.user:
        emp.user.is_active = True
    if position.strip():
        touch_position(db, emp, position.strip(), since)
        emp.position = position.strip()
    if block is not None:
        group = normalize_group(block.group.strip())
        touch_block(db, emp, group, since, pattern=build_pattern(block))
        emp.schedule_group = group
    elif not db.open_block(emp.id):
        touch_block(db, emp, normalize_group(emp.schedule_group) or "Смена 1", since)

    db.audit(principal, "employee_rehire", f"employee:{emp.id}", {"since": since.isoformat()})
    db.flush()
    return emp
