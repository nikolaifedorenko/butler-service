"""Адресная отправка без помещения секретов в очередь рассылок."""

import smtplib
import ssl
from email.message import EmailMessage
from urllib.parse import urlsplit

from app.core.operation import Commit
from app.modules.notify.application import NotifyConfig, load_config
from app.modules.notify.application.services import delivery_services

from ..ports.grants import DeliveryError


def secure_mailer(cfg: NotifyConfig, msg: EmailMessage) -> dict[str, tuple[int, bytes]]:
    context = ssl.create_default_context()
    server: smtplib.SMTP
    if cfg.smtp_security == "ssl":
        server = smtplib.SMTP_SSL(cfg.smtp_host, cfg.smtp_port, timeout=cfg.timeout, context=context)
    elif cfg.smtp_security == "starttls":
        server = smtplib.SMTP(cfg.smtp_host, cfg.smtp_port, timeout=cfg.timeout)
    else:
        raise DeliveryError()
    with server:
        if cfg.smtp_security == "starttls":
            server.starttls(context=context)
        if cfg.smtp_user:
            server.login(cfg.smtp_user, cfg.smtp_password)
        return server.send_message(msg)


class Delivery:
    def __init__(self, db: Commit):
        self.db = db

    def send_email(self, address: str, link: str) -> None:
        try:
            cfg = load_config(self.db)
            if cfg.email_ready and cfg.smtp_security in ("ssl", "starttls"):
                delivery_services().send_mail(
                    cfg, to=[address], subject="Батлер Сервис — доступ", body=link, mailer=secure_mailer
                )
                return
        except Exception:
            pass
        raise DeliveryError()

    def send_telegram(self, chat_id: int, code: str) -> None:
        try:
            cfg = load_config(self.db)
            if chat_id > 0 and cfg.telegram_ready and cfg.telegram_api.startswith("https://"):
                delivery_services().telegram(cfg.telegram_token, cfg.telegram_api, cfg.timeout).send_message(
                    chat_id, code
                )
                return
        except Exception:
            pass
        raise DeliveryError()


def link(origin: str, purpose: str, token: str) -> str:
    url = urlsplit(origin)
    if (
        url.scheme != "https"
        or not url.hostname
        or url.username is not None
        or url.path not in ("", "/")
        or url.query
        or url.fragment
        or "\\" in origin
    ):
        raise ValueError("Требуется HTTPS-адрес приложения")
    return f"https://{url.netloc}/#{purpose}={token}"
