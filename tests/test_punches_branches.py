"""Ветви отметок: лимит опоздания при битых настройках, режимы отметок (вид отсутствия,
код Табеля), забытые отметки и время задним числом, журнал, примечания к отметкам."""
from __future__ import annotations

import datetime as dt
import uuid

import pytest
from sqlalchemy import delete, select

from app.core.auth import Principal
from app.core.errors import Forbidden, NotFound, Validation
from app.core.identity import User
from app.core.security import hash_password
from app.core.time import local_midnight, local_now
from app.modules.people.adapters.employment import SqlEmploymentStore
from app.modules.people.application import open_period
from app.modules.people.models import Employee, EmploymentPeriod
from app.modules.timesheet.application import punches
from app.modules.timesheet.composition import punch_ports
from app.modules.timesheet.interface import readers
from app.modules.timesheet.models import (
    Punch,
    ScheduleAbsence,
    ShiftType,
    TabelDay,
)


@pytest.fixture()
def admin(db) -> Principal:
    return Principal(db.scalar(select(User).where(User.username == "admin")), None)


def _emp(db, with_user: bool = False) -> Employee:
    emp = Employee(full_name="Отметки Ветки " + uuid.uuid4().hex[:6])
    db.add(emp)
    db.flush()
    open_period(SqlEmploymentStore(db), emp, dt.date(2020, 1, 1), note="тест")
    if with_user:
        db.add(User(username="t" + uuid.uuid4().hex[:10], password_hash=hash_password("пароль-123"),
                    role="employee", employee_id=emp.id))
    db.commit()
    return emp


def _drop(db, emp) -> None:
    db.rollback()
    db.execute(delete(User).where(User.employee_id == emp.id))
    for model in (Punch, ScheduleAbsence, TabelDay, EmploymentPeriod):
        db.execute(delete(model).where(model.employee_id == emp.id))
    db.execute(delete(Employee).where(Employee.id == emp.id))
    db.commit()


def test_today_hours_skip_previous_night_checkout(db):
    emp = Employee(full_name="Ночная смена " + uuid.uuid4().hex[:6])
    db.add(emp)
    db.flush()
    day = dt.date(2026, 9, 20)
    midnight = local_midnight(day)
    for hour, kind in [(-4, "IN"), (8, "OUT"), (14, "IN"), (18, "OUT")]:
        db.add(Punch(employee_id=emp.id, ts=midnight + dt.timedelta(hours=hour), kind=kind))
    db.flush()
    # Справочный счётчик показывает только пары внутри выбранного дня.
    assert punches._today_punched_hours(punch_ports(db), emp.id, day) == 4.0


def test_load_rules_falls_back_on_broken_settings(db, monkeypatch):
    from app.modules.timesheet.adapters.sql_settings import SqlSettingsAdapter
    monkeypatch.setattr(SqlSettingsAdapter, "load",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("настройки повреждены")))
    assert punches.load_rules(punch_ports(db)) == {"grace_minutes": punches.GRACE_MINUTES}


def test_punch_permissions_absence_and_code_hints(db):
    emp = _emp(db)
    now = local_now()
    kind = ShiftType(code="T" + uuid.uuid4().hex[:6].upper(), name="ОтпросилсяВ",
                     kind="absence", punch_in_allowed=False, punch_out_allowed=True)
    db.add(kind)
    db.flush()
    absence = ScheduleAbsence(employee_id=emp.id, start_utc=now - dt.timedelta(hours=1),
                              end_utc=now + dt.timedelta(hours=1), kind_id=kind.id)
    db.add(absence)
    db.commit()
    try:
        in_ok, out_ok, hint = punches._punch_permissions(punch_ports(db), emp.id, now)
        assert (in_ok, out_ok) == (False, True) and hint == "сейчас статус: ОтпросилсяВ"
        # код Табеля тоже ограничивает, но подсказка остаётся от вида отсутствия
        db.add(TabelDay(employee_id=emp.id, date=now.date(), code="ОТ"))
        db.commit()
        in_ok, out_ok, hint = punches._punch_permissions(punch_ports(db), emp.id, now)
        assert in_ok is False and hint == "сейчас статус: ОтпросилсяВ"
        # вид с разрешёнными отметками подсказки не даёт
        kind.punch_in_allowed = True
        db.commit()
        in_ok, out_ok, hint = punches._punch_permissions(punch_ports(db), emp.id, now)
        assert in_ok is False and hint == "сейчас статус: Ежегодный отпуск"   # уже от кода дня
    finally:
        _drop(db, emp)
        db.execute(delete(ShiftType).where(ShiftType.id == kind.id))
        db.commit()


