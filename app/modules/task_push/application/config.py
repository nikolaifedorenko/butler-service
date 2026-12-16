"""Зависимости доставки Web Push для запросов и очереди."""
from ..ports.delivery import PushClient, PushServices

_services: PushServices


def set_push_services(services: PushServices) -> None:
    global _services
    _services = services


def push_config() -> PushClient | None:
    return _services.client()


def validate_subscription(endpoint: str, p256dh: str, auth: str) -> None:
    _services.validate(endpoint, p256dh, auth)
