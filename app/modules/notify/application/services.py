"""Сборка задаёт зависимости до первого вызова сценариев."""
from ..ports.delivery import DeliveryServices

_services: DeliveryServices


def set_delivery_services(services: DeliveryServices) -> None:
    global _services
    _services = services


def delivery_services() -> DeliveryServices:
    return _services
