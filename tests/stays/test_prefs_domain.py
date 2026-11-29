"""Наследники объектов фонда для пожеланий гостя."""

from app.modules.stays.domain.prefs import successors


def test_successor_agrees_for_multiple_paths_and_ignores_return_to_root():
    graph = successors([(1, 2), (1, 3), (2, 4), (3, 4), (4, 1)])
    assert graph == {
        1: frozenset({2, 3, 4}), 2: frozenset({1, 3, 4}),
        3: frozenset({1, 2, 4}), 4: frozenset({1, 2, 3}),
    }
