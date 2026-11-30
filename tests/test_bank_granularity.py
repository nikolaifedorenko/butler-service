"""Смена гранулярности периода (RUL-PERIOD-GRANULARITY, R36) не теряет банк часов.

Предыдущий период цепочки — тот, что кончается накануне начала текущего, а не
«предыдущий период новой гранулярности»: после month → half_month закрытия 16.09
нет (закрыт весь сентябрь), после half_month → month строка с началом 01.09 — это
первая половина, а банк несёт вторая. Раньше opening() искал по началу периода и
молча брал 0 или банк не той половины.

Что проверяется:
  * month → half_month: банк сентября переходит в первую половину октября;
  * half_month → month: банк второй половины сентября переходит в октябрь,
    банк первой половины — нет;
  * незакрытая вторая половина не считается «предыдущий закрыт» для октября;
  * смену гранулярности не с 1-го числа публиковать нельзя.
"""
from __future__ import annotations

import dataclasses
import datetime as dt

import pytest
from sqlalchemy import delete, select

from app.modules.people.application import Employee
from app.modules.timesheet.adapters.orm import EngineSettingsVersion, PeriodClosing, TabelDay
from app.modules.timesheet.adapters.settings_codec import to_payload
from app.modules.timesheet.adapters.sql_bank import SqlBankAdapter
from app.modules.timesheet.adapters.sql_closings import SqlSettlementStore
from app.modules.timesheet.application.close_period import close_period
from app.modules.timesheet.application.engine_common import engine_ports
from app.modules.timesheet.application.months import half_month_period, month_period
from app.modules.timesheet.application.view_period import view_period
from app.modules.timesheet.domain.settings.defaults import default_settings
from app.modules.timesheet.domain.settings.types import GRANULARITY_HALF_MONTH, GRANULARITY_MONTH
from app.modules.timesheet.domain.types.entities import OpeningBank

SEP, OCT = month_period(2028, 9), month_period(2028, 10)
NOTE = "granularity guard"


class _Settings:
    """Порт настроек с заданной гранулярностью — версии в БД не нужны."""

    def __init__(self, granularity: str):
        self.st = dataclasses.replace(default_settings(), period_granularity=granularity)

    def load(self, period):
        return self.st


@pytest.fixture
def emp(db):
    e = next(e for e in db.scalars(select(Employee)) if "Иванов" in e.display_name)
    yield e
    db.rollback()
    db.execute(delete(PeriodClosing).where(PeriodClosing.employee_id == e.id,
                                           PeriodClosing.period_start >= SEP.start,
                                           PeriodClosing.period_start <= OCT.end))
    db.commit()


def _closed(db, emp, period, bank_minutes: int) -> None:
    db.add(PeriodClosing(employee_id=emp.id, period_start=period.start, period_end=period.end,
                         closing_bank_minutes=bank_minutes, revision=1))
    db.commit()


def test_month_to_half_month_carries_september_bank(db, emp):
    _closed(db, emp, SEP, 120)
    first_half = half_month_period(2028, 10, 1)
    assert SqlBankAdapter(db).opening(str(emp.id), first_half) == OpeningBank(minutes=120, step_minutes=60)
    state = SqlSettlementStore(db, _Settings(GRANULARITY_HALF_MONTH), "test").period_state(
        str(emp.id), first_half)
    assert state.previous_closed


def test_half_month_to_month_carries_second_half_bank(db, emp):
    _closed(db, emp, half_month_period(2028, 9, 1), 180)
    _closed(db, emp, half_month_period(2028, 9, 2), 480)
    assert SqlBankAdapter(db).opening(str(emp.id), OCT) == OpeningBank(minutes=480, step_minutes=60)


