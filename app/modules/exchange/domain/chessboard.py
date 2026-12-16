"""Данные шахматки и списка броней."""
from dataclasses import dataclass, field
from datetime import date

type Value = str | int
type Fields = list[tuple[str, Value]]


@dataclass
class Band:
    start: int
    end: int
    text: str
    color: str
    fields: Fields


@dataclass
class Room:
    label: str
    category: str
    bands: list[Band] = field(default_factory=list)
    off: list[tuple[int, int]] = field(default_factory=list)
    changes: str = ""


@dataclass
class Chessboard:
    days: list[date]
    rooms: list[Room]
    legend: dict[str, str]
    headings: list[str]
    bookings: list[list[Value]]
    criteria: str = ""
