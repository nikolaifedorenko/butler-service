"""Конфигурация приложения (читается из .env / переменных окружения)."""
from functools import lru_cache

from pydantic import SecretStr, model_validator

from .timezone_settings import TimezoneSettings


class Settings(TimezoneSettings):
    app_name: str = "Батлер Сервис — учёт рабочего времени"
    # Адрес PostgreSQL, по старшинству:
    #   1. DATABASE_URL — как задан;
    #   2. POSTGRES_HOST (+ POSTGRES_USER/PASSWORD/DB/PORT) — адрес собирается здесь, с
    #      экранированием: «@ : / # %» в пароле не ломают подключение.
    database_url: str = ""
    postgres_host: str = ""
    postgres_port: int = 5432
    postgres_user: str = "timetrack"
    postgres_password: str = ""
    postgres_db: str = "timetrack"
    # срок жизни сессии: 48 ч (было 14 суток) — короткое окно для украденной cookie;
    # переопределяется SESSION_TTL_HOURS
    security_origin: str = ""
    session_ttl_hours: int = 48
    cookie_name: str = "tt_session"
    # cookie с CSRF-токеном (double-submit): читается JS и передаётся в заголовке X-CSRF-Token
    csrf_cookie_name: str = "tt_csrf"
    # CSRF-защита включена; в тестах отключается (CSRF_ENABLED=0) — TestClient не имитирует браузер
    csrf_enabled: bool = True
    # ставьте 1, когда сайт работает по HTTPS: cookie будет передаваться только по TLS
    cookie_secure: bool = False
    factor_encryption_key: str = ""
    # demo-режим: разрешить менеджеру «войти как сотрудник» без пароля.
    # Включён ПО УМОЛЧАНИЮ: функция нужна
    # в повседневной работе (демонстрация интерфейса, поддержка сотрудников).
    # Отключается ALLOW_IMPERSONATION=0 на стендах, где она не нужна.
    allow_impersonation: bool = True
    # читать IP клиента (rate-limit входа) из X-Forwarded-For — включать ТОЛЬКО
    # за своим доверенным reverse-proxy, иначе заголовок подделывается клиентом.
    trust_proxy_headers: bool = False
    # CSP в режиме Report-Only (браузер предупреждает в консоли, но не блокирует) —
    # для осторожного раскатывания; 0 — полноценный блокирующий режим.
    csp_report_only: bool = False
    # наблюдаемость: JSON-лог запросов (метод/путь/статус/длительность/request-id)
    # вместо человечного; для прода за прокси (uvicorn --no-access-log в compose)
    log_json: bool = False
    # /metrics (Prometheus): по умолчанию выключен — метрики не должны быть публичными
    metrics_enabled: bool = False
    # 1 — воркер при старте сам мигрирует схему и готовит данные (локально, демо-compose);
    # 0 — только сверяет ревизию: миграции делает отдельный шаг python -m app.bootstrap.migrate
    migrate_on_start: bool = True
    # Swagger /api/docs и схема /api/openapi.json; в проде 0 — полная карта API без входа
    # облегчает разведку. Схему для разработки отдаёт tools/export_openapi.py.
    api_docs: bool = True
    # семантическая версия приложения: bump при релизе (тег + запись в CHANGELOG.md)
    app_version: str = "1.0.0-rc.1"
    # фоновая работа выполняется воркером очереди задач (модуль jobs, app/bootstrap/jobs_worker.py):
    # досоздание наступивших смен и автозакрытие ночных отчётов в 08:00 (задача night_sync с периодом
    # night_sync_seconds), доотправка уведомлений, чистка медиа. В GET-запросах этого нет.
    # воркер очереди задач (модуль jobs, app/bootstrap/jobs_worker.py): как часто опрашивать очередь
    # и на какой срок задача закрепляется за воркером (дольше — вернётся в очередь)
    jobs_poll_seconds: int = 5
    jobs_lease_seconds: int = 900
    night_sync_seconds: int = 60
    # сервис PDF (контейнер Gotenberg): адрес вида http://gotenberg:3000; пусто — PDF недоступен,
    # DOCX и Excel работают
    gotenberg_url: str = ""
    gotenberg_timeout_seconds: float = 60.0
    # пустая база: DEMO_SEED=1 — демо-сотрудники с паролем DEMO_PASSWORD (локально, тесты, сценарии);
    # иначе только справочники и администратор admin с паролем ADMIN_PASSWORD
    demo_password: str = ""
    demo_seed: bool = False
    admin_password: str = ""
    # адрес Telegram Bot API (корпоративный прокси); из UI не меняется — иначе токен бота
    # уходит на любой хост. Пусто — сохранённый или api.telegram.org
    notify_telegram_api: str = ""
    # ключ Fernet шифрования секретов уведомлений в БД (токен бота, пароль SMTP);
    # "новый,старый" — смена ключа
    telegram_webhook_secret: SecretStr = SecretStr("")
    notify_secret_key: str = ""
    # Web Push для задач: 32 байта закрытого ключа P-256 в base64url и контакт VAPID.
    task_push_vapid_private_key: SecretStr = SecretStr("")
    task_push_vapid_subject: str = ""

    @model_validator(mode="after")
    def _resolve_database_url(self) -> Settings:
        if not self.database_url:
            if not self.postgres_host:
                raise ValueError("База данных не задана: укажите POSTGRES_HOST (и POSTGRES_USER, "
                                 "POSTGRES_PASSWORD, POSTGRES_DB) или DATABASE_URL")
            self.database_url = postgres_url(self)
        if not self.database_url.startswith("postgresql"):
            raise ValueError("Поддерживается только PostgreSQL: DATABASE_URL должен начинаться "
                             "с postgresql+psycopg2://")
        return self


def postgres_url(s: Settings) -> str:
    """postgresql+psycopg2://… из POSTGRES_*. Строку собирает сам SQLAlchemy (URL.create):
    экранирование всегда то, которое разбирает установленная версия — ручной quote() имя
    базы на одних версиях раскодировался, на других нет (CI, Python 3.10)."""
    from sqlalchemy.engine import URL

    return URL.create("postgresql+psycopg2", username=s.postgres_user,
                      password=s.postgres_password or None, host=s.postgres_host,
                      port=s.postgres_port, database=s.postgres_db
                      ).render_as_string(hide_password=False)


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
