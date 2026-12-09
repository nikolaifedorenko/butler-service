"""Ветви бланков (exchange/application/documents.py): неудача удаления резервной
копии — предупреждение; отказ проверки шаблона — временный файл не создавался."""
from __future__ import annotations

import logging
from pathlib import Path

import pytest


def test_discard_previous_logs_oserror(monkeypatch, caplog, tmp_path):
    from app.modules.exchange.application import documents

    backup = tmp_path / "blank.bin"
    backup.write_bytes(b"x")
    monkeypatch.setattr(Path, "unlink",
                        lambda self, missing_ok=False: (_ for _ in ()).throw(OSError("файл занят")))
    with caplog.at_level(logging.WARNING):
        documents._discard_previous(backup)
    assert any("резервный файл" in record.message for record in caplog.records)


def test_save_template_invalid_data_leaves_no_staging(monkeypatch):
    from app.modules.exchange.application import documents

    with pytest.raises(ValueError, match="docx"):
        documents.save_template("blanktest", "это не docx".encode())


def test_save_template_staging_failure_leaves_nothing(monkeypatch):
    """Сбой постановки временного файла: резерв не создавался, уборка не нужна."""
    from app.modules.exchange.application import documents

    monkeypatch.setattr(documents.docx, "check_template", lambda data: None)
    monkeypatch.setattr(documents.tempfile, "NamedTemporaryFile",
                        lambda *a, **k: (_ for _ in ()).throw(OSError("диск переполнен")))
    with pytest.raises(OSError, match="диск переполнен"):
        documents.save_template("blankstage", b"x")
