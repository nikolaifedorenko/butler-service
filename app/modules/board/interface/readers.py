"""Фабрики чтения, подключённые в bootstrap. Один объект на текущую сессию запроса."""
from __future__ import annotations

from collections.abc import Callable

from sqlalchemy.orm import Session

from ..application.bookings import Bookings
from ..application.guest_screen import Guests
from ..application.views import Views
from ..ports.butlers import ButlerReader
from ..ports.export import ExportReader

views: Callable[[Session], Views]
butlers: Callable[[Session], ButlerReader]
guests: Callable[[Session], Guests]
bookings: Callable[[Session], Bookings]
export: Callable[[Session], ExportReader[Views]]
