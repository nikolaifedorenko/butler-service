"""Действующие шаблоны разделов: переопределения из БД поверх доменных текстов.

Прикладная половина бывшей app/notify/templates.py (фаза C3): template_of /
save_template / templates_payload читают и пишут notify_templates (domain =
«night», «cars», …); пока записи нет — действует текст из DEFAULT_TEMPLATES
(манифест модуля-владельца раздела).
"""
from __future__ import annotations

from collections.abc import Mapping

from app.core.manifest import notify_domains

from ..domain.templates import render_template  # noqa: F401 — публичная граница
from ..ports.store import Template, Templates


class _ByDomain(Mapping):
    """Разделы уведомлений объявляют модули в манифестах (ADR-0012); чтение — на лету."""

    def __init__(self, pick):
        self._pick = pick

    def _data(self) -> dict:
        return {k: self._pick(v) for k, v in notify_domains().items()}

    def __getitem__(self, key):
        return self._data()[key]

    def __iter__(self):
        return iter(self._data())

    def __len__(self) -> int:
        return len(self._data())


DOMAIN_TITLES = _ByDomain(lambda d: d.title)
DEFAULT_TEMPLATES = _ByDomain(lambda d: d.template)
PLACEHOLDERS = _ByDomain(lambda d: list(d.placeholders))


def template_of(store: Templates, domain: str) -> str:
    """Действующий текст шаблона раздела: свой, иначе по умолчанию."""
    row = store.template(domain)
    if row is not None and row.text.strip():
        return row.text
    return DEFAULT_TEMPLATES.get(domain, "")


def save_template(store: Templates, domain: str, text: str) -> Template:
    """Сохранить текст шаблона раздела. Пустой текст = вернуть вариант по умолчанию."""
    if domain not in DOMAIN_TITLES:
        raise ValueError("Неизвестный раздел уведомлений")
    row = store.template(domain)
    clean = (text or "").strip()
    if row is None:
        if not clean or clean == DEFAULT_TEMPLATES[domain]:
            return store.new_template(domain, "", persist=False)     # не храним текст по умолчанию
        row = store.new_template(domain, clean, persist=True)
    else:
        row.text = "" if clean == DEFAULT_TEMPLATES[domain] else clean
    store.flush()
    return row


def templates_payload(store: Templates) -> list[dict]:
    """Шаблоны всех разделов для экрана настроек (с признаком «изменён»)."""
    stored = {t.domain: t.text for t in store.templates()}
    out = []
    for domain, title in DOMAIN_TITLES.items():
        text = stored.get(domain, "").strip() or DEFAULT_TEMPLATES[domain]
        out.append({"domain": domain, "title": title, "text": text,
                    "default": DEFAULT_TEMPLATES[domain],
                    "customized": bool(stored.get(domain, "").strip()),
                    "placeholders": PLACEHOLDERS.get(domain, [])})
    return out
