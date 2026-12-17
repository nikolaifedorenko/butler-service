"""Ветви экрана «Факт» (слой 2): границы диапазона сессий и своя история без гранта,
обрезка сессий границами месяца Ганта (open/closed за пределами окна), восстановление
после отказа сопряжения (DomainError), смена, начавшаяся до месяца, цвет «выходного
за часы» по умолчанию, сегменты дня (open-внутри-дня, open-за-полночь, схлопнувшаяся
сессия), день вне трудоустройства и вне карточек периода, Conflict на битых настройках.

Даты — в прошлом: адаптер отметок не отдаёт «будущие» отметки (Punch.ts <= now).
Синтетические сотрудники удаляются за собой."""
from __future__ import annotations

import datetime as dt
import uuid
from types import SimpleNamespace

import pytest
from sqlalchemy import delete, select

from app.core.auth import Principal
from app.core.errors import Conflict, Validation
from app.core.identity import User
from app.modules.people.adapters.employment import SqlEmploymentStore
from app.modules.people.application import open_period
from app.modules.people.models import Employee, EmploymentPeriod
from app.modules.timesheet.adapters.settings_codec import to_payload
from app.modules.timesheet.adapters.sql_screens import SqlScreenReader
from app.modules.timesheet.application import fact_screen as fs
from app.modules.timesheet.domain.settings.defaults import default_settings
from app.modules.timesheet.models import (
    BlockAssignment,
    EngineSettingsVersion,
    Punch,
    ScheduleAbsence,
    ScheduleShift,
    ShiftType,
    TabelDay,
)
from tests.conftest import DEMO_PASSWORD

DAY = dt.date.today() - dt.timedelta(days=40)          # прошедший день, тот же месяц что у FIRST
FIRST = DAY.replace(day=1)
NEXT_FIRST = (FIRST + dt.timedelta(days=32)).replace(day=1)
MONTH_LAST = NEXT_FIRST - dt.timedelta(days=1)         # округление 23:30 → 24:00 попадает на hi
PREV_LAST = FIRST - dt.timedelta(days=1)
UTC = dt.UTC


@pytest.fixture()
def admin(db) -> Principal:
    return Principal(db.scalar(select(User).where(User.username == "admin")), None)


def _emp(db) -> Employee:
    emp = Employee(full_name="Фактов Ветки " + uuid.uuid4().hex[:6])
    db.add(emp)
    db.flush()
    open_period(SqlEmploymentStore(db), emp, DAY - dt.timedelta(days=90), note="тест")
    db.add(BlockAssignment(employee_id=emp.id, group="Смена 1",
                           start_date=DAY - dt.timedelta(days=90), end_date=None,
                           pattern={}))
    db.commit()
    return emp


def _drop(db, emp) -> None:
    db.rollback()
    for model in (Punch, ScheduleShift, ScheduleAbsence, TabelDay,
                  BlockAssignment, EmploymentPeriod):
        db.execute(delete(model).where(model.employee_id == emp.id))
    db.execute(delete(Employee).where(Employee.id == emp.id))
    db.commit()


def _punch(emp_id: int, local: dt.datetime, kind: str) -> Punch:
    return Punch(employee_id=emp_id, ts=local.astimezone(UTC), kind=kind, source="manual")


def _row(data: dict, emp_id: int) -> dict:
    return next(r for r in data["rows"] if r["employee"]["id"] == emp_id)


def _break_pairing(monkeypatch):
    """Первый вызов pair_marks с opening-отметкой бросает DomainError — как при
    нарушении чередования; повторный (fallback, без opening) идёт в реальное ядро.
    Адаптер отметок по дороге санирует последовательность (7.4), поэтому битый
    opening воспроизвести данными нельзя — только швом."""
    real = fs.pair_marks

    def boom(calc, opening=None):
        if opening is not None:
            raise fs.DomainError("тестовый разрыв чередования")
        return real(calc)

    monkeypatch.setattr(fs, "pair_marks", boom)


# ── история сессий ──────────────────────────────────────────────────────────

