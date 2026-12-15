"""Модели ответов модуля «Табло».

Шахматка опускает поля, которых нет в выбранном уровне видимости (§8).
В карточке брони закрытые поля присутствуют со значением ``None``.
"""
from __future__ import annotations

import datetime as dt
from typing import Annotated, Any, Literal

from pydantic import Field, JsonValue, StrictInt

from app.core.schemas import ApiModel
from app.modules.guests.application.guest_schemas import GuestCardOut, GuestPrefOut  # noqa: F401
from app.modules.stays.application.guest_events import EventKind, Presence
from app.modules.stays.application.reservation_read_schemas import (
    ReservationCompanionOut,
    ReservationEscortOut,
    ReservationLogisticsOut,
    ReservationVipCodeOut,
)

JsonDict = dict[str, Any]


class BookingLabelOut(ApiModel):
    title: str
    color: str


class BoardSpanOut(ApiModel):
    start: dt.date
    end: dt.date
    start_pos: StrictInt
    end_pos: StrictInt


class OccupancyBarOut(BoardSpanOut):
    reservation_id: int
    seg_index: int
    unit_id: int | None
    category_id: int
    status: str
    early: bool
    late: bool
    guests_count: int
    overbooked: bool
    mine: bool = False                     # в ответе присутствует только у батлера


class BoardMainGuestOut(ApiModel):
    guest: str
    start: dt.date = Field(alias="from")
    end: dt.date = Field(alias="to")


class NamesBarOut(OccupancyBarOut):
    number: str
    label: BookingLabelOut | None
    main_guest: str
    mains: list[BoardMainGuestOut]
    special: bool
    vip_code: str
    butlers_today: list[str]


class FullBarOut(NamesBarOut):
    customer: str
    paid_category_id: int
    note: str
    escort_mode: str
    fields: dict[str, JsonValue]


class BoardUnitLabelOut(ApiModel):
    start: dt.date = Field(alias="from")
    label: str


class BoardUnitCategoryOut(ApiModel):
    start: dt.date = Field(alias="from")
    category_id: int
    code: str


class BoardUnitOut(ApiModel):
    unit_id: int
    label: str
    labels: list[BoardUnitLabelOut]
    category_id: int
    category: str
    categories: list[BoardUnitCategoryOut]
    group_path: list[int]
    group: str
    floor: str
    flags: list[int]
    load: float
    off: list[tuple[dt.date, dt.date, Literal["absent", "filtered"]]]


class BoardHoldOut(BoardSpanOut):
    id: int
    unit_id: int
    kind: Literal["ooo"]
    start_half: Literal["AM", "PM"]
    end_half: Literal["AM", "PM"]
    version: int
    title: str


class BoardBlockOut(BoardSpanOut):
    block_id: int
    category_id: int
    slot: int
    unit_id: int
    title: str


class BoardWarningOut(ApiModel):
    kind: str
    reservation_ids: list[int]
    text: str


class UnitsBoardBaseOut(ApiModel):
    days: list[dt.date]
    units: list[BoardUnitOut]
    holds: list[BoardHoldOut]
    blocks: list[BoardBlockOut]
    warnings: list[BoardWarningOut]


class OccupancyBoardOut(UnitsBoardBaseOut):
    visibility: Literal["occupancy"]
    bars: list[OccupancyBarOut]


class NamesBoardOut(UnitsBoardBaseOut):
    visibility: Literal["names"]
    bars: list[NamesBarOut]


class FullBoardOut(UnitsBoardBaseOut):
    visibility: Literal["full"]
    bars: list[FullBarOut]


UnitsBoardOut = Annotated[OccupancyBoardOut | NamesBoardOut | FullBoardOut, Field(discriminator="visibility")]


class CardSegmentOut(ApiModel):
    index: int
    start: dt.date
    end: dt.date
    unit_id: int | None
    unit: str | None


class CardRelativeOut(ApiModel):
    guest_id: int
    title: str
    name: str


class CardOccupantOut(ApiModel):
    guest_id: int
    guest: str
    special: bool
    date_from: dt.date
    date_to: dt.date
    role: str
    relatives: list[CardRelativeOut]


class CardPreferenceOut(ApiModel):
    met: bool | None
    partial: bool
    title: str


class CardButlerOut(ApiModel):
    employee_id: int
    name: str
    guest_ids: list[int]
    line_id: int | None
    overnight: bool


class CardCoverageWarningOut(ApiModel):
    kind: str
    employee_id: int | None
    text: str


class CardCoverageOut(ApiModel):
    day: dt.date
    butlers: list[CardButlerOut]
    warnings: list[CardCoverageWarningOut]



class ReservationCardOut(ApiModel):
    """Карточка брони; состав полей по уровню видимости, остальное — как в документе брони."""

    id: int
    version: int
    number: str
    status: str
    status_title: str
    check_in: dt.date
    check_out: dt.date
    early: bool
    late: bool
    category: str
    paid_category: str
    paid_category_id: int
    upgrade: str
    label: BookingLabelOut | None
    customer: str | None                    # заказчик, примечание, поля, спутники и логистика — только полный уровень
    note: str | None
    escort_mode: str
    escort: ReservationEscortOut
    vip_code: ReservationVipCodeOut | None
    pref: CardPreferenceOut | None
    group_id: int | None
    fields: dict[str, JsonValue] | None
    segments: list[CardSegmentOut]
    occupants: list[CardOccupantOut]
    companions: list[ReservationCompanionOut] | None
    logistics: list[ReservationLogisticsOut] | None
    coverage: list[CardCoverageOut]
    mine: bool | None                        # только батлеру: своя ли бронь


