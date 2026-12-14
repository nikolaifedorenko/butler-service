"""Закрытие периода и правки входа — под одной блокировкой сотрудника.

close_period читал вход (load_inputs) до транзакции сохранения: на PostgreSQL (READ
COMMITTED) отметка или правка Табеля, закоммиченная между чтением и записью результата,
в закрытый результат не попадала — без следа. Теперь закрытие и пересчёт берут
lock_employee ДО чтения, а все писатели входа (отметки, Табель, График, банк) — ту же
блокировку: писатель ждёт закрытия, закрытие — писателя.

Что проверяется:
  * close_period и recalculate блокируют сотрудника раньше, чем читают вход;
  * писатели Табеля, Графика и отметок ждут, пока блокировку держит закрытие.
"""
from __future__ import annotations

import datetime as dt
import threading
import time

import pytest
from sqlalchemy import delete, select

from app.core.time import from_local, local_midnight
from app.modules.timesheet import bootstrap as time_bootstrap
from app.modules.timesheet.application.close_period import close_period
from app.modules.timesheet.application.recalculate import recalculate
from app.modules.timesheet.composition import SqlBankEntries
from app.modules.timesheet.interface import readers
from tests.engine.helpers import EMP, at
from tests.engine.test_application import OCT, _stand

READS = ("timesheet.days", "punch.marks_between")


def _lock_before_reads(queries: list) -> None:
    lock = queries.index("store.lock_employee")
    assert all(lock < queries.index(q) for q in READS if q in queries), queries


def test_close_and_recalculate_lock_before_reading_inputs():
    db, ports = _stand()
    close_period(EMP, OCT, at(1, 0, month=11), ports)
    _lock_before_reads(db.queries)
    db.queries.clear()
    recalculate(EMP, OCT, at(2, 0, month=11), ports)
    _lock_before_reads(db.queries)


# ── реальная БД: писатель входа ждёт, пока блокировку держит закрытие ──────────────

DAY = dt.date(2029, 4, 9)


@pytest.fixture
def emp_id(db):
    from app.modules.people.application import Employee
    from app.modules.timesheet.adapters.orm import Punch, ScheduleAbsence, TabelDay

    emp = next(e for e in db.scalars(select(Employee)) if "Иванов" in e.display_name)
    yield emp.id
    db.rollback()
    lo = local_midnight(DAY)
    db.execute(delete(TabelDay).where(TabelDay.employee_id == emp.id, TabelDay.date == DAY))
    db.execute(delete(ScheduleAbsence).where(ScheduleAbsence.employee_id == emp.id,
                                             ScheduleAbsence.start_utc >= lo - dt.timedelta(days=1),
                                             ScheduleAbsence.start_utc < lo + dt.timedelta(days=2)))
    db.execute(delete(Punch).where(Punch.employee_id == emp.id, Punch.ts >= lo,
                                   Punch.ts < lo + dt.timedelta(days=1)))
    db.commit()


def _tabel(s, emp):
    from app.modules.timesheet.adapters.sql_timesheet_store import SqlTimesheetStore
    SqlTimesheetStore(s).save_day(str(emp), DAY, "В", 0)


def _absence(s, emp):
    from app.core.time import TZ
    from app.modules.timesheet.adapters.sql_schedule import SqlScheduleStore
    SqlScheduleStore(s, TZ).save_absence(str(emp), DAY, "10:00", "12:00", False)


def _punch_lock(s, emp):
    """Отметка: та же блокировка, что в _punch_locked (+ сама запись)."""
    from app.core.db import lock_employee
    from app.modules.timesheet.adapters.orm import Punch
    lock_employee(s, emp)
    s.add(Punch(employee_id=emp, ts=from_local(dt.datetime.combine(DAY, dt.time(9))), kind="IN", source="manual"))


@pytest.mark.parametrize("write", [_tabel, _absence, _punch_lock], ids=["tabel", "absence", "punch"])
def test_input_writer_waits_for_closing_lock(app_stack, emp_id, write):
    from app.modules.timesheet.adapters.sql_closings import SqlSettlementStore

    SessionLocal = app_stack["SessionLocal"]
    done = threading.Event()
    errors: list = []

    def writer():
        with SessionLocal() as s:
            try:
                write(s, emp_id)
                s.commit()
            except Exception as exc:          # pragma: no cover — видно в assert ниже
                errors.append(exc)
            finally:
                done.set()

    with SessionLocal() as closing:
        SqlSettlementStore(closing, None).lock_employee(str(emp_id))   # «закрытие» держит
        t = threading.Thread(target=writer)
        t.start()
        time.sleep(0.5)
        assert not done.is_set(), "писатель входа не ждёт блокировку закрытия"
        closing.commit()
    t.join(timeout=10)
    assert done.is_set() and not errors, errors


