"""Модуль exchange: DOCX по описанию, шаблоны с плейсхолдерами, PDF."""
from __future__ import annotations

import io
from pathlib import Path

import pytest
from docx import Document as DocxDocument
from docx.enum.section import WD_SECTION
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Mm, Pt
from PIL import Image

from app.modules.exchange.adapters import templates
from app.modules.exchange.application import documents
from app.modules.exchange.application.documents import (
    Document,
    Font,
    Page,
    Paragraph,
    Picture,
    Run,
    Table,
    TCell,
    text,
    write_docx,
)


def _near(value, mm: float) -> bool:
    """Размер совпадает с точностью до единицы хранения DOCX (1/20 пункта = 635 EMU)."""
    return abs(value - Mm(mm)) <= 635


def _open(doc: Document):
    return DocxDocument(io.BytesIO(write_docx(doc)))


def test_text_helper():
    assert text("") == Paragraph()
    assert text("", size=6, bold=False).runs == (Run("", False, 6),)
    assert text("a", align="right") == Paragraph((Run("a"),), "right")


def test_paragraphs_runs_and_formatting():
    d = _open(Document([
        text("Заголовок", bold=True, size=14, align="center", space_before=3, space_after=2),
        Paragraph((Run("Итог: ", bold=True), Run("всё в порядке", color="5D6C85"))),
        text(""),
        text("две\nстроки"),
    ], font=Font("Times New Roman", 10.5)))
    title, mixed, empty, multi = d.paragraphs
    assert title.text == "Заголовок" and title.alignment == WD_ALIGN_PARAGRAPH.CENTER
    assert title.runs[0].bold and title.runs[0].font.size == Pt(14)
    assert title.paragraph_format.space_before == Pt(3)
    assert title.paragraph_format.space_after == Pt(2)
    assert [r.text for r in mixed.runs] == ["Итог: ", "всё в порядке"]
    assert mixed.runs[0].bold and mixed.runs[1].bold is None
    assert str(mixed.runs[1].font.color.rgb) == "5D6C85"
    assert empty.runs == [] and multi.text == "две\nстроки"
    assert d.styles["Normal"].font.name == "Times New Roman" and d.styles["Normal"].font.size == Pt(10.5)


def test_page_and_footer():
    d = _open(Document([text("x")], page=Page(297, 210, 6, 9, landscape=True),
                       footer=text("подвал", size=7.5, align="center")))
    sec = d.sections[0]
    assert _near(sec.page_width, 297) and _near(sec.page_height, 210)
    assert _near(sec.left_margin, 6) and _near(sec.right_margin, 6) and _near(sec.top_margin, 9)
    assert sec.footer.paragraphs[0].text == "подвал"


def test_table_cells_fill_header_and_widths():
    table = Table([[TCell((text("Пункт", bold=True),), fill="E8EEF7", valign="center"), TCell((text("Итог"),))],
                   [TCell((text("Свет"), text("вторая строка"))), TCell()]],
                  widths_mm=(62, 22), header_rows=1, fixed=True)
    d = _open(Document([table]))
    (t,) = d.tables
    assert [[c.text for c in row.cells] for row in t.rows] == [["Пункт", "Итог"], ["Свет\nвторая строка", ""]]
    xml = t._tbl.xml
    assert 'w:fill="E8EEF7"' in xml and "<w:tblHeader" in xml and 'w:type="fixed"' in xml
    assert _near(t.rows[0].cells[0].width, 62) and _near(t.rows[1].cells[1].width, 22)
    assert t.style.name == "Table Grid"


def test_picture_is_inserted_reduced_and_missing_file_becomes_text(tmp_path):
    photo = tmp_path / "photo.jpg"
    Image.new("RGB", (3000, 2000), (10, 120, 200)).save(photo, "JPEG")
    cell = TCell((text("Комментарий"), Picture(str(photo), 60, "[нет фото]"),
                  Picture(str(tmp_path / "нет.jpg"), 60, "[нет фото]"), Picture("", 60, "[пусто]")))
    d = _open(Document([Table([[cell]], widths_mm=(100,))]))
    c = d.tables[0].rows[0].cells[0]
    assert [p.text for p in c.paragraphs] == ["Комментарий", "", "[нет фото]", "[пусто]"]
    (shape,) = d.inline_shapes
    assert _near(shape.width, 60)
    (image,) = [r.target_part.blob for r in d.part.rels.values() if "image" in r.reltype]
    assert max(Image.open(io.BytesIO(image)).size) <= 1600


