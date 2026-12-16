"""Проверки Web Push данных от браузера. Здесь нет сетевого доступа."""
from __future__ import annotations

import base64
import re
from dataclasses import dataclass, field
from urllib.parse import SplitResult, urlsplit

from cryptography.hazmat.primitives.asymmetric import ec

_TOKEN = r"[A-Za-z0-9_~-][A-Za-z0-9_.:~=-]*"
_PROVIDER_PATHS = {
    "fcm.googleapis.com": re.compile(rf"/(?:fcm/send|wp)/{_TOKEN}"),
    "updates.push.services.mozilla.com": re.compile(rf"/wpush/v[12]/{_TOKEN}"),
    "web.push.apple.com": re.compile(rf"/{_TOKEN}"),
}
_WINDOWS_PUSH = re.compile(r"wns[0-9]+-[a-z0-9]+\.notify\.windows\.com")
_WINDOWS_QUERY = re.compile(r"token=(?:[A-Za-z0-9._~+=/-]|%[0-9A-Fa-f]{2})+")


@dataclass(frozen=True)
class VapidConfig:
    public_key: str
    private_key: ec.EllipticCurvePrivateKey = field(repr=False)
    subject: str


def push_endpoint(value: str) -> SplitResult:
    if not 1 <= len(value) <= 2048 or not re.fullmatch(r"[!-~]+", value) or "#" in value or "\\" in value:
        raise ValueError("invalid push endpoint")
    parts = urlsplit(value)
    host = parts.hostname
    if parts.scheme != "https" or host is None or parts.netloc != host or parts.geturl() != value:
        raise ValueError("invalid push endpoint")
    route = _PROVIDER_PATHS.get(host)
    if route and route.fullmatch(parts.path) and not parts.query:
        return parts
    if _WINDOWS_PUSH.fullmatch(host) and parts.path == "/w/" and _WINDOWS_QUERY.fullmatch(parts.query):
        return parts
    raise ValueError("untrusted push endpoint")


def encode_key(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def decode_key(value: str, size: int) -> bytes:
    if not re.fullmatch(r"[A-Za-z0-9_-]+", value) or len(value) != (size * 8 + 5) // 6:
        raise ValueError("invalid push key")
    raw = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
    if len(raw) != size or encode_key(raw) != value:
        raise ValueError("invalid push key")
    return raw


def subscription_keys(p256dh: str, auth: str) -> tuple[bytes, bytes]:
    receiver = decode_key(p256dh, 65)
    if receiver[0] != 4:
        raise ValueError("invalid push public key")
    ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), receiver)
    return receiver, decode_key(auth, 16)


def validate_subscription(endpoint: str, p256dh: str, auth: str) -> None:
    push_endpoint(endpoint)
    subscription_keys(p256dh, auth)
