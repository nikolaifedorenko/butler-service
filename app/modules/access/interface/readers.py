"""Чтение плана личного кабинета. Реализация подключается в bootstrap."""
from collections.abc import Callable

from sqlalchemy.orm import Session

from app.modules.timesheet.ports.calculations import PlanReader

plan: Callable[[Session], PlanReader]