@pytest.fixture
def closing_race_employee(db):
    from app.core.audit import AuditLog
    from app.core.auth import Principal
    from app.core.identity import User
    from app.modules.people.application import Employee, EmploymentPeriod
    from app.modules.timesheet.adapters.orm import (
        BankAdjustment,
        DeferredCarry,
        PeriodClosing,
        ScheduleAbsence,
        ScheduleShift,
        TabelDay,
    )
    from app.modules.timesheet.application import bank_entries, schedule_edit, tabel_screen
    from app.modules.timesheet.application.months import month_period
    from app.modules.timesheet.composition import engine_ports

    first = month_period(DAY.year, DAY.month)
    later = month_period(DAY.year, DAY.month + 1)
    now = local_midnight(later.end + dt.timedelta(days=2))
    emp = Employee(full_name="Проверка блокировки закрытия", hired_at=first.start, schedule_group="Смена 1")
    db.add(emp)
    db.flush()
    emp_id = emp.id
    db.add(EmploymentPeriod(employee_id=emp_id, start_date=first.start))
    db.commit()
    try:
        admin = Principal(db.scalar(select(User).where(User.username == "admin")), None)
        bank_entries.adjust(SqlBankEntries(db), admin, emp_id, bank_entries.BankAdjustIn(
            hours=0, date=first.start.isoformat(), note="Начальный банк", reason_code="OPENING_SEED"))
        dates = [first.start + dt.timedelta(days=i) for i in range((later.end - first.start).days + 1)]
        result = tabel_screen.bulk(time_bootstrap.tabel_store(db), admin, tabel_screen.BulkIn(employee_ids=[emp_id], dates=dates, code="В"))
        assert result["ok"], result
        cell = tabel_screen.CellIn(employee_id=emp_id, date=DAY, code="Я", hours=12, note="Исходная ячейка")
        tabel_screen.put_cell(time_bootstrap.tabel_store(db), admin, cell)
        schedule_edit.put_manual_shift(readers.schedule(db), admin, schedule_edit.ManualShiftIn(
            employee_id=emp_id, date=DAY, shifts=[schedule_edit.ShiftIntervalIn(start="09:00", end="18:00")]))
        close_period(str(emp_id), first, now, engine_ports(db, admin, now))
        # Последний закрытый период всё ещё допускает правки с предупреждением.
        assert tabel_screen.put_cell(time_bootstrap.tabel_store(db), admin, cell)
        absence_id = schedule_edit.add_absence(readers.schedule(db), admin, schedule_edit.AbsenceIn(
            employee_id=emp_id, date=DAY, from_time="12:00", until_time="13:00"))
        yield emp_id, admin.user.id, first, later, now, absence_id
    finally:
        db.rollback()
        for model in (DeferredCarry, PeriodClosing, ScheduleShift, ScheduleAbsence, TabelDay,
                      BankAdjustment, EmploymentPeriod):
            db.execute(delete(model).where(model.employee_id == emp_id))
        db.execute(delete(AuditLog).where(AuditLog.target == f"employee:{emp_id}"))
        db.execute(delete(Employee).where(Employee.id == emp_id))
        db.commit()