def test_backfill_session_requires_both_marks(db, admin):
    with pytest.raises(Validation, match="время прихода и ухода"):
        punches.backfill_session(punch_ports(db), readers.punches(db), admin, punches.BackfillSessionIn(employee_id=1, ts="",
                                                                      end_ts=""))


def test_backfill_timestamp_errors():
    now = local_now()
    with pytest.raises(Validation, match="без часового пояса"):
        punches._backfill_timestamp("2026-09-20T08:00+03:00", now)
    with pytest.raises(Validation, match="в будущем"):
        punches._backfill_timestamp((now + dt.timedelta(days=1)).replace(tzinfo=None).isoformat(), now)
    with pytest.raises(Validation, match="максимум 2 месяца"):
        punches._backfill_timestamp((now - dt.timedelta(days=90)).replace(tzinfo=None).isoformat(), now)
    with pytest.raises(Validation, match="Некорректный формат"):
        punches._backfill_timestamp("не время", now)


def test_backfill_closing_before_opening(db, admin):
    emp = _emp(db)
    day = (local_now() - dt.timedelta(days=1)).replace(tzinfo=None)
    try:
        with pytest.raises(Validation, match="ухода должно быть позже"):
            punches.punch(punch_ports(db), readers.punches(db), admin, punches.PunchIn(kind="in", employee_id=emp.id,
                                                     ts=day.replace(hour=10).isoformat()),
                          end_ts=day.replace(hour=9).isoformat())
    finally:
        _drop(db, emp)


def test_punch_out_without_open_session(db):
    emp = _emp(db, with_user=True)
    user = db.scalar(select(User).where(User.employee_id == emp.id))
    principal = Principal(user, emp)
    try:
        with pytest.raises(punches.Conflict, match="Нет открытой смены"):
            punches.punch(punch_ports(db), readers.punches(db), principal, punches.PunchIn(kind="out"))
    finally:
        _drop(db, emp)


def test_list_punches_branches(db, admin):
    lonely = User(username="t" + uuid.uuid4().hex[:10], password_hash=hash_password("пароль-123"),
                  role="employee")
    db.add(lonely)
    db.commit()
    try:
        with pytest.raises(Forbidden, match="Нет привязанного сотрудника"):
            punches.list_punches(punch_ports(db), Principal(lonely, None))
        assert isinstance(punches.list_punches(punch_ports(db), admin, date=local_now().date()), list)
    finally:
        db.rollback()
        db.execute(delete(User).where(User.id == lonely.id))
        db.commit()


def test_set_punch_note_guards(db, admin):
    emp = _emp(db, with_user=True)
    other = _emp(db)
    user = db.scalar(select(User).where(User.employee_id == emp.id))
    punch = Punch(employee_id=other.id, ts=local_now(), kind="IN")
    db.add(punch)
    db.commit()
    try:
        with pytest.raises(NotFound, match="Отметка не найдена"):
            punches.set_punch_note(punch_ports(db), admin, 10 ** 9, punches.NoteIn(note="х"))
        with pytest.raises(Forbidden, match="только свои отметки"):
            punches.set_punch_note(punch_ports(db), Principal(user, emp), punch.id, punches.NoteIn(note="х"))
        assert punches.set_punch_note(punch_ports(db), admin, punch.id, punches.NoteIn(note=" сверх плана ")) == \
            "сверх плана"
    finally:
        _drop(db, emp)
        _drop(db, other)


def test_auto_double_tap_is_rejected(db, admin):
    """«auto» дважды подряд: вторая отметка в окне дубля — отказ «уже принята»."""
    emp = _emp(db)
    try:
        punches.punch(punch_ports(db), readers.punches(db), admin, punches.PunchIn(kind="auto", employee_id=emp.id))
        with pytest.raises(punches.Conflict, match="уже принята"):
            punches.punch(punch_ports(db), readers.punches(db), admin, punches.PunchIn(kind="auto", employee_id=emp.id))
    finally:
        _drop(db, emp)
