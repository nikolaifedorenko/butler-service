"""Подключение расчётов к сессии запроса для Табеля и модулей-потребителей."""
from __future__ import annotations

import datetime as dt
from collections.abc import Callable

from sqlalchemy.orm import Session

from app.core.auth import Principal
from app.core.manifest import overview_checks
from app.core.permissions import has_perm, principal_permissions
from app.modules.people.ports.employment import EmploymentStore

from .adapters.block_assignments import BlockIndex
from .adapters.factory import build_ports
from .adapters.settings_codec import from_payload as from_payload
from .adapters.settings_codec import to_payload as to_payload
from .adapters.sql_absence_records import absence_records as absence_records
from .adapters.sql_batch_transaction import batch_transaction as batch_transaction
from .adapters.sql_calendar_store import calendar_store as calendar_store
from .adapters.sql_card_history import card_history as card_history
from .adapters.sql_closings import closed_periods as closed_periods
from .adapters.sql_closings import lock_period_settings as lock_period_settings
from .adapters.sql_cycles import SqlScheduleConfig, lock_employee_inputs
from .adapters.sql_engine_records import engine_records as engine_records
from .adapters.sql_entries import SqlBankEntries
from .adapters.sql_mark_store import mark_store as mark_store
from .adapters.sql_screens import (
    day_code_colors,
    day_code_rows,
    emp_brief,
    period_employees,
)
from .adapters.sql_settings import SCOPE_GROUPS as SCOPE_GROUPS
from .adapters.sql_settings import SqlSettingsAdapter
from .adapters.sql_settings import base_version as base_version
from .application.absence_statement import AbsencePorts
from .application.doublepay_edit import CalendarPorts
from .application.employee_card import CardPorts
from .application.engine_common import now_utc
from .application.engine_settings import SettingsPorts
from .application.mgmt_screen import ManagementPorts
from .application.punches import PunchPorts
from .application.statement_kinds import statement_kind_exists
from .ports.calculations import BankEntries
from .ports.engine import EnginePorts
from .ports.grid import ScheduleConfig
from .ports.settings import SettingsPort

__all__ = [
    "SqlBankEntries", "bank_store", "day_code_colors", "day_code_rows",
    "emp_brief", "engine_ports", "lock_employee_inputs", "period_employees",
    "employment_store", "schedule_config", "set_employment_store",
]


def bank_store(db: Session) -> BankEntries:
    return SqlBankEntries(db)


def engine_ports(db: Session, principal: Principal | None = None, now: dt.datetime | None = None) -> EnginePorts:
    """Единый момент для портов запроса и имя исполнителя для аудита закрытий."""
    return build_ports(db, now or now_utc(), getattr(principal, "name", "") if principal else "")


_periods: Callable[[Session], EmploymentStore]


def set_employment_store(factory: Callable[[Session], EmploymentStore]) -> None:
    global _periods
    _periods = factory


def employment_store(db: Session) -> EmploymentStore:
    """Периоды кадрового модуля в текущей операции табеля."""
    return _periods(db)


def schedule_config(db: Session, index: BlockIndex | None = None) -> ScheduleConfig:
    return SqlScheduleConfig(db, index)


def settings_reader(db: Session) -> SettingsPort:
    return SqlSettingsAdapter(db)


def staff_config(db: Session, employee_ids: list[int]) -> ScheduleConfig:
    return schedule_config(db, BlockIndex.load(db, employee_ids))


def calendar_ports(db: Session) -> CalendarPorts:
    return CalendarPorts(calendar_store(db), batch_transaction(db))


def card_ports(db: Session) -> CardPorts:
    return CardPorts(card_history(db), schedule_config(db))


def absence_ports(db: Session) -> AbsencePorts:
    return AbsencePorts(
        records=absence_records(db), config=schedule_config(db),
        statement_exists=lambda code: statement_kind_exists(db, code),
        code_rows=lambda day: day_code_rows(db, day), code_colors=lambda: day_code_colors(db),
    )


def punch_ports(db: Session) -> PunchPorts:
    return PunchPorts(
        marks=mark_store(db), employment=lambda: employment_store(db), settings=settings_reader(db),
        engine=lambda principal: engine_ports(db, principal), code_rows=lambda day: day_code_rows(db, day),
        has_perm=lambda principal, key: has_perm(db, principal, key),
        permissions=lambda principal: principal_permissions(db, principal), operation=batch_transaction(db),
    )


def management_ports(db: Session) -> ManagementPorts:
    return ManagementPorts(
        operation=batch_transaction(db), engine=lambda principal, at: engine_ports(db, principal, at),
        employees=lambda start, end, ids: period_employees(db, start, end, ids), brief=emp_brief,
        permissions=lambda principal: principal_permissions(db, principal),
        lock_inputs=lambda ids: lock_employee_inputs(db, ids),
    )


def settings_ports(db: Session) -> SettingsPorts:
    return SettingsPorts(
        operation=batch_transaction(db), records=engine_records(db), config=schedule_config(db),
        settings=settings_reader(db), base_version=lambda day: base_version(db, day),
        staff_config=lambda ids: staff_config(db, ids), employees=lambda start, end: period_employees(db, start, end),
        closed_periods=lambda period: closed_periods(db, period),
        lock_settings=lambda: lock_period_settings(db, exclusive=True), overview_checks=lambda: overview_checks(db),
        scope_groups=SCOPE_GROUPS, decode=lambda payload, strict: from_payload(payload, strict_step=strict),
        encode=to_payload,
    )
