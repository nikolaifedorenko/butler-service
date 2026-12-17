"""Сохранение параметров доставки с новым кодом администратора."""
import pytest

from tests.factor_helpers import next_code


def put_config(client, *, json):
    with pytest.MonkeyPatch.context() as patch:
        code = next_code("admin", patch)
        return client.put("/api/notify/config", json={**json, "code": code})