@pytest.mark.parametrize("edit", [
    "cell", "bulk", "fill", "tabel_reset", "schedule_reset",
    "manual_shift", "drop_shift", "add_absence", "drop_absence",
])
def test_waiting_edit_respects_later_close(app_stack, closing_race_employee, edit):
    from concurrent.futures import ThreadPoolExecutor
    from queue import Queue

    from sqlalchemy import text

    from app.core.audit import AuditLog
    from app.core.auth import Principal
    from app.core.db import lock_employee
    from app.core.identity import User
    from app.modules.timesheet.adapters.orm import PeriodClosing, ScheduleAbsence, ScheduleShift, TabelDay
    from app.modules.timesheet.application import schedule_edit, tabel_screen
    from app.modules.timesheet.application.errors import TimesheetLockedError
    from app.modules.timesheet.composition import engine_ports

    emp_id, admin_id, first, later, now, absence_id = closing_race_employee
    session = app_stack["SessionLocal"]
    worker_pid = Queue()
    month = {"year": DAY.year, "month": DAY.month, "employee_ids": [emp_id]}

    def writer():
        with session() as db:
            db.execute(text("SET LOCAL statement_timeout = '15s'"))
            worker_pid.put(db.scalar(text("SELECT pg_backend_pid()")))
            admin = Principal(db.get(User, admin_id), None)
            try:
                match edit:
                    case "cell":
                        return tabel_screen.put_cell(time_bootstrap.tabel_store(db), admin, tabel_screen.CellIn(
                            employee_id=emp_id, date=DAY, code="В"))
                    case "bulk":
                        return tabel_screen.bulk(time_bootstrap.tabel_store(db), admin, tabel_screen.BulkIn(
                            employee_ids=[emp_id], dates=[DAY], code="В"))
                    case "fill":
                        return tabel_screen.fill(time_bootstrap.tabel_store(db), admin, tabel_screen.FillIn(**month, overwrite=True))
                    case "tabel_reset":
                        return tabel_screen.reset(time_bootstrap.tabel_store(db), admin, tabel_screen.ResetIn(**month))
                    case "schedule_reset":
                        return schedule_edit.reset_month(readers.schedule(db), admin, schedule_edit.ClearMonthIn(**month))
                    case "manual_shift":
                        return schedule_edit.put_manual_shift(readers.schedule(db), admin, schedule_edit.ManualShiftIn(
                            employee_id=emp_id, date=DAY,
                            shifts=[schedule_edit.ShiftIntervalIn(start="10:00", end="18:00")]))
                    case "drop_shift":
                        return schedule_edit.delete_manual_shift(readers.schedule(db), admin, emp_id, DAY)
                    case "add_absence":
                        return schedule_edit.add_absence(readers.schedule(db), admin, schedule_edit.AbsenceIn(
                            employee_id=emp_id, date=DAY, from_time="14:00", until_time="15:00"))
                    case "drop_absence":
                        return schedule_edit.remove_absence(readers.schedule(db), admin, absence_id)
            except TimesheetLockedError:
                return "locked"

    shift_query = select(ScheduleShift.id, ScheduleShift.start_utc, ScheduleShift.end_utc).where(
        ScheduleShift.employee_id == emp_id, ScheduleShift.date == DAY, ScheduleShift.source == "manual")
    absence_query = select(ScheduleAbsence.id).where(ScheduleAbsence.employee_id == emp_id)
    with ThreadPoolExecutor(max_workers=1) as pool, session() as closing:
        old_closing = select(PeriodClosing).where(PeriodClosing.employee_id == emp_id,
                                                  PeriodClosing.period_start == first.start)
        before = closing.scalar(old_closing)
        snapshot = (before.result, before.flags, before.revision)
        before_shift = closing.execute(shift_query).one()
        audit_ids = select(AuditLog.id).where(
            AuditLog.target.in_([f"employee:{emp_id}", f"absence:{absence_id}"])).order_by(AuditLog.id)
        previous_audits = list(closing.scalars(audit_ids))
        lock_employee(closing, emp_id)
        closing_pid = closing.scalar(text("SELECT pg_backend_pid()"))
        future = pool.submit(writer)
        pid = worker_pid.get(timeout=5)
        deadline = time.monotonic() + 5
        while not closing.scalar(text("SELECT :owner = ANY(pg_blocking_pids(:writer))"),
                                 {"owner": closing_pid, "writer": pid}):
            if future.done():
                pytest.fail(f"Правка вернулась без ожидания блокировки: {future.result()}")
            assert time.monotonic() < deadline, "Правка не дождалась блокировки сотрудника"
            time.sleep(0.01)
        close_period(str(emp_id), later, now, engine_ports(closing, None, now))
        outcome = future.result(timeout=5)

    with session() as db:
        assert db.scalar(select(PeriodClosing.id).where(PeriodClosing.employee_id == emp_id,
                                                        PeriodClosing.period_start == later.start))
        row = db.scalar(select(TabelDay).where(TabelDay.employee_id == emp_id, TabelDay.date == DAY))
        assert (row.code, row.plan_minutes, row.source, row.note) == ("Я", 720, "manual", "Исходная ячейка")
        assert db.execute(shift_query).one() == before_shift
        assert list(db.scalars(absence_query)) == [absence_id]
        saved = db.scalar(old_closing)
        assert (saved.result, saved.flags, saved.revision) == snapshot
        assert list(db.scalars(audit_ids)) == previous_audits

    if edit in {"cell", "manual_shift", "drop_shift", "add_absence", "drop_absence"}:
        assert outcome == "locked"
    elif edit == "bulk":
        assert outcome["written"] == 0 and outcome["errors"][0]["detail"].startswith("Период закрыт")
    elif edit == "fill":
        assert outcome["written"] == 0
    elif edit == "tabel_reset":
        assert outcome["cleared"] == outcome["written"] == 0 and outcome["locked_skipped"] == [emp_id]
    else:
        assert outcome["cleared"] == 0 and outcome["skipped_employees"] == 1


