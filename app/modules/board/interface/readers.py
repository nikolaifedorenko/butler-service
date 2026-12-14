"""Фабрики чтения и выгрузок, подключённые в bootstrap. Один объект на текущую сессию запроса."""
from __future__ import annotations

from collections.abc import Callable

from sqlalchemy.orm import Session

from app.modules.stays.ports.guest_calendar import CalendarReader

from ..application.bookings import Bookings
from ..application.guest_screen import Guests
from ..application.views import Views
from ..ports.butlers import ButlerReader
from ..ports.export import ExportOperation, ExportReader

views: Callable[[Session], Views]
butlers: Callable[[Session], ButlerReader]
guests: Callable[[Session], Guests]
bookings: Callable[[Session], Bookings]
export: Callable[[Session], ExportOperation[ExportReader[Views]]]
booking_export: Callable[[Session], ExportOperation[Bookings]]
view_export: Callable[[Session], ExportOperation[Views]]
calendar: Callable[[Session], CalendarReader]
