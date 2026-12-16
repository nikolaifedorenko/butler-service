"""Сборка для прямого вызова экспорта в тестах без сервера."""
import pytest


@pytest.fixture(scope="session", autouse=True)
def _exchange_formats() -> None:
    """Прямые вызовы экспорта в тестах до запуска приложения."""
    from app.modules.exchange.composition import configure

    configure()