def test_sessions_range_limits(db, admin):
    emp = _emp(db)
    try:
        with pytest.raises(Validation, match="92"):
            fs.sessions(SqlScreenReader(db), admin, emp.id, DAY, DAY + dt.timedelta(days=93))
        with pytest.raises(Validation, match="92"):
            fs.sessions(SqlScreenReader(db), admin, emp.id, DAY, DAY - dt.timedelta(days=1))
    finally:
        _drop(db, emp)


def test_sessions_employee_reads_own_history(db):
    """Без гранта fact.view_all своя история доступна (чужая — 403, см. test_scope_perms).

    Сотрудник синтетический: демо-отметки сида заполняют окно DAY-1..DAY
    (счетоводческий старт..сегодня) на большинстве календарных дат, и «своя
    история пуста» по сиду зависит от дня прогона."""
    from app.core.security import hash_password

    emp = _emp(db)
    user = User(username="fact_self_" + uuid.uuid4().hex[:8],
                password_hash=hash_password(DEMO_PASSWORD), employee_id=emp.id)
    db.add(user)
    db.commit()
    try:
        out = fs.sessions(SqlScreenReader(db), Principal(user, emp), emp.id, DAY - dt.timedelta(days=1), DAY)
        assert out["employee"]["id"] == emp.id
        assert out["sessions"] == []
    finally:
        db.rollback()
        db.execute(delete(User).where(User.id == user.id))
        db.commit()
        _drop(db, emp)


# ── гант «Месяц»: границы окна и отказ сопряжения ────────────────────────────

def test_month_shows_open_session_inside_month(db, admin):
    emp = _emp(db)
    try:
        start = dt.datetime.combine(DAY, dt.time(10), fs.TZ)
        db.add(_punch(emp.id, start, "IN"))
        db.commit()
        row = _row(fs.month(SqlScreenReader(db), admin, DAY.year, DAY.month), emp.id)
        assert row["sessions"] == [
            {"start": start.isoformat(timespec="minutes"), "end": None, "open": True}
        ]
    finally:
        _drop(db, emp)


def test_month_skips_open_session_starting_after_month_end(db, admin):
    """Открытая сессия, начавшаяся ровно на границе hi (округление 23:30 → 24:00),
    за пределами месяца не рисуется."""
    emp = _emp(db)
    try:
        db.add(_punch(emp.id, dt.datetime.combine(MONTH_LAST, dt.time(23, 30), fs.TZ), "IN"))
        db.commit()
        row = _row(fs.month(SqlScreenReader(db), admin, DAY.year, DAY.month), emp.id)
        assert row["sessions"] == []
    finally:
        _drop(db, emp)


def test_month_skips_closed_session_beyond_month_end(db, admin):
    emp = _emp(db)
    try:
        db.add(_punch(emp.id, dt.datetime.combine(MONTH_LAST, dt.time(23, 30), fs.TZ), "IN"))
        db.add(_punch(emp.id, dt.datetime.combine(MONTH_LAST, dt.time(23, 45), fs.TZ), "OUT"))
        db.commit()
        row = _row(fs.month(SqlScreenReader(db), admin, DAY.year, DAY.month), emp.id)
        assert row["sessions"] == []
    finally:
        _drop(db, emp)


def test_month_recovers_when_pairing_fails(db, admin, monkeypatch):
    """Отказ сопряжения с opening-отметкой (DomainError) — Гант показывает сессии
    месяца без opening-контекста."""
    emp = _emp(db)
    try:
        db.add(_punch(emp.id, dt.datetime.combine(PREV_LAST, dt.time(22, 0), fs.TZ), "OUT"))
        db.add(_punch(emp.id, dt.datetime.combine(FIRST, dt.time(8, 0), fs.TZ), "IN"))
        db.add(_punch(emp.id, dt.datetime.combine(FIRST, dt.time(20, 0), fs.TZ), "OUT"))
        db.commit()
        _break_pairing(monkeypatch)
        row = _row(fs.month(SqlScreenReader(db), admin, DAY.year, DAY.month), emp.id)
        assert [(s["start"][11:16], s["end"][11:16], s["open"]) for s in row["sessions"]] == \
               [("08:00", "20:00", False)]
    finally:
        _drop(db, emp)


