"""Конфигурация VAPID общая для приложения и воркера. Ключ из окружения не хранится в БД."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from app.core.config import settings

from ..domain.validation import decode_key, encode_key

_SUBJECT = re.compile(r"mailto:[^\s@]+@(?:[A-Za-z0-9-]+\.)+[A-Za-z0-9-]+")


@dataclass(frozen=True)
class VapidConfig:
    public_key: str
    private_key: ec.EllipticCurvePrivateKey = field(repr=False)
    subject: str


def push_config() -> VapidConfig | None:
    raw = settings.task_push_vapid_private_key.get_secret_value()
    subject = settings.task_push_vapid_subject
    if not raw or not _SUBJECT.fullmatch(subject):
        return None
    try:
        key = ec.derive_private_key(int.from_bytes(decode_key(raw, 32)), ec.SECP256R1())
    except ValueError:
        return None
    public_key = key.public_key().public_bytes(serialization.Encoding.X962,
                                               serialization.PublicFormat.UncompressedPoint)
    return VapidConfig(encode_key(public_key), key, subject)
