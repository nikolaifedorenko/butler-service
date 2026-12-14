"""Чтение профиля с редакцией, VIP-кодом, числом броней и связями."""
from __future__ import annotations

from ..ports.guest_reads import GuestHistory, GuestProfile
from .history import guest_led_history


def card(profile: GuestProfile) -> dict:
    return {**profile.profile(), **profile.extra(), "links": profile.links()}


def mine_guest_card(profile: GuestProfile, history: GuestHistory, employee_id: int) -> dict:
    """У батлера история проживаний содержит отрезки сопровождения и признак «вёл я»."""
    return {**card(profile), "history": guest_led_history(history, profile.id, employee_id)}
