"""Ветви правки Графика: ручная смена из словаря, отлучки, оконные фолбэки, массовые
отсутствия (пропуски неработающих дней, отказы дней, «только рабочие»), сброс месяца
с отсутствием за границей закрытого дня. Синтетические сотрудники удаляются за собой."""
from __future__ import annotations

import datetime as dt
import uuid

import pytest
from sqlalchemy import delete, select

from app.core.auth import Principal
from app.core.errors import Validation
from app.core.identity import User
from app.modules.people.adapters.employment import SqlEmploymentStore
from app.modules.people.application import open_period
from app.modules.people.models import Employee, EmploymentPeriod
from app.modules.timesheet.application import schedule_edit as se
from app.modules.timesheet.application.schedule_grid import month_period, period_settings
from app.modules.timesheet.interface import readers
from app.modules.timesheet.models import (
    BlockAssignment,
    ScheduleAbsence,
    ScheduleShift,
    ShiftType,
    TabelDay,
)

HIRE = dt.date(2093, 1, 1)
DAY = dt.date(2093, 2, 10)


@pytest.fixture()
def admin(db) -> Principal:
    return Principal(db.scalar(select(User).where(User.username == "admin")), None)


def _emp(db, hire: dt.date = HIRE) -> Employee:
    emp = Employee(full_name="График Ветки " + uuid.uuid4().hex[:6])
    db.add(emp)
    db.flush()
    open_period(SqlEmploymentStore(db), emp, hire, note="тест")
    # без блока графика день не «редактируем» — ручные смены и генерация недоступны
    db.add(BlockAssignment(employee_id=emp.id, group="Смена 1", start_date=hire, end_date=None,
                           pattern={}))
    db.commit()
    return emp


def _drop(db, emp) -> None:
    db.rollback()
    for model in (ScheduleShift, ScheduleAbsence, TabelDay, BlockAssignment, EmploymentPeriod):
        db.execute(delete(model).where(model.employee_id == emp.id))
    db.execute(delete(Employee).where(Employee.id == emp.id))
    db.commit()


def _tabel(db, emp, day: dt.date, code: str, plan: int = 0) -> TabelDay:
    row = TabelDay(employee_id=emp.id, date=day, code=code, plan_minutes=plan)
    db.add(row)
    db.commit()
    return row


# ── ручная смена ─────────────────────────────────────────────────────────────

def test_manual_shift_from_dictionary_and_bad_preset(db, admin):
    emp = _emp(db)
    kind = db.scalar(select(ShiftType).where(ShiftType.kind == "work", ShiftType.start_time != ""))
    _tabel(db, emp, DAY, "Я", plan=720)          # день редактируем: код Табеля принимает УТ
    try:
        with pytest.raises(Validation, match="Смена словаря не найдена"):
            se.put_manual_shift(readers.schedule(db), admin, se.ManualShiftIn(employee_id=emp.id, date=DAY,
                                                            shifts=[], shift_type_id=10 ** 9))
        se.put_manual_shift(readers.schedule(db), admin, se.ManualShiftIn(employee_id=emp.id, date=DAY,
                                                        shifts=[], shift_type_id=kind.id))
        rows = list(db.scalars(select(ScheduleShift).where(ScheduleShift.employee_id == emp.id,
                                                           ScheduleShift.date == DAY)))
        assert rows, "интервалы взялись из словарной смены"
    finally:
        _drop(db, emp)


# ── отлучки ──────────────────────────────────────────────────────────────────

def test_add_absence_time_format(db, admin):
    emp = _emp(db)
    try:
        with pytest.raises(Validation, match="ЧЧ:ММ"):
            se.add_absence(readers.schedule(db), admin, se.AbsenceIn(employee_id=emp.id, date=DAY,
                                                   from_time="24:00", until_time="10:00"))
    finally:
        _drop(db, emp)


def test_add_absence_missing_row_arc(db, admin, monkeypatch):
    emp = _emp(db)
    monkeypatch.setattr(se.schedule_view, "save_absence", lambda *a, **k: 10 ** 9)
    try:
        assert se.add_absence(readers.schedule(db), admin, se.AbsenceIn(employee_id=emp.id, date=DAY,
                                                      from_time="10:00", until_time="12:00")) == 10 ** 9
    finally:
        _drop(db, emp)


def test_remove_absence_arcs(db, admin, monkeypatch):
    se.remove_absence(readers.schedule(db), admin, 10 ** 9)                       # нет записи — только аудит
    emp = _emp(db)
    try:
        night = se.add_absence(readers.schedule(db), admin, se.AbsenceIn(employee_id=emp.id, date=DAY,
                                                       from_time="20:00", until_time="08:00",
                                                       next_day=True))
        se.remove_absence(readers.schedule(db), admin, night)                     # через полночь: оба дня проверены
        assert db.get(ScheduleAbsence, night) is None
        ghost = se.add_absence(readers.schedule(db), admin, se.AbsenceIn(employee_id=emp.id, date=DAY,
                                                       from_time="10:00", until_time="12:00"))
        real_get = db.get
        monkeypatch.setattr(db, "get", lambda model, pk, **kw:
                            None if model is ScheduleAbsence else real_get(model, pk, **kw))
        se.remove_absence(readers.schedule(db), admin, ghost)                     # запись исчезла, пока ждали замок
    finally:
        _drop(db, emp)