def test_month_counts_shift_started_before_month(db, admin):
    """Ночная смена 20:00–08:00, начавшаяся в прошлом месяце, не ломает обход границ:
    день до начала месяца в цикле пропускается. Цвет 1-го числа — по коду Табеля:
    перекрашивает только смена с ЯКОРЕМ в этом дне, чужой якорь не красит."""
    emp = _emp(db)
    try:
        start = dt.datetime.combine(PREV_LAST, dt.time(20, 0), fs.TZ)
        end = dt.datetime.combine(FIRST, dt.time(8, 0), fs.TZ)
        db.add(ScheduleShift(employee_id=emp.id, date=PREV_LAST, source="manual",
                             start_utc=start.astimezone(UTC), end_utc=end.astimezone(UTC)))
        db.add(TabelDay(employee_id=emp.id, date=FIRST, code="В"))
        db.commit()
        row = _row(fs.month(SqlScreenReader(db), admin, DAY.year, DAY.month), emp.id)
        assert row["days"][FIRST.isoformat()]["color"] == "#c3cdd9"
    finally:
        _drop(db, emp)


def test_month_whole_off_uses_default_color_when_kind_has_none(db, admin):
    """Отсутствие, закрывающее окно «Я 12» целиком, с видом без цвета: whole_off —
    дефолт #0e9aa7."""
    emp = _emp(db)
    try:
        kind = ShiftType(code="TESTOFF", name="тестовое отсутствие", kind="absence",
                         color="", doc_type="vacation_paid")
        db.add(kind)
        db.flush()
        db.add(TabelDay(employee_id=emp.id, date=DAY, code="Я", plan_minutes=720))
        a_lo = dt.datetime.combine(DAY, dt.time(8, 0), fs.TZ)
        a_hi = dt.datetime.combine(DAY, dt.time(20, 0), fs.TZ)
        db.add(ScheduleAbsence(employee_id=emp.id, kind_id=kind.id,
                               start_utc=a_lo.astimezone(UTC), end_utc=a_hi.astimezone(UTC)))
        db.commit()
        row = _row(fs.month(SqlScreenReader(db), admin, DAY.year, DAY.month), emp.id)
        assert row["days"][DAY.isoformat()]["color"] == "#0e9aa7"
    finally:
        db.rollback()
        db.execute(delete(ScheduleAbsence).where(ScheduleAbsence.employee_id == emp.id))
        db.execute(delete(TabelDay).where(TabelDay.employee_id == emp.id))
        db.execute(delete(ShiftType).where(ShiftType.code == "TESTOFF"))
        _drop(db, emp)


# ── сетка «День»: сегменты и их обрезка ──────────────────────────────────────

def test_day_grid_open_session_inside_day(db, admin):
    emp = _emp(db)
    try:
        db.add(_punch(emp.id, dt.datetime.combine(DAY, dt.time(8, 0), fs.TZ), "IN"))
        db.commit()
        row = _row(fs.day(SqlScreenReader(db), admin, DAY), emp.id)
        assert row["segments"] == [{"start": "08:00", "end": None, "open": True,
                                    "crosses_midnight": None}]
    finally:
        _drop(db, emp)


def test_day_grid_skips_open_session_beyond_day_end(db, admin):
    """Открытая сессия, начавшаяся ровно на полуночи следующего дня (23:30 → 24:00),
    в сетку дня не попадает."""
    emp = _emp(db)
    try:
        db.add(_punch(emp.id, dt.datetime.combine(DAY, dt.time(23, 30), fs.TZ), "IN"))
        db.commit()
        row = _row(fs.day(SqlScreenReader(db), admin, DAY), emp.id)
        assert row["segments"] == []
        assert [m["at"] for m in row["marks"]] == ["23:30"]
    finally:
        _drop(db, emp)


