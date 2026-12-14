"""Заполнение Табеля из циклов графика (инструмент ввода — вне расчётного ядра, 1.3).

Решение владельца: цикл-редактор сохраняется как инструмент заполнения
Табеля — первичного документа (3.3). График генерируется из Табеля по окнам
CFG-WINDOWS (16.3), а не наоборот.

Решение владельца: значение рабочего дня принадлежит СОТРУДНИКУ, а не
словарю смен: карточка → «Перевод в блок» задаёт блок и код/значение рабочего дня
(BlockAssignment.pattern → "value"), связка «смена → код Табеля» (tzh_code)
удалена. Цикл отвечает только на вопрос «рабочий ли день» (base/week5/cycle,
Смена 2 — всегда противофаза), а код и плановые минуты берутся из ключа строки
CFG-WINDOWS значения сотрудника («Я 10,75» → код «Я», план 645 минут).

Правила:
* рабочий день по шаблону → значение сотрудника; окно значения не пересекает
  полночь (CHK-WINDOW-BOUNDS), поэтому значение ставится целиком в свой день,
  а присутствие после полуночи относится к карточке следующего дня (4.7,
  RUL-WORK-AND-OVERTIME);
* значение не задано, отсутствует в CFG-WINDOWS или код значения не несёт часов →
  предупреждение и день не заполняется: честнее предупредить, чем молча поставить
  ноль (паттерн EX-15);
* выходной по шаблону → код «В»;
* дни вне трудоустройства не заполняются (RUL-EMPLOYMENT-PERIOD: строк вне периода
  трудоустройства в Табеле быть не должно — CHK-DAYS-IN-PERIOD).
"""
from __future__ import annotations

import datetime as dt

from app.core.time import now

from ..domain.settings.types import Settings
from ..ports.tabel import TabelStore, Worker
from .months import month_period
from .schedule_patterns import effective_pattern, working_flag

OFF_CODE = "В"


def _value_for_day(pat: dict, day: dt.date, st: Settings, cfg: dict) -> tuple[str | None, int, str]:
    """Код, плановые минуты и предупреждение после проверки трудоустройства."""
    if pat.get("kind") == "manual":
        return None, 0, ""
    try:
        flag = working_flag(cfg, pat, day)
    except ValueError:
        return None, 0, (f"{day:%d.%m}: некорректный цикл в шаблоне блока — "
                         "исправьте цикл или опорную дату")
    if not flag:
        return OFF_CODE, 0, ""
    value = (pat.get("value") or "").strip()
    if not value:
        return None, 0, (f"{day:%d.%m}: не задано значение рабочего дня — выберите "
                         "код в карточке сотрудника («Перевод в блок»)")
    window = st.windows.get(value)
    if window is None:
        return None, 0, (f"{day:%d.%m}: значения «{value}» нет в справочнике рабочих окон — добавьте "
                         "значение в настройках или измените рабочее окно сотрудника.")
    code, _, hours = value.partition(" ")
    policy = st.day_code_policy.get(code)
    if policy is None or not policy.carries_hours:
        return None, 0, (f"{day:%d.%m}: код «{code}» значения «{value}» не несёт часов — "
                         "измените значение рабочего дня сотрудника")
    return code, int(round(float(hours.replace(",", ".")) * 60)), ""


def fill_timesheet_from_cycles(store: TabelStore, employees: list[Worker], first: dt.date,
                               last: dt.date, st: Settings | None = None,
                               overwrite: bool = False,
                               actor_id: int | None = None) -> dict:
    ids = [e.id for e in employees]
    store.lock_inputs(ids)
    st = st or store.settings(month_period(first.year, first.month))
    cfg = store.base_config()
    batch = store.cycles(ids, first, last)
    employed = {eid: store.employment(eid) for eid in ids}
    written, skipped, warnings = 0, 0, []

    for emp in sorted(employees, key=lambda e: e.id):
        day = first
        while day <= last:
            if not employed[emp.id](day):
                day += dt.timedelta(days=1)
                continue
            pat = effective_pattern(cfg, batch.assignment(emp, day))
            code, minutes, warn = _value_for_day(pat, day, st, cfg)
            if warn:
                warnings.append(f"{emp.display_name} {warn}")
            if code is not None and (overwrite or not batch.manual(emp.id, day)):
                batch.write(emp.id, day, code, minutes, actor_id, now())
                written += 1
            elif code is not None:
                skipped += 1
            day += dt.timedelta(days=1)
    store.flush()
    return {"written": written, "skipped": skipped, "warnings": warnings}
