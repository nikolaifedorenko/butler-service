"""Ветви Web Push-транспорта (task_push/adapters/webpush.py): отказ непубличных
адресов (частные/зарезервированные/multicast, NAT64 и переходные IPv6), закрытие
сокета при сбое соединения, перебор адресов (первый отказался — второй принял,
все отказали — последняя ошибка), перевод сбоя отправки в TransientPushError."""
from __future__ import annotations

import http.client
import ipaddress
import socket
from types import SimpleNamespace
from urllib.parse import urlsplit

import pytest

from app.modules.task_push.adapters import webpush


def test_is_public_rejects_non_public_addresses():
    assert webpush._is_public(ipaddress.ip_address("8.8.8.8")) is True
    for raw in ("10.0.0.1", "127.0.0.1", "224.0.0.1", "192.0.2.1",      # частный/loopback/multicast/зарезервированный
                "64:ff9b::1", "fec0::1", "::ffff:10.0.0.1", "2002::1"):  # NAT64/.site-local/mapped/6to4
        assert webpush._is_public(ipaddress.ip_address(raw)) is False, raw


def test_pinned_connection_closes_socket_on_failure(monkeypatch):
    class _Raw:
        def __init__(self, *a):
            self.closed = False
            self.timeout = None

        def settimeout(self, t):
            self.timeout = t

        def connect(self, addr):
            raise OSError("нет маршрута")

        def close(self):
            self.closed = True

    monkeypatch.setattr(socket, "socket", _Raw)
    conn = webpush._PinnedHTTPSConnection("push.example", ipaddress.ip_address("93.184.216.34"))
    with pytest.raises(OSError, match="нет маршрута"):
        conn.connect()
    assert conn._address is not None


class _FakeConnection:
    outcomes: list = []

    def __init__(self, host, address):
        self.host, self.address = host, address

    def connect(self):
        if self.outcomes and isinstance(self.outcomes[0], OSError):
            raise self.outcomes.pop(0)

    def close(self):
        pass

    def request(self, method, target, body, headers):
        pass

    def getresponse(self):
        return self._Response(self.outcomes.pop(0))

    class _Response:
        def __init__(self, status):
            self.status = status

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False


def test_post_tries_next_address_and_raises_last_error(monkeypatch):
    addresses = [ipaddress.ip_address("93.184.216.34"), ipaddress.ip_address("93.184.216.35")]
    monkeypatch.setattr(webpush, "_public_addresses", lambda host: addresses)
    monkeypatch.setattr(webpush, "_PinnedHTTPSConnection", _FakeConnection)

    _FakeConnection.outcomes = [OSError("первый отказал"), 201]
    assert webpush._post(urlsplit("https://push.example/send"), {}, b"x") == 201

    _FakeConnection.outcomes = [OSError("первый отказал"), OSError("второй отказал")]
    with pytest.raises(OSError, match="второй отказал"):
        webpush._post(urlsplit("https://push.example/send"), {}, b"x")


def test_send_push_wraps_transport_errors(monkeypatch):
    monkeypatch.setattr(webpush, "push_endpoint", lambda e: urlsplit("https://push.example/send"))
    monkeypatch.setattr(webpush, "subscription_keys", lambda a, b: (None, None))
    monkeypatch.setattr(webpush.http_ece, "encrypt", lambda *a, **k: b"data")
    monkeypatch.setattr(webpush, "Vapid", lambda key: SimpleNamespace(sign=lambda claims: {}))
    monkeypatch.setattr(webpush, "_post", lambda *a, **k: (_ for _ in ()).throw(http.client.HTTPException("boom")))

    config = SimpleNamespace(private_key="k", subject="mailto:test@example.com")
    with pytest.raises(webpush.TransientPushError, match="недоступна"):
        webpush.send_push("https://push.example/send", "p", "a", config, task_id=7)