def test_day_grid_skips_session_collapsed_to_midnight(db, admin):
    """Сессия из opening-«пришёл» 23:30 (→24:00) и «ушёл» 00:15 (→00:00) после
    обрезки границами дня схлопывается в точку — сегмента нет."""
    emp = _emp(db)
    try:
        prev = DAY - dt.timedelta(days=1)
        db.add(_punch(emp.id, dt.datetime.combine(prev, dt.time(23, 30), fs.TZ), "IN"))
        db.add(_punch(emp.id, dt.datetime.combine(DAY, dt.time(0, 15), fs.TZ), "OUT"))
        db.commit()
        row = _row(fs.day(SqlScreenReader(db), admin, DAY), emp.id)
        assert row["segments"] == []
        assert [m["at"] for m in row["marks"]] == ["00:15"]
    finally:
        _drop(db, emp)


def test_day_grid_recovers_when_pairing_fails(db, admin, monkeypatch):
    """Отказ сопряжения с opening-отметкой (DomainError) — сетка показывает отметки
    дня без сессий opening-контекста."""
    emp = _emp(db)
    try:
        prev = DAY - dt.timedelta(days=1)
        db.add(_punch(emp.id, dt.datetime.combine(prev, dt.time(22, 0), fs.TZ), "OUT"))
        db.add(_punch(emp.id, dt.datetime.combine(DAY, dt.time(8, 0), fs.TZ), "IN"))
        db.add(_punch(emp.id, dt.datetime.combine(DAY, dt.time(20, 0), fs.TZ), "OUT"))
        db.commit()
        _break_pairing(monkeypatch)
        row = _row(fs.day(SqlScreenReader(db), admin, DAY), emp.id)
        assert [(s["start"], s["end"], s["open"]) for s in row["segments"]] == \
               [("08:00", "20:00", False)]
    finally:
        _drop(db, emp)


# ── карточка дня: вне трудоустройства и вне карточек периода ─────────────────

def _card_ports(emp_start: dt.date, emp_end: dt.date | None):
    return SimpleNamespace(employment=SimpleNamespace(
        employment=lambda eid, period: SimpleNamespace(start=emp_start, end=emp_end)))


def test_day_card_outside_employment():
    st = default_settings()
    period = fs.month_period(DAY.year, DAY.month)
    now = dt.datetime.now(UTC)
    before = _card_ports(DAY + dt.timedelta(days=1), None)
    assert fs._day_card("1", DAY, period, before, st, now, st.tz) == (None, None, True)
    after = _card_ports(period.start, DAY - dt.timedelta(days=1))
    assert fs._day_card("1", DAY, period, after, st, now, st.tz) == (None, None, True)


def test_day_card_day_missing_from_period_cards(monkeypatch):
    """День не нашёлся среди карточек периода — тоже «вне штата»: пустая карточка."""
    st = default_settings()
    period = fs.month_period(DAY.year, DAY.month)
    now = dt.datetime.now(UTC)
    ports = _card_ports(period.start, None)
    monkeypatch.setattr(fs, "view_period", lambda *a, **k: object())
    monkeypatch.setattr(fs, "day_views", lambda view: iter(()))
    assert fs._day_card("1", DAY, period, ports, st, now, st.tz) == (None, None, True)


# ── сетка «День»: битые настройки периода ────────────────────────────────────

def test_day_conflicts_on_corrupt_settings(db, admin):
    """Нечисловой шаг округления в сохранённой версии настроек — ValueError из
    кодека: сетка дня отвечает 409 (Conflict), а не 500."""
    payload = to_payload(default_settings())
    payload["step_minutes"] = "не-число"
    ver = EngineSettingsVersion(valid_from=FIRST, payload=payload,
                                note="битые настройки", created_by_name="тест")
    db.add(ver)
    db.commit()
    try:
        with pytest.raises(Conflict):
            fs.day(SqlScreenReader(db), admin, DAY)
    finally:
        db.rollback()
        db.execute(delete(EngineSettingsVersion).where(EngineSettingsVersion.id == ver.id))
        db.commit()
