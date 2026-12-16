"""Ветви обхода кара (night/interface/night_report_api.py): пустой файл фото —
ссылка отбрасывается, отметка продолжается."""
from __future__ import annotations

from types import SimpleNamespace

from sqlalchemy import select

from app.core import attachments
from app.core.auth import Principal
from app.core.identity import User
from app.modules.night.interface import night_report_api


def test_car_check_with_empty_photo_discards_ref(db, monkeypatch):
    discarded: list[str] = []
    ref = SimpleNamespace(size=0, discard=lambda: discarded.append("ref"))
    monkeypatch.setattr(attachments, "read_upload_streaming", lambda file, cap: ref)
    monkeypatch.setattr(attachments, "max_upload_bytes", lambda db: 1024)
    monkeypatch.setattr(night_report_api.shift, "check_car",
                        lambda db, principal, report_id, car_id, **kw: {"ok": True, "refs": kw["photo_refs"]})
    user = db.scalar(select(User).where(User.username == "admin"))
    out = night_report_api.report_car_check(report_id=1, car_id=1, db=db,
                                            principal=Principal(user, None), file=SimpleNamespace())
    assert discarded == ["ref"] and out["check"]["refs"] == []
