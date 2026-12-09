"""Ветви DOCX-писателя (exchange/adapters/docx.py): многосотовая таблица с жёсткой
раскладкой, альбомная страница, группировка текста через границы фрагментов
(сброс на постороннем элементе, рекурсия в гиперссылку)."""
from __future__ import annotations

from docx.oxml.ns import qn

from app.modules.exchange.adapters.docx import _HYPERLINK, _RUN, _RUN_PROPERTIES, _TEXT, _text_groups, write
from app.modules.exchange.domain.documents import Document, Page, Table, TCell, text


def test_fixed_table_with_several_columns_and_landscape_page():
    """Жёсткая раскладка: ширины идут на каждую колонку и каждую ячейку строк;
    альбомная ориентация страницы применяется."""
    spec = Document(
        blocks=[Table(rows=[[TCell((text("a1"),)), TCell((text("b1"),))],
                            [TCell((text("a2"),)), TCell((text("b2"),))]],
                      widths_mm=(30.0, 40.0), header_rows=1, fixed=True)],
        page=Page(297, 210, 10, 10, landscape=True))
    out = write(spec)
    assert out[:2] == b"PK"                    # валидный DOCX-архив


def test_text_groups_across_runs_breaks_and_links():
    """Группа текста: несколько w:t в одном прогоне склеиваются, посторонний элемент
    завершает группу, гиперссылка обрабатывается рекурсивно."""

    class _El:
        def __init__(self, tag, value=None, children=()):
            self.tag = tag
            self.text = value
            self._children = list(children)

        def __iter__(self):
            return iter(self._children)

    first, second = _El(_TEXT, "Привет"), _El(_TEXT, " мир")
    run = _El(_RUN, children=[first, _El(_RUN_PROPERTIES), second])
    br = _El(qn("w:br"))
    link = _El(_HYPERLINK, children=[_El(_RUN, children=[_El(_TEXT, "ссылка")])])
    groups = [[element.text for element in group] for group in _text_groups([run, br, link])]
    assert groups == [["Привет", " мир"], ["ссылка"]]


def test_portrait_page_applies_size_without_orientation():
    """Книжная страница (landscape=False по умолчанию): размер и поля применяются,
    ветка смены ориентации пропускается."""
    spec = Document(blocks=[], page=Page(210, 297, 15, 20))
    out = write(spec)
    assert out[:2] == b"PK"                    # валидный DOCX-архив


def test_text_groups_skips_empty_text_element_mid_run():
    """Пустой элемент текста (text=None) в середине прогона пропускается,
    группа продолжается на следующем элементе."""

    class _El:
        def __init__(self, tag, value=None, children=()):
            self.tag = tag
            self.text = value
            self._children = list(children)

        def __iter__(self):
            return iter(self._children)

    run = _El(_RUN, children=[_El(_TEXT, "начало"), _El(_TEXT), _El(_TEXT, "конец")])
    groups = [[element.text for element in group] for group in _text_groups([run])]
    assert groups == [["начало", "конец"]]
