"""Shared read shapes for the reservation card and edit document."""

from app.core.schemas import ApiModel


class ReservationCompanionOut(ApiModel):
    kind: str
    description: str


class ReservationLogisticsOut(ApiModel):
    kind: str
    date: str | None
    time: str
    description: str


class ReservationEscortOut(ApiModel):
    declined: bool
    reasons: list[str]
    required_nights: int
    rule_reasons: list[str]


class ReservationVipCodeOut(ApiModel):
    id: int
    code: str
    title: str
    archived: bool
