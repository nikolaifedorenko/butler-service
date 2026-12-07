"""Ветви проверок Web Push (task_push/adapters/validation.py): отказы endpoint
(длина/символы, схема и имя хоста, неизвестный провайдер), приём адресов известных
провайдеров и Windows Push, ключи подписки (алфавит, длина, каноничность, точка
не на кривой, неупакованный формат, плохой auth)."""
from __future__ import annotations

import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from app.modules.task_push.adapters import validation as vld


@pytest.mark.parametrize("bad", [
    "",                                             # пусто
    "http://fcm.googleapis.com/fcm/send/abc",       # не https
    "https://fcm.googleapis.com/fcm/send/abc#x",    # фрагмент
    "https://fcm.googleapis.com/fcm\\send/abc",     # обратный слэш
    "https://fcm.googleapis.com/fcm/send/abc" + "x" * 2100,   # длиннее 2048
    "https://user@fcm.googleapis.com/fcm/send/abc",  # netloc ≠ host
])
def test_push_endpoint_rejects_malformed(bad):
    with pytest.raises(ValueError, match="invalid push endpoint"):
        vld.push_endpoint(bad)


def test_push_endpoint_accepts_known_providers():
    assert vld.push_endpoint("https://fcm.googleapis.com/fcm/send/abcDEF123-_~").hostname
    assert vld.push_endpoint("https://updates.push.services.mozilla.com/wpush/v2/TOKEN_123").hostname
    assert vld.push_endpoint("https://web.push.apple.com/AbC-123_x").hostname
    with pytest.raises(ValueError, match="untrusted"):
        vld.push_endpoint("https://fcm.googleapis.com/not-the-api/abc")   # путь не сходится
    with pytest.raises(ValueError, match="untrusted"):
        vld.push_endpoint("https://push.example.com/abc")                 # чужой хост


def test_push_endpoint_windows_route():
    ok = vld.push_endpoint("https://wns2-am.notify.windows.com/w/?token=abc%2Fdef+ghi")
    assert ok.hostname == "wns2-am.notify.windows.com"
    with pytest.raises(ValueError, match="untrusted"):
        vld.push_endpoint("https://wns2-am.notify.windows.com/other/?token=abc")


def test_decode_key_rejects_bad_input():
    with pytest.raises(ValueError, match="invalid push key"):
        vld.decode_key("!!!", 16)                          # алфавит
    with pytest.raises(ValueError, match="invalid push key"):
        vld.decode_key("AAAA", 16)                         # длина
    with pytest.raises(ValueError, match="invalid push key"):
        vld.decode_key("A" * 86 + "B", 65)                 # каноничность (пад-биты)
    with pytest.raises(ValueError, match="invalid push key"):
        vld.decode_key("A" * 88, 65)                       # длина не под 65 байт


def _encoded_p256() -> str:
    priv = ec.generate_private_key(ec.SECP256R1())
    raw = priv.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    return vld.encode_key(raw)


def test_subscription_keys_variants():
    good = _encoded_p256()
    receiver, auth = vld.subscription_keys(good, vld.encode_key(b"a" * 16))
    assert len(receiver) == 65 and len(auth) == 16

    not_uncompressed = vld.encode_key(b"\x02" + b"\x01" * 64)   # не 0x04
    with pytest.raises(ValueError, match="invalid push public key"):
        vld.subscription_keys(not_uncompressed, vld.encode_key(b"a" * 16))

    off_curve = vld.encode_key(b"\x04" + b"\xff" * 64)          # точка не на кривой
    with pytest.raises(ValueError):
        vld.subscription_keys(off_curve, vld.encode_key(b"a" * 16))

    with pytest.raises(ValueError, match="invalid push key"):
        vld.subscription_keys(good, vld.encode_key(b"short"))   # auth не 16 байт