def _template(tmp_path, monkeypatch) -> bytes:
    monkeypatch.setattr(templates, "TEMPLATES_DIR", tmp_path)
    src = DocxDocument()
    p = src.add_paragraph()
    p.add_run("от {full_").bold = True          # плейсхолдер разбит редактором на два фрагмента
    p.add_run("name}")
    src.add_table(rows=1, cols=1).cell(0, 0).text = "Период: {period}"
    src.sections[0].footer.paragraphs[0].add_run("{today} · {unknown}")
    buf = io.BytesIO()
    src.save(buf)
    return buf.getvalue()


def test_template_roundtrip(tmp_path, monkeypatch):
    data = _template(tmp_path, monkeypatch)
    assert documents.template_path("vacation") is None
    path = documents.save_template("vacation", data)
    assert path == tmp_path / "vacation.docx" and documents.template_path("vacation") == path
    assert documents.template_placeholders(path) == {"full_name", "period", "today", "unknown"}

    out = DocxDocument(io.BytesIO(documents.fill_template(
        "vacation", {"full_name": "Иванов\nИван", "period": "с 01.10 по 05.10", "today": "12.11.2026"}, "не нужен")))
    first = out.paragraphs[0]
    assert first.text == "от Иванов\nИван" and first.runs[0].bold      # оформление первого фрагмента сохранено
    assert out.tables[0].cell(0, 0).text == "Период: с 01.10 по 05.10"
    assert out.sections[0].footer.paragraphs[0].text == "12.11.2026 · {unknown}"   # неизвестное не трогаем

    assert documents.delete_template("vacation") is True
    assert documents.delete_template("vacation") is False


def test_fill_preserves_styles_around_split_placeholder(tmp_path, monkeypatch):
    monkeypatch.setattr(templates, "TEMPLATES_DIR", tmp_path)
    source = DocxDocument()
    paragraph = source.add_paragraph()
    paragraph.add_run("Сотрудник: ").bold = True
    name = paragraph.add_run("{fu")
    name.add_text("ll_")
    name.underline = True
    paragraph.add_run("name} · подпись").italic = True
    source.save(tmp_path / "vacation.docx")

    data = documents.fill_template("vacation", {"full_name": "Иванов\nИван"}, "")
    heading, name, suffix = DocxDocument(io.BytesIO(data)).paragraphs[0].runs
    assert heading.text == "Сотрудник: " and heading.bold
    assert name.text == "Иванов\nИван" and name.underline
    assert suffix.text == " · подпись" and suffix.italic


def test_fill_preserves_picture_bookmark_and_link_in_same_paragraph(tmp_path, monkeypatch):
    monkeypatch.setattr(templates, "TEMPLATES_DIR", tmp_path)
    source = DocxDocument()
    paragraph = source.add_paragraph()
    bookmark = OxmlElement("w:bookmarkStart")
    bookmark.set(qn("w:id"), "0")
    bookmark.set(qn("w:name"), "employee")
    paragraph._p.append(bookmark)
    run = paragraph.add_run("{name}")
    image = io.BytesIO()
    Image.new("RGB", (8, 8), "red").save(image, "PNG")
    image.seek(0)
    run.add_picture(image)
    end = OxmlElement("w:bookmarkEnd")
    end.set(qn("w:id"), "0")
    paragraph._p.append(end)
    link = OxmlElement("w:hyperlink")
    link.set(qn("r:id"), paragraph.part.relate_to("https://example.com/", RT.HYPERLINK, is_external=True))
    link_run = OxmlElement("w:r")
    link_text = OxmlElement("w:t")
    link_text.text = "{link_label}"
    link_run.append(link_text)
    link.append(link_run)
    paragraph._p.append(link)
    source.save(tmp_path / "vacation.docx")

    assert documents.template_placeholders(tmp_path / "vacation.docx") == {"name", "link_label"}
    data = documents.fill_template("vacation", {"name": "Иванов", "link_label": "Справка"}, "")
    result = DocxDocument(io.BytesIO(data))
    paragraph = result.paragraphs[0]
    assert paragraph.runs[0].text == "Иванов"
    assert len(result.inline_shapes) == 1
    assert paragraph._p.xpath("./w:bookmarkStart/@w:name") == ["employee"]
    assert paragraph._p.xpath("./w:bookmarkEnd/@w:id") == ["0"]
    (link,) = paragraph.hyperlinks
    assert link.text == "Справка" and link.url == "https://example.com/"


