"""Ветви чтения загрузок (app/core/uploads.py): размер сверх лимита, заявленный
или фактический, — 413."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.core.errors import PayloadTooLarge
from app.core.uploads import read_upload


def test_read_upload_rejects_oversized_content():
    declared_small = SimpleNamespace(size=None, file=SimpleNamespace(read=lambda n: b"x" * (n + 1)))
    with pytest.raises(PayloadTooLarge, match="больше 0 МБ"):
        read_upload(declared_small, cap=4)
