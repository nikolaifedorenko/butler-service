"""Ветви компактных примечаний PDF (exchange/adapters/pdf_notes.py): якорь аннотации
вне словаря примечаний пропускается; не все примечания перенесены — отказ;
некорректные аннотации документа — отказ."""
from __future__ import annotations

import io

import pytest
from pypdf import PdfWriter
from pypdf.generic import ArrayObject, DictionaryObject, NameObject, TextStringObject

from app.modules.exchange.adapters.pdf_notes import _rect, compact_notes
from app.modules.exchange.ports import PdfUnavailable


def _pdf(annot: DictionaryObject) -> bytes:
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    writer.pages[0][NameObject("/Annots")] = ArrayObject([writer._add_object(annot)])
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _text_annot(name: str, *, with_rect: bool = True) -> DictionaryObject:
    annot = DictionaryObject({
        NameObject("/Type"): NameObject("/Annot"),
        NameObject("/Subtype"): NameObject("/Text"),
        NameObject("/T"): TextStringObject(name),
        NameObject("/Contents"): TextStringObject("было"),
    })
    if with_rect:
        annot[NameObject("/Rect")] = _rect(10, 10, 30, 30)
    return annot


def test_note_anchor_not_in_notes_skips_and_reports_missing():
    """Якоря аннотации нет в словаре — пропуск; примечание без аннотации — отказ."""
    with pytest.raises(PdfUnavailable, match="не перенёс все примечания"):
        compact_notes(_pdf(_text_annot("A")), {"B": "текст"})


def test_broken_annotation_rect_is_unavailable():
    """Аннотация без /Rect — документ отклоняется как некорректный."""
    with pytest.raises(PdfUnavailable, match="некорректными аннотациями"):
        compact_notes(_pdf(_text_annot("A", with_rect=False)), {"A": "текст"})


def test_board_pdf_uses_configured_service_and_restores_text(monkeypatch):
    import httpx
    from pypdf import PdfReader

    from app.core.config import settings
    from app.modules.exchange.application import chessboard

    monkeypatch.setattr(settings, "gotenberg_url", "  ")
    with pytest.raises(PdfUnavailable, match="GOTENBERG_URL"):
        chessboard.to_pdf(b"book", {})

    source = _pdf(_text_annot("A"))

    def send(client, request, **kwargs):
        assert str(request.url) == "http://converter/forms/libreoffice/convert"
        body = request.read()
        assert b"document.xlsx" in body and b"book" in body and b"exportNotes" in body
        return httpx.Response(200, content=source)

    monkeypatch.setattr(settings, "gotenberg_url", " http://converter/ ")
    monkeypatch.setattr(httpx.Client, "send", send)
    assert chessboard.to_pdf(b"book", {}) == source
    content = chessboard.to_pdf(b"book", {"A": "Гость\tИванов"})
    note = PdfReader(io.BytesIO(content)).pages[0]["/Annots"][0].get_object()
    assert note["/Contents"] == "Гость\tИванов"
    assert note["/T"] == "Шахматка"

    link = _text_annot("A")
    link[NameObject("/Subtype")] = NameObject("/Link")
    source = _pdf(link)
    with pytest.raises(PdfUnavailable, match="не перенёс"):
        chessboard.to_pdf(b"book", {"A": "текст"})
