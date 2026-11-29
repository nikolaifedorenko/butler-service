"""Записи аудита и фирменный бланк при ошибке транзакции."""
from __future__ import annotations

import io
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from threading import Event

import pytest
from docx import Document
from sqlalchemy import event, func, select
from sqlalchemy.orm import Session

from app.core.audit import AuditLog
from app.modules.docs.application import statements
from app.modules.exchange.application import documents


def _docx(text: str) -> bytes:
    document = Document()
    document.add_paragraph(text)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


@pytest.mark.parametrize("operation", ["upload", "replace", "remove", "delete_kind"])
@pytest.mark.parametrize("failure_event", ["before_commit", "before_flush"])
def test_template_survives_database_failure(admin_client, db, monkeypatch, tmp_path, operation, failure_event):
    monkeypatch.setattr(documents, "TEMPLATES_DIR", tmp_path)
    code = f"audit_{operation}_{failure_event}"
    kind = admin_client.post("/api/docs/kinds", json={"code": code, "name": code})
    assert kind.status_code == 200, kind.text
    kind_id = kind.json()["id"]
    path = tmp_path / f"{code}.docx"
    old_docx, replacement = _docx("Прежний {full_name}"), _docx("Новый {days}")
    expected = None if operation == "upload" else old_docx
    if expected is not None:
        path.write_bytes(expected)
    search = select(func.count()).select_from(AuditLog).where(AuditLog.target == code)
    before = db.scalar(search)

    def reject_write(*_):
        raise RuntimeError("Тестовый отказ записи")

    event.listen(Session, failure_event, reject_write)
    try:
        with pytest.raises(RuntimeError, match="Тестовый отказ записи"):
            if operation in ("upload", "replace"):
                admin_client.post("/api/docs/templates", params={"type": code},
                                  files={"file": ("new.docx", replacement, documents.DOCX_MEDIA_TYPE)})
            elif operation == "remove":
                admin_client.delete("/api/docs/templates", params={"type": code})
            else:
                admin_client.delete(f"/api/docs/kinds/{kind_id}")
    finally:
        event.remove(Session, failure_event, reject_write)

    assert (path.read_bytes() if path.exists() else None) == expected
    assert set(tmp_path.iterdir()) == ({path} if expected is not None else set())
    assert db.scalar(search) == before
    kinds = admin_client.get("/api/docs/kinds").json()["kinds"]
    assert any(kind["id"] == kind_id for kind in kinds)


def test_template_read_waits_for_rollback(admin_client, monkeypatch, tmp_path):
    monkeypatch.setattr(documents, "TEMPLATES_DIR", tmp_path)
    code = "audit_concurrent_read"
    kind = admin_client.post("/api/docs/kinds", json={"code": code, "name": code})
    assert kind.status_code == 200, kind.text
    (tmp_path / f"{code}.docx").write_bytes(_docx("Прежний {full_name}"))
    committing, release, reading = Event(), Event(), Event()

    def reject_commit(_session):
        committing.set()
        assert release.wait(timeout=10)
        raise RuntimeError("Тестовый отказ записи")

    read_template = statements.read_template

    @contextmanager
    def track_read(name):
        reading.set()
        with read_template(name) as path:
            yield path

    monkeypatch.setattr(statements, "read_template", track_read)
    event.listen(Session, "before_commit", reject_commit)
    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            upload = executor.submit(admin_client.post, "/api/docs/templates", params={"type": code},
                                     files={"file": ("new.docx", _docx("Новый {days}"), documents.DOCX_MEDIA_TYPE)})
            try:
                assert committing.wait(timeout=10)
                response = executor.submit(admin_client.get, "/api/docs/kinds")
                assert reading.wait(timeout=10)
                with pytest.raises(TimeoutError):
                    response.result(timeout=0.25)
            finally:
                release.set()
            with pytest.raises(RuntimeError, match="Тестовый отказ записи"):
                upload.result(timeout=10)
            kinds = response.result(timeout=10).json()["kinds"]
    finally:
        event.remove(Session, "before_commit", reject_commit)
    assert next(kind["template"]["placeholders"] for kind in kinds if kind["code"] == code) == ["full_name"]