class ReservationHistoryOut(ApiModel):
    action: str
    actor: str
    title: str
    ts: str
    diff: JsonDict


class GuestFullCardOut(GuestCardOut):
    """Карточка гостя целиком — с историей проживаний."""

    stays: list[GuestStayOut]
    editable: bool


class ButlersBoardOut(ApiModel):
    days: list[str]
    limit: float
    rows: list[JsonDict]


class DayTotalsOut(ApiModel):
    """Итоги табло. Уровень «загрузка» (без данных гостей) видит только первые пять."""

    arrivals: int
    departures: int
    in_house: int
    no_show: int
    overbooked: int
    covered: int | None
    declined: int | None
    need_replacement: int | None
    not_required: int | None
    special: int | None
    uncovered: int | None


class DayBoardOut(ApiModel):
    """Табло дня; в строках броней поля зависят от уровня видимости (§8)."""

    date: str
    visibility: str
    arrivals: list[JsonDict]
    departures: list[JsonDict]
    in_house: list[JsonDict]
    no_show: list[JsonDict]
    attention: list[JsonDict]
    totals: DayTotalsOut


class OccupancyOut(ApiModel):
    days: list[str]
    nodes: list[JsonDict]
    total: JsonDict


class GuestEventPersonOut(ApiModel):
    guest_id: int
    name: str
    status: Presence
    unit: str | None
    reservation_id: int | None
    vip_code: str | None
    special: bool | None


class GuestEventOut(ApiModel):
    id: str
    date: dt.date
    kind: EventKind
    title: str
    people: list[GuestEventPersonOut]


class GuestEventVipCodeOut(ApiModel):
    id: int
    code: str


class GuestEventFiltersOut(ApiModel):
    guest_details: bool
    vip_codes: list[GuestEventVipCodeOut]


class GuestEventsOut(ApiModel):
    month: dt.date
    today: dt.date
    filters: GuestEventFiltersOut
    events: list[GuestEventOut]


class MineAnniversaryGuestOut(ApiModel):
    guest_id: int
    name: str


class MineAnniversaryOut(ApiModel):
    """Годовщина пары с гостями, которых ведёт батлер."""

    guests: list[MineAnniversaryGuestOut]


class MineTodayOut(ApiModel):
    date: str
    reservations: list[JsonDict]
    anniversaries: list[MineAnniversaryOut]


class MineMonthLoadOut(ApiModel):
    day: str
    guests: int
    level: str
    value: float


class MineMonthOut(ApiModel):
    days: list[str]
    limit: float
    load: list[MineMonthLoadOut]
    rows: list[JsonDict]
    absences: list[str]                 # даты отсутствия по Графику


class MineGuestRowOut(ApiModel):
    guest_id: int
    name: str
    special: bool
    vip_code: str
    stays: int
    last_stay: str | None
    next_stay: str | None


class MineGuestsOut(ApiModel):
    total: int
    rows: list[MineGuestRowOut]


class MineGuestCardOut(GuestCardOut):
    """Профиль своего гостя и история проживаний с тем, кто его вёл."""

    history: list[JsonDict]


class BookingRowOut(ApiModel):
    id: int
    number: str
    status: str
    status_title: str
    check_in: str
    check_out: str
    nights: int
    early: bool
    late: bool
    category: str
    unit: str
    upgrade: str
    main_guest: str
    special: bool
    vip_code: str
    escort_mode: str
    label: BookingLabelOut | None
    butlers: list[str]
    created_at: str


class BookingListOut(ApiModel):
    total: int
    rows: list[BookingRowOut]


class LinkedGuestOut(ApiModel):
    guest_id: int
    name: str
    label: str


class LinkedGuestsOut(ApiModel):
    guests: list[LinkedGuestOut]
    partial: bool


class GuestPickOut(ApiModel):
    """Гость в подборе. Телефон и дата рождения доступны с полным профилем."""

    id: int
    last_name: str
    first_name: str
    middle_name: str
    special: bool
    vip_code_id: int | None
    vip_code: str
    short: str
    phone: str | None = None
    birth_date: dt.date | None = None


class GuestTabRowOut(ApiModel):
    id: int
    name: str
    special: bool
    vip_code: str
    vip_code_archived: bool
    gender: str
    phone: str
    last_stay: str | None
    stays: int


class GuestTabOut(ApiModel):
    total: int
    rows: list[GuestTabRowOut]


class GuestStayOut(ApiModel):
    reservation_id: int
    number: str
    role: str
    status: str
    status_title: str
    date_from: str
    date_to: str
    units: list[str]
    butlers: list[str]


class FamilyPersonOut(ApiModel):
    id: int
    name: str
    gender: str
    special: bool
    vip_code: str
    phone: str | None                     # телефон и дата рождения — только полный уровень
    birth_date: str | None
    can_open_card: bool
    editable: bool


class FamilyLinkOut(ApiModel):
    id: int
    kind: str
    a: int
    b: int
    former: bool
    marriage_start: dt.date | None
    marriage_end: dt.date | None
    editable: bool


class FamilyKinOut(ApiModel):
    person_id: int
    title: str
    degree: int
    via_former: bool = False        # родство только через бывший брак / бывший союз


class FamilyOut(ApiModel):
    people: list[FamilyPersonOut]
    parents: list[tuple[int, int]]              # [ребёнок, родитель]
    spouses: list[tuple[int, int, bool]]        # [a, b, бывшие]
    partners: list[tuple[int, int, bool]] = []  # [a, b, бывшие]
    links: list[FamilyLinkOut]
    kin: list[FamilyKinOut]
