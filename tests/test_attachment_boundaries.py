"""Загрузка файлов и экспорт смены без соединения с PostgreSQL."""
import io
import subprocess
import sys
from contextlib import nullcontext
from types import SimpleNamespace

import pytest
from fastapi import UploadFile
from sqlalchemy.orm import Session

from app.core import media
from app.core.errors import Conflict, PayloadTooLarge


@pytest.mark.parametrize("scenario", ["night_notify", "night_export"])
def test_scenario_import_without_storage(scenario):
    result = subprocess.run(
        [sys.executable, "-c", f"import sys, app.modules.night.application.{scenario}\n"
         "print(sorted({'app.core.media', 'app.core.startup_lock'} & sys.modules.keys()))"],
        capture_output=True, text=True, check=True,
    )
    assert result.stdout.strip() == "[]"


def test_busy_dispatch_rejected_before_accessing_queue(monkeypatch):
    from app.modules.night.application import night_notify

    monkeypatch.setattr(night_notify, "get_report", lambda db, report_id: object())
    monkeypatch.setattr(night_notify, "_dispatch_lock", None, raising=False)
    night_notify.set_dispatch_lock(lambda: nullcontext(False))
    with pytest.raises(Conflict, match="уже идёт"):
        night_notify.dispatch_defects(None, None, 5)


def test_export_reader_resolves_paths():
    from app.modules.night.adapters.reports import SqlReportStore

    rows = [SimpleNamespace(id=3, path="data/uploads/1.jpg"), SimpleNamespace(id=4, path="")]
    store = SqlReportStore(SimpleNamespace(scalars=lambda query: rows))
    assert store.photo_paths([3, 4]) == {3: str(media.BASE_DIR / "data/uploads/1.jpg"), 4: ""}


def test_optional_upload_lifetime(monkeypatch):
    from app.core.attachments import optional_attachment

    with Session() as db:
        with optional_attachment(db, None) as refs:
            assert refs == []
        monkeypatch.setattr(media, "_RULES_PROVIDER", lambda db: {})
        with optional_attachment(db, UploadFile(io.BytesIO())) as refs:
            assert refs == []
        with optional_attachment(db, UploadFile(io.BytesIO(b"abc"))) as refs:
            ref, = refs
            assert ref.size == 3
        assert not ref.tmp_path.exists()
        with pytest.raises(ValueError, match="отказ"), optional_attachment(db, UploadFile(io.BytesIO(b"abc"))) as refs:
            ref, = refs
            assert ref.tmp_path.read_bytes() == b"abc"
            raise ValueError("отказ")
        assert not ref.tmp_path.exists()


def test_upload_observes_current_limits(monkeypatch):
    from app.core.attachments import staged_attachment

    rules = {"photo_max_mb": 1, "video_max_mb": 2}
    monkeypatch.setattr(media, "_RULES_PROVIDER", lambda db: rules)
    data = b"x" * (1024 * 1024 + 1)
    with Session() as db:
        with staged_attachment(db, UploadFile(io.BytesIO(data))) as ref:
            assert ref.size == len(data)
        assert not ref.tmp_path.exists()
        rules["video_max_mb"] = 1
        with pytest.raises(PayloadTooLarge), staged_attachment(db, UploadFile(io.BytesIO(data))):
            pytest.fail("Превышение лимита должно прервать чтение")