def test_day_window_fallbacks(db, admin):
    emp = _emp(db)
    st = period_settings(readers.schedule(db), month_period(DAY.year, DAY.month))
    try:
        assert se.day_window_hhmm(readers.schedule(db), st, emp.id, DAY) == ("00:00", "00:00", True)   # нет строки
        _tabel(db, emp, DAY, "В")
        assert se.day_window_hhmm(readers.schedule(db), st, emp.id, DAY) == ("00:00", "00:00", True)   # код без часов
        db.execute(delete(TabelDay).where(TabelDay.employee_id == emp.id))
        _tabel(db, emp, DAY, "Я", plan=0)
        assert se.day_window_hhmm(readers.schedule(db), st, emp.id, DAY) == ("00:00", "00:00", True)   # окна нет
    finally:
        _drop(db, emp)


# ── массовые отсутствия ──────────────────────────────────────────────────────

def _absence_kind(db) -> ShiftType:
    return db.scalar(select(ShiftType).where(ShiftType.kind == "absence"))


def test_range_schedule_skips_unemployed_days(db, admin):
    emp = _emp(db, hire=DAY)                                    # принят со второго дня диапазона
    first = DAY - dt.timedelta(days=1)
    try:
        out = se.range_absence(readers.schedule(db), admin, se.RangeAbsenceIn(
            employee_ids=[emp.id], first=first, last=DAY, shift_type_id=_absence_kind(db).id))
        assert out["ok"] is True and out["skipped"] == 1 and out["written"] == 1
    finally:
        _drop(db, emp)


def test_range_schedule_day_errors_nothing_written(db, admin, monkeypatch):
    emp = _emp(db)
    kind = _absence_kind(db)
    # окно дня перевёрнуто — каждый день отказывает CHK-ABSENCE-ORDER, записано ничего
    monkeypatch.setattr(se, "day_window_hhmm", lambda *a: ("10:00", "08:00", False))
    try:
        out = se.range_absence(readers.schedule(db), admin, se.RangeAbsenceIn(
            employee_ids=[emp.id], first=DAY, last=DAY, shift_type_id=kind.id))
        assert out["ok"] is False and out["written"] == 0
        assert out["errors"][0]["employee_id"] == emp.id
    finally:
        _drop(db, emp)


def test_range_schedule_missing_row_arc(db, admin, monkeypatch):
    emp = _emp(db)
    real_get = db.get
    monkeypatch.setattr(db, "get", lambda model, pk, **kw:
                        None if model is ScheduleAbsence else real_get(model, pk, **kw))
    try:
        out = se.range_absence(readers.schedule(db), admin, se.RangeAbsenceIn(
            employee_ids=[emp.id], first=DAY, last=DAY, shift_type_id=_absence_kind(db).id))
        assert out["written"] == 1                              # запись есть, обогатить не удалось
    finally:
        _drop(db, emp)


def test_range_code_skips_and_workdays_only(db, admin):
    emp = _emp(db, hire=DAY)
    first = DAY - dt.timedelta(days=1)
    third = DAY + dt.timedelta(days=1)
    try:
        out = se.range_absence(readers.schedule(db), admin, se.RangeAbsenceIn(
            employee_ids=[emp.id], first=first, last=DAY, code="ОТ"))
        assert out["written"] == 1 and out["skipped"] == 1      # день до приёма пропущен
        row = db.scalar(select(TabelDay).where(TabelDay.employee_id == emp.id,
                                               TabelDay.date == DAY))
        row.code, row.plan_minutes = "Я", 720                   # явка: день «рабочий» по Табелю
        db.commit()
        out = se.range_absence(readers.schedule(db), admin, se.RangeAbsenceIn(
            employee_ids=[emp.id], first=DAY, last=third, code="ОТ", workdays_only=True))
        assert out["written"] == 1 and out["skipped"] == 1      # без явки день пропущен
    finally:
        _drop(db, emp)


# ── сброс месяца ─────────────────────────────────────────────────────────────

def test_reset_month_keeps_absence_behind_locked_day(db, admin, monkeypatch):
    emp = _emp(db)
    last_day = dt.date(2093, 2, 28)
    try:
        se.add_absence(readers.schedule(db), admin, se.AbsenceIn(employee_id=emp.id, date=last_day,
                                               from_time="20:00", until_time="08:00",
                                               next_day=True))
        monkeypatch.setattr(se.timesheet_edit, "lock_states",
                            lambda ids, first, ports: {i: "open" for i in ids})
        monkeypatch.setattr(se.timesheet_edit, "lock_state",
                            lambda emp_id, day, ports: "locked" if day > last_day else "open")
        out = se.reset_month(readers.schedule(db), admin, se.ClearMonthIn(employee_ids=[emp.id],
                                                        year=2093, month=2))
        assert out["absences_cleared"] == 0                     # хвост в закрытом дне — не трогаем
        assert db.scalar(select(ScheduleAbsence).where(ScheduleAbsence.employee_id == emp.id))
    finally:
        _drop(db, emp)
