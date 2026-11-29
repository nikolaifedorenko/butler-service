"""Граничные варианты ФИО для документов и автозаполнения логина."""

import pytest

from app.modules.people.domain.names import slugify_username, suggest_genitive


@pytest.mark.parametrize(("name", "expected"), [
    ("  \t ", ""),
    ("Синий Николай", "Синего Николая"),
    ("Соловей Любовь", "Соловей Любови"),
])
def test_genitive_handles_blank_and_gender_specific_names(name, expected):
    assert suggest_genitive(name) == expected


def test_username_skips_tokens_without_transliteration():
    assert slugify_username("!!! Иванов") == "ivanov"
    assert slugify_username("!!!", fallback="operator") == "operator"