def _bank_race(app_stack, emp_id, admin_id, holding, waiting):
    """Владелец блокировки меняет данные лишь после подтверждения ожидания в PostgreSQL."""
    from concurrent.futures import ThreadPoolExecutor
    from queue import Queue

    from sqlalchemy import text

    from app.core.auth import Principal
    from app.core.db import lock_employee
    from app.core.identity import User

    session = app_stack["SessionLocal"]
    worker_pid = Queue()

    def worker():
        with session() as db:
            db.execute(text("SET LOCAL statement_timeout = '15s'"))
            worker_pid.put(db.scalar(text("SELECT pg_backend_pid()")))
            return waiting(db, Principal(db.get(User, admin_id), None))

    with ThreadPoolExecutor(max_workers=1) as pool, session() as owner:
        lock_employee(owner, emp_id)
        owner_pid = owner.scalar(text("SELECT pg_backend_pid()"))
        future = pool.submit(worker)
        pid = worker_pid.get(timeout=5)
        deadline = time.monotonic() + 5
        while not owner.scalar(text("SELECT :owner = ANY(pg_blocking_pids(:writer))"),
                               {"owner": owner_pid, "writer": pid}):
            if future.done():
                pytest.fail(f"Правка банка вернулась без ожидания блокировки: {future.result()}")
            assert time.monotonic() < deadline, "Правка банка не дождалась блокировки сотрудника"
            time.sleep(0.01)
        holding(owner, Principal(owner.get(User, admin_id), None))
        return future.exception(timeout=5)


def test_waiting_bank_adjustment_rechecks_period_after_close(app_stack, closing_race_employee):
    from app.core.audit import AuditLog
    from app.modules.timesheet.adapters.orm import BankAdjustment, PeriodClosing
    from app.modules.timesheet.application import bank_entries
    from app.modules.timesheet.application.errors import AdjustmentClosedPeriodError
    from app.modules.timesheet.composition import engine_ports

    emp_id, admin_id, _, later, now, _ = closing_race_employee
    data = bank_entries.BankAdjustIn(hours=2, date=later.start.isoformat(), note="Параллельно с закрытием")

    def close(db, admin):
        close_period(str(emp_id), later, now, engine_ports(db, admin, now))

    def adjust(db, admin):
        return bank_entries.adjust(SqlBankEntries(db), admin, emp_id, data)

    error = _bank_race(app_stack, emp_id, admin_id, close, adjust)
    with app_stack["SessionLocal"]() as db:
        assert db.scalar(select(PeriodClosing.id).where(PeriodClosing.employee_id == emp_id,
                                                        PeriodClosing.period_start == later.start))
        assert db.scalar(select(BankAdjustment.id).where(BankAdjustment.employee_id == emp_id,
                                                         BankAdjustment.effective_date == later.start)) is None
        audits = db.scalars(select(AuditLog.payload).where(AuditLog.action == "bank_adjust",
                                                           AuditLog.target == f"employee:{emp_id}"))
        assert not any(item["note"] == data.note for item in audits)
    assert isinstance(error, AdjustmentClosedPeriodError), error


def test_concurrent_bank_deletes_record_only_one_audit(app_stack, closing_race_employee):
    from app.core.audit import AuditLog
    from app.core.auth import Principal
    from app.core.errors import NotFound
    from app.core.identity import User
    from app.modules.timesheet.adapters.orm import BankAdjustment
    from app.modules.timesheet.application import bank_entries

    emp_id, admin_id, _, later, _, _ = closing_race_employee
    with app_stack["SessionLocal"]() as db:
        admin = Principal(db.get(User, admin_id), None)
        saved = bank_entries.adjust(SqlBankEntries(db), admin, emp_id, bank_entries.BankAdjustIn(
            hours=1.5, date=later.start.isoformat(), note="Одновременная отмена"))
        adjustment_id = saved["adjustment"]["id"]

    def cancel(db, admin):
        return bank_entries.delete_adjustment(SqlBankEntries(db), admin, emp_id, adjustment_id)

    def cancel_with_cached_row(db, admin):
        # До ожидания этот запрос уже прочитал историю сотрудника.
        previous = db.get(BankAdjustment, adjustment_id)
        assert previous is not None
        return cancel(db, admin)

    error = _bank_race(app_stack, emp_id, admin_id, cancel, cancel_with_cached_row)
    with app_stack["SessionLocal"]() as db:
        assert db.get(BankAdjustment, adjustment_id) is None
        audits = db.scalars(select(AuditLog.payload).where(AuditLog.action == "bank_adjust_delete",
                                                           AuditLog.target == f"employee:{emp_id}"))
        assert [item for item in audits if item["id"] == adjustment_id] == [saved["adjustment"]]
    assert isinstance(error, NotFound), error
