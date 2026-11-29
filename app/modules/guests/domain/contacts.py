"""Представление контактных данных гостя."""
from __future__ import annotations


def format_phone(phone: str) -> str:
    if phone.startswith("+7") and len(phone) == 12:
        return f"+7 {phone[2:5]} {phone[5:8]}-{phone[8:10]}-{phone[10:12]}"
    return phone
