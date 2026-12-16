"""Ветви возврата кара (cars/interface/cars_api.py): пустой файл фото — ссылка
отбрасывается, возврат продолжается."""
from __future__ import annotations

from types import SimpleNamespace

from sqlalchemy import select

from app.core import attachments
from app.core.auth import Principal
from app.core.identity import User
from app.modules.cars.interface import cars_api


def test_return_with_empty_photo_discards_ref(db, monkeypatch):
    discarded: list[str] = []
    ref = SimpleNamespace(size=0, discard=lambda: discarded.append("ref"))
    monkeypatch.setattr(attachments, "read_upload_streaming", lambda file, cap: ref)
    monkeypatch.setattr(attachments, "max_upload_bytes", lambda db: 1024)
    monkeypatch.setattr(cars_api.cars, "return_car",
                        lambda db, principal, car_id, **kw: {"id": car_id, "refs": kw["photo_refs"]})
    user = db.scalar(select(User).where(User.username == "admin"))
    out = cars_api.car_return(db=db, principal=Principal(user, None), car_id=1,
                              by_name="Возвращён", file=SimpleNamespace())
    assert discarded == ["ref"] and out["car"]["refs"] == []
