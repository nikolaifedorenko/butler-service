"""Фабрика чтения экранов времени для сессии запроса. Реализация задаётся в bootstrap."""
from collections.abc import Callable

from sqlalchemy.orm import Session

from ..ports.calculations import CalendarReader, PunchReaders
from ..ports.grid import ScheduleStore
from ..ports.screens import ScreenReader
from ..ports.shift_dictionary import ShiftDictionary

shift_dictionary: Callable[[Session], ShiftDictionary]
screens: Callable[[Session], ScreenReader]
calendar: Callable[[Session], CalendarReader]
punches: Callable[[Session], PunchReaders]
schedule: Callable[[Session], ScheduleStore]
