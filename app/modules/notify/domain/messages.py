"""Правила разбиения текста и адресов получателей."""
from collections.abc import Iterator

TELEGRAM_TEXT_LIMIT = 4096


def text_chunks(text: str) -> Iterator[str]:
    # Считаем UTF-16 единицы, чтобы эмодзи не вывели часть за предел Bot API.
    start = units = 0
    for index, char in enumerate(text):
        width = 2 if ord(char) > 0xFFFF else 1
        if units + width > TELEGRAM_TEXT_LIMIT:
            yield text[start:index]
            start = index
            units = 0
        units += width
    yield text[start:]


def split_addresses(raw: str) -> list[str]:
    """Список адресов из строки: разделители — запятая, точка с запятой, пробел."""
    import re

    parts = [p.strip().strip("<>") for p in re.split(r"[,;\s]+", raw or "") if p.strip()]
    # Одинаковые адреса объединяем без изменения регистра и порядка получателей.
    return list(dict.fromkeys(p for p in parts if "@" in p))