def test_half_month_to_month_rounds_bank_using_step_of_adjacent_closing(db, emp):
    previous = half_month_period(2028, 9, 2)
    payload = to_payload(default_settings())
    versions = [
        EngineSettingsVersion(valid_from=start, payload=payload | {"period_granularity": mode, "step_minutes": step})
        for start, mode, step in ((SEP.start, GRANULARITY_HALF_MONTH, 60),
                                  (previous.start, GRANULARITY_HALF_MONTH, 15),
                                  (OCT.start, GRANULARITY_MONTH, 60))
    ]
    days = [TabelDay(employee_id=emp.id, date=OCT.start.replace(day=day), code="В")
            for day in range(1, OCT.end.day + 1)]
    db.add_all([*versions, *days, PeriodClosing(employee_id=emp.id, period_start=previous.start,
                                               period_end=previous.end, closing_bank_minutes=75, step_minutes=15)])
    db.commit()
    try:
        now = dt.datetime(2028, 11, 1, tzinfo=dt.UTC)
        ports = engine_ports(db, None, now)
        for operation in (view_period, close_period):
            result = operation(str(emp.id), OCT, now, ports).settle
            assert result.bank_open_minutes == 75
            assert result.bank_open_normalized_minutes == 60
        snapshot = ports.store.closing_inputs(str(emp.id), OCT)
        assert snapshot is not None and snapshot.previous_step_minutes == 15
    finally:
        for row in (*versions, *days):
            db.delete(row)
        db.commit()


def test_open_second_half_blocks_october(db, emp):
    """Закрыта только первая половина сентября: октябрь закрывать рано."""
    _closed(db, emp, half_month_period(2028, 9, 1), 180)
    state = SqlSettlementStore(db, _Settings(GRANULARITY_MONTH), "test").period_state(str(emp.id), OCT)
    assert not state.previous_closed
    assert SqlBankAdapter(db).opening(str(emp.id), OCT) is None


def test_granularity_change_only_from_first_of_month(admin_client, db):
    from app.modules.timesheet.application.catalog import EngineSettingsVersion

    got = admin_client.get("/api/engine-settings").json()
    payload = got["active"]["payload"]
    other = (GRANULARITY_MONTH if payload.get("period_granularity") == GRANULARITY_HALF_MONTH
             else GRANULARITY_HALF_MONTH)
    first = (dt.date.today().replace(day=1) + dt.timedelta(days=400)).replace(day=1)
    body = {"payload": payload | {"period_granularity": other}, "note": NOTE}
    try:
        r = admin_client.put("/api/engine-settings",
                             json=body | {"valid_from": first.replace(day=16).isoformat()})
        assert r.status_code == 422 and "1-го числа" in r.json()["detail"], r.text
        r = admin_client.put("/api/engine-settings", json=body | {"valid_from": first.isoformat()})
        assert r.status_code == 200, r.text
        # та же гранулярность — дата любая (обычная правка настроек)
        r = admin_client.put("/api/engine-settings", json={
            "payload": payload, "note": NOTE, "valid_from": first.replace(day=20).isoformat()})
        assert r.status_code == 422, r.text      # 20-е после смены на other — снова смена
    finally:
        db.execute(delete(EngineSettingsVersion).where(EngineSettingsVersion.note == NOTE))
        db.commit()


@pytest.mark.parametrize(("day", "status"), [(16, 422), (20, 200)])
def test_publication_preserves_mode_across_planned_midmonth_version(admin_client, db, day, status):
    from app.modules.timesheet.application.catalog import EngineSettingsVersion

    first = (dt.date.today().replace(day=1) + dt.timedelta(days=500)).replace(day=1)
    midmonth = first.replace(day=day)
    payload = admin_client.get("/api/engine-settings").json()["active"]["payload"]
    other = GRANULARITY_MONTH if payload["period_granularity"] == GRANULARITY_HALF_MONTH else GRANULARITY_HALF_MONTH
    try:
        planned = admin_client.put("/api/engine-settings", json={
            "valid_from": midmonth.isoformat(), "payload": payload, "note": NOTE,
        })
        assert planned.is_success, planned.text
        change = admin_client.put("/api/engine-settings", json={
            "valid_from": first.isoformat(), "payload": payload | {"period_granularity": other}, "note": NOTE,
        })
        assert change.status_code == status, change.text
        if status == 422:
            assert midmonth.strftime("%d.%m.%Y") in change.json()["detail"]
    finally:
        db.execute(delete(EngineSettingsVersion).where(EngineSettingsVersion.note == NOTE))
        db.commit()
