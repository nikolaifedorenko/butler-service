"""Имитация транспорта. Наружу не уходит ни одного запроса."""

import ssl
import unittest
from email.message import EmailMessage
from types import SimpleNamespace
from unittest.mock import patch

from app.modules.access.adapters import delivery
from app.modules.access.ports.grants import DeliveryError
from app.modules.notify.application import NotifyConfig


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        self.cfg = NotifyConfig(telegram_token="synthetic", email_from="from@example.org", smtp_host="example.org")
        self.transport = delivery.Delivery(None)
        self.enterContext(patch.object(delivery, "load_config", return_value=self.cfg))

    def test_no_unsafe_transport(self):
        self.cfg.smtp_security = "none"
        self.cfg.telegram_api = "http://example.org"
        with self.assertRaises(DeliveryError):
            self.transport.send_email("employee@example.org", "test")
        for chat in (1, -1):
            with self.assertRaises(DeliveryError):
                self.transport.send_telegram(chat, "test")
        with self.assertRaises(DeliveryError):
            delivery.secure_mailer(self.cfg, EmailMessage())

    def test_no_transport_details_in_exception(self):
        def fail(*args, **kwargs):
            raise OSError("synthetic information")

        services = SimpleNamespace(telegram=fail, send_mail=fail)
        with patch.object(delivery, "delivery_services", return_value=services):
            for operation, target in (
                (self.transport.send_email, "employee@example.org"),
                (self.transport.send_telegram, 12),
            ):
                with self.assertRaises(DeliveryError) as error:
                    operation(target, "synthetic")
                self.assertNotIn("synthetic", str(error.exception))
                self.assertIsNone(error.exception.__context__)

    def test_successful_delivery(self):
        messages = []

        def send_mail(cfg, *, to, subject, body, mailer):
            messages.append((to[0], body))

        class Bot:
            def send_message(self, chat_id, text):
                messages.append((chat_id, text))

        services = SimpleNamespace(telegram=lambda *args: Bot(), send_mail=send_mail)
        with patch.object(delivery, "delivery_services", return_value=services):
            self.transport.send_email("employee@example.org", "synthetic")
            self.transport.send_telegram(123, "test")
        self.assertEqual(messages, [("employee@example.org", "synthetic"), (123, "test")])

    def test_mail_verifies_server_identity_before_login(self):
        events = []
        for security in ("ssl", "starttls"):
            self.cfg.smtp_security = security
            self.cfg.smtp_user = "synthetic" if security == "ssl" else ""
            events.clear()

            class Server:
                def __init__(self, *args, context=None, **kwargs):
                    if context is not None:
                        self.starttls(context=context)

                def __enter__(self):
                    return self

                def __exit__(self, *args):
                    pass

                def starttls(self, *, context):
                    events.append((context.check_hostname, context.verify_mode))

                def login(self, *args):
                    events.append("login")

                def send_message(self, msg):
                    events.append("sent")
                    return {}

            with patch.multiple(delivery.smtplib, SMTP_SSL=Server, SMTP=Server):
                delivery.secure_mailer(self.cfg, EmailMessage())
            self.assertEqual(events, [(True, ssl.CERT_REQUIRED), *(["login"] if security == "ssl" else []), "sent"])
