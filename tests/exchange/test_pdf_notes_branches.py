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
