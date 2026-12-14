"""Фабрика чтения экранов времени для сессии запроса. Реализация задаётся в bootstrap."""
from collections.abc import Callable

from sqlalchemy.orm import Session

from ..ports.calculations import CalendarReader, PunchReaders
from ..ports.screens import ScreenReader

screens: Callable[[Session], ScreenReader]
calendar: Callable[[Session], CalendarReader]
punches: Callable[[Session], PunchReaders]
