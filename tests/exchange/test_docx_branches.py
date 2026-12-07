"""Ветви адаптера DOCX (exchange/adapters/docx.py): проверка шаблона (число файлов,
размер распаковки, не-zip, zip без DOCX), заполнение без изменений (плейсхолдер уже
равен значению), замена плейсхолдера, разорванного между фрагментами, многострочное
значение, таблица без фиксированных ширин."""
from __future__ import annotations

import io
import zipfile

import pytest

from app.modules.exchange.adapters import docx
from app.modules.exchange.application.documents import Document, Paragraph, Run, Table, TCell, text


def test_check_template_too_many_entries(monkeypatch):
    monkeypatch.setattr(docx, "_MAX_ZIP_ENTRIES", 1)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("a.xml", "1")
        zf.writestr("b.xml", "2")
    with pytest.raises(ValueError, match="Слишком много файлов"):
        docx.check_template(buf.getvalue())


def test_check_template_unpacked_too_large(monkeypatch):
    monkeypatch.setattr(docx, "_MAX_UNCOMPRESSED", 10)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("a.xml", "x" * 100)
    with pytest.raises(ValueError, match="слишком велик при распаковке"):
        docx.check_template(buf.getvalue())


def test_check_template_not_a_zip():
    with pytest.raises(ValueError, match="не является корректным .docx"):
        docx.check_template(b"not a zip at all")


def test_check_template_zip_without_docx():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("a.txt", "hello")
    with pytest.raises(ValueError, match="не является корректным .docx"):
        docx.check_template(buf.getvalue())


def _doc_bytes(*blocks) -> bytes:
    return docx.write(Document(list(blocks)))


def _text(data: bytes) -> str:
    import io

    from docx import Document

    return "\n".join(p.text for p in Document(io.BytesIO(data)).paragraphs)


def test_fill_keeps_matching_placeholder():
    out = docx.fill(None, {"name": "{name}"}, "Здравствуйте, {name}!")
    assert "{name}" in _text(out)


def test_fill_replaces_placeholder():
    out = docx.fill(None, {"name": "Иван"}, "Здравствуйте, {name}!")
    assert "Иван" in _text(out)


def test_fill_across_runs_and_multiline(tmp_path):
    tpl = tmp_path / "t.docx"
    tpl.write_bytes(_doc_bytes(Paragraph((Run("{na"), Run("me}")))))
    out = docx.fill(tpl, {"name": "Иван\nПетров"}, "")
    text = _text(out)
    assert "Иван" in text and "Петров" in text


def test_write_table_without_fixed_widths():
    spec = Table([[TCell((text("x"),))]], (20,), fixed=False)
    assert _doc_bytes(spec)
