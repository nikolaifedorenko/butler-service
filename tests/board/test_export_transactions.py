"""Границы записи аудита и построения файлов при выгрузках шахматки."""
from __future__ import annotations

import datetime as dt

import pytest
from sqlalchemy import event, func, select

from app.core.audit import AuditLog
from app.core.auth import Principal
from app.core.db import transaction
from app.core.errors import UpstreamError
from app.core.identity import User
from app.modules.board.application import booking_screen, bookings, chessboard_export, export_screen
from app.modules.board.interface import readers
from app.modules.stays.application.view_filters import BoardFilters

FIRST = dt.date(2042, 4, 1)
LAST = dt.date(2042, 4, 30)


@pytest.fixture
def actor(db):
    return Principal(db.scalar(select(User).where(User.username == "admin")), None)


def _events(db, target):
    return db.scalar(select(func.count()).select_from(AuditLog).where(
        AuditLog.action == "stays_export", AuditLog.target == target))


def test_bookings_writer_failure_rolls_back_pending_audit(db, actor, monkeypatch):
    before = _events(db, "export:bookings")

    def fail(rows):
        assert db.info["transaction_depth"] == 1
        db.flush()  # autoflush отключён. Проверяем откат даже после записи в БД.
        assert _events(db, "export:bookings") == before + 1
        raise OSError("Ошибка записи XLSX")

    monkeypatch.setattr(booking_screen, "bookings_xlsx", fail)
    with pytest.raises(OSError, match="Ошибка записи XLSX"):
        booking_screen.export(db, readers.bookings(db), actor, bookings.BookingQuery(FIRST, LAST))
    assert not db.in_transaction()
    assert _events(db, "export:bookings") == before


def test_anonymous_export_respects_outer_rollback(db, actor):
    before = _events(db, "export:anon")
    with pytest.raises(RuntimeError, match="Отменяем внешнюю операцию"), transaction(db):
        data, name = export_screen.export(db, readers.export(db), actor, FIRST, LAST, "anon")
        assert data.startswith(b"PK")
        assert name == "shakhmatka_anon_2042-04-01_2042-04-30.xlsx"
        assert _events(db, "export:anon") == before + 1
        raise RuntimeError("Отменяем внешнюю операцию")
    assert _events(db, "export:anon") == before


@pytest.mark.parametrize("succeeds", [True, False])
def test_pdf_conversion_between_transactions_audits_only_success(db, actor, monkeypatch, succeeds):
    before = _events(db, "board:pdf")
    steps = []
    event.listen(db, "after_commit", lambda _: steps.append("commit"))

    def convert(content, notes):
        assert content.startswith(b"PK")
        assert not db.in_transaction()
        steps.append("pdf")
        if not succeeds:
            raise chessboard_export.chessboard.PdfUnavailable("Сервис недоступен")
        return b"PDF"

    monkeypatch.setattr(chessboard_export.chessboard, "to_pdf", convert)

    def build():
        return chessboard_export.export_view(db, readers.views(db), actor, FIRST, LAST, BoardFilters(), "pdf")

    if succeeds:
        assert build() == b"PDF"
        assert steps == ["commit", "pdf", "commit"]
    else:
        with pytest.raises(UpstreamError, match="Можно выгрузить XLSX"):
            build()
        assert steps == ["commit", "pdf"]
    assert _events(db, "board:pdf") == before + int(succeeds)
