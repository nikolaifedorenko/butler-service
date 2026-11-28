"""RFC 8291/8292 и ограниченный HTTPS-транспорт к push-службам браузеров."""
from __future__ import annotations

import http.client
import ipaddress
import json
import socket
import ssl
import time
from urllib.parse import SplitResult, urlunsplit

import http_ece  # type: ignore[import-untyped]
from cryptography.hazmat.primitives.asymmetric import ec
from py_vapid import Vapid  # type: ignore[import-untyped]

from ..application.config import VapidConfig
from ..domain.validation import push_endpoint, subscription_keys

type IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address
_NAT64_NETWORKS = (ipaddress.IPv6Network("64:ff9b::/96"), ipaddress.IPv6Network("64:ff9b:1::/48"))


class UnsafeAddress(Exception):
    """Разрешённое имя push-службы не указывает на публичный адрес."""


class TransientPushError(Exception):
    """Транспорт не подтвердил приём Web Push. Очередь повторит попытку."""


def _is_public(address: IPAddress) -> bool:
    if not address.is_global or address.is_multicast or address.is_reserved:
        return False
    if isinstance(address, ipaddress.IPv6Address):
        return (address.scope_id is None and not address.is_site_local and address.ipv4_mapped is None
                and address.sixtofour is None and address.teredo is None
                and not any(address in network for network in _NAT64_NETWORKS))
    return True


def _public_addresses(host: str) -> list[IPAddress]:
    # Абсолютное имя не дополняется суффиксами DNS локального окружения.
    records = socket.getaddrinfo(host + ".", 443, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP)
    addresses = [ipaddress.ip_address(record[4][0]) for record in records]
    if not addresses or any(not _is_public(address) for address in addresses):
        raise UnsafeAddress()
    return addresses


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, hostname: str, address: IPAddress) -> None:
        self._tls_context = ssl.create_default_context()
        super().__init__(hostname, port=443, timeout=5, context=self._tls_context)
        self._address = address

    def connect(self) -> None:
        # Подключаемся к уже проверенному IP, сохраняя TLS SNI и проверку сертификата
        # исходного имени. Повторного разрешения имени, прокси и туннелей здесь нет.
        family = socket.AF_INET if isinstance(self._address, ipaddress.IPv4Address) else socket.AF_INET6
        raw = socket.socket(family, socket.SOCK_STREAM, socket.IPPROTO_TCP)
        try:
            raw.settimeout(self.timeout)
            raw.connect((str(self._address), self.port))
            self.sock = self._tls_context.wrap_socket(raw, server_hostname=self.host)
        except BaseException:
            raw.close()
            raise


def _post(endpoint: SplitResult, headers: dict[str, str], data: bytes) -> int:
    host = endpoint.netloc
    addresses = _public_addresses(host)
    target = urlunsplit(("", "", endpoint.path, endpoint.query, ""))
    last_error: OSError | None = None
    for address in dict.fromkeys(addresses):
        connection = _PinnedHTTPSConnection(host, address)
        try:
            connection.connect()
        except OSError as error:
            connection.close()
            last_error = error
            continue
        # IP можно сменить до отправки запроса. После POST повтором управляет очередь.
        try:
            connection.request("POST", target, body=data, headers=headers)
            with connection.getresponse() as response:
                return response.status
        finally:
            connection.close()
    assert last_error is not None
    raise last_error


def send_push(endpoint: str, p256dh: str, auth: str, config: VapidConfig, task_id: int) -> int:
    """Отправить одно зашифрованное сообщение. Ответ не читаем и перенаправления не выполняем."""
    target = push_endpoint(endpoint)
    receiver, secret = subscription_keys(p256dh, auth)
    payload = json.dumps({"task_id": task_id}, separators=(",", ":")).encode()
    data = http_ece.encrypt(payload, private_key=ec.generate_private_key(ec.SECP256R1()),
                            dh=receiver, auth_secret=secret, version="aes128gcm")
    headers = Vapid(config.private_key).sign({
        "aud": f"https://{target.netloc}", "sub": config.subject, "exp": int(time.time()) + 3600,
    })
    headers.update({"Content-Encoding": "aes128gcm", "Content-Type": "application/octet-stream", "TTL": "300"})
    try:
        return _post(target, headers, data)
    except (http.client.HTTPException, OSError):
        # Не сохраняем URL с токеном подписки и ответы провайдеров в журналы или очередь задач.
        raise TransientPushError("Push-служба недоступна") from None
