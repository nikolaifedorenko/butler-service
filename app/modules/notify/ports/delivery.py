"""Сервисы доставки. Конфигурацию и ключи читаем при каждой операции."""
from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

from .outbox import PhotoInfo
from .transports import FileRef, Telegram


@dataclass
class NotifyConfig:
    """Параметры транспорта. Секреты — внутри процесса, наружу только маски."""

    telegram_token: str = ""
    telegram_api: str = "https://api.telegram.org"
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_security: str = "starttls"
    smtp_user: str = ""
    smtp_password: str = ""
    email_from: str = ""
    email_reply_to: str = ""
    timeout: int = 20
    # секреты, которые не расшифровались (ключ потерян или сменился) — ввести заново
    unreadable: tuple[str, ...] = ()

    @property
    def telegram_ready(self) -> bool:
        return bool(self.telegram_token.strip())

    @property
    def email_ready(self) -> bool:
        """Достаточно ли данных для письма: сервер и разрешённый отправитель."""
        return bool(self.smtp_host.strip() and self.email_from.strip())


@dataclass
class Attachment:
    """Вложение — путь к файлу, а не байты (PERF-04): Telegram получает файл потоком с диска,
    письмо читает его только при сборке. Раньше все вложения рассылки (до 10 видео по 50 МБ)
    читались в память заранее."""
    name: str
    path: FileRef
    mime: str
    photo_id: int


type EmailPart = tuple[str, bytes, str]
type Mailer = Callable[..., dict[str, tuple[int, bytes]] | None]


class SendMail(Protocol):
    def __call__(self, cfg: NotifyConfig, *, to: Sequence[str], cc: Sequence[str] = (),
                 subject: str, body: str, attachments: Sequence[EmailPart] = (),
                 mailer: Mailer | None = None) -> str:
        """Передать письмо и вернуть идентификатор подтверждённой отправки."""
        ...


class Secrets(Protocol):
    def encrypt(self, value: str) -> str: ...
    def decrypt(self, stored: str) -> tuple[str, bool]: ...
    def check_key_config(self) -> None: ...
    def rotate(self, values: Mapping[str, str]) -> dict[str, str]: ...


@dataclass(frozen=True)
class DeliveryServices:
    telegram: Callable[[str, str, int], Telegram]
    send_mail: SendMail
    attachment: Callable[[PhotoInfo], Attachment | None]
    email_parts: Callable[[Sequence[Attachment]], list[EmailPart]]
    telegram_api: Callable[[], str]
    secrets: Secrets