def test_fill_replaces_each_original_match_in_the_same_run(tmp_path, monkeypatch):
    monkeypatch.setattr(templates, "TEMPLATES_DIR", tmp_path)
    source = DocxDocument()
    paragraph = source.add_paragraph()
    paragraph.add_run("A{first} · {second} / {missing}Z").underline = True
    paragraph.add_run(" END").italic = True
    source.save(tmp_path / "vacation.docx")

    data = documents.fill_template("vacation", {"first": "", "second": " {first}\nC "}, "")
    first, last = DocxDocument(io.BytesIO(data)).paragraphs[0].runs
    assert first.text == "A ·  {first}\nC  / {missing}Z" and first.underline
    assert last.text == " END" and last.italic


def test_fill_visits_a_shared_header_once(tmp_path, monkeypatch):
    monkeypatch.setattr(templates, "TEMPLATES_DIR", tmp_path)
    source = DocxDocument()
    source.sections[0].header.paragraphs[0].add_run("{first}")
    source.add_section(WD_SECTION.NEW_PAGE)
    source.save(tmp_path / "vacation.docx")

    data = documents.fill_template("vacation", {"first": "{second}", "second": "Другой текст"}, "")
    result = DocxDocument(io.BytesIO(data))
    assert result.sections[1].header.is_linked_to_previous
    assert [section.header.paragraphs[0].text for section in result.sections] == ["{second}", "{second}"]


def test_fill_without_template_uses_fallback_text(tmp_path, monkeypatch):
    monkeypatch.setattr(templates, "TEMPLATES_DIR", tmp_path)
    out = DocxDocument(io.BytesIO(documents.fill_template("day_off", {"n": 2}, "Прошу {n} дня.\n\nПодпись")))
    assert [p.text for p in out.paragraphs] == ["Прошу 2 дня.", "", "Подпись"]


@pytest.mark.parametrize("name", ["", "../etc", "Vacation", "a", "x" * 41, "a/b", "a.b"])
def test_template_name_cannot_escape_directory(tmp_path, monkeypatch, name):
    data = _template(tmp_path, monkeypatch)
    with pytest.raises(ValueError):
        documents.save_template(name, data)
    assert list(tmp_path.iterdir()) == []


def test_template_must_be_docx(tmp_path, monkeypatch):
    monkeypatch.setattr(templates, "TEMPLATES_DIR", tmp_path)
    with pytest.raises(ValueError, match="корректным .docx"):
        documents.save_template("vacation", b"not a zip")
    assert list(tmp_path.iterdir()) == []



def test_template_replacement_failure_preserves_previous_file(tmp_path, monkeypatch):
    old = _template(tmp_path, monkeypatch)
    path = documents.save_template("vacation", old)
    new = write_docx(Document([text("Замена")]))

    def fail_replace(staged, target):
        assert staged.parent == path.parent
        assert staged.read_bytes() == new
        assert target == path and path.read_bytes() == old
        raise OSError("replace rejected")

    monkeypatch.setattr(Path, "replace", fail_replace)
    with pytest.raises(OSError, match="replace rejected"):
        documents.save_template("vacation", new)

    assert path.read_bytes() == old
    assert list(tmp_path.iterdir()) == [path]


@pytest.mark.parametrize("existing", [False, True])
@pytest.mark.parametrize("commit", [False, True])
def test_edit_template_preserves_only_committed_file(tmp_path, monkeypatch, existing, commit):
    original = _template(tmp_path, monkeypatch)
    replacement = write_docx(Document([text("Замена")]))
    path = tmp_path / "vacation.docx"
    if existing:
        path.write_bytes(original)

    class Aborted(Exception):
        pass

    try:
        with documents.edit_template("vacation"):
            documents.save_template("vacation", replacement)
            if not commit:
                raise Aborted
    except Aborted:
        assert not commit

    with documents.read_template("vacation") as saved:
        if commit or existing:
            assert saved == path
            assert saved.read_bytes() == (replacement if commit else original)
            assert list(tmp_path.iterdir()) == [path]
        else:
            assert saved is None
            assert list(tmp_path.iterdir()) == []
