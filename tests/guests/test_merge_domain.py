"""Чистые правила объединения дублей гостей: план переноса связей и слияние значений профиля —
без базы: вход — кортежи и словари, как их читает application."""
from __future__ import annotations

import pytest

from app.modules.guests.domain.merge import (
    MergeConflict,
    fill_missing,
    merge_profile_values,
    not_carried,
    plan_link_moves,
)

SYMMETRIC = frozenset({"spouse", "partner", "relative", "colleague", "other"})


def _plan(rows, existing=(), family=(), keep=1, drop=2):
    return plan_link_moves(rows, dict(existing), list(family), keep, drop, SYMMETRIC)


def test_plan_moves_link_of_drop_to_keep():
    # связь дубля 2 с другом 7 → переносится на keep 1
    assert _plan([(10, 2, 7, "colleague", False)]) == [(10, "moved", 1, 7, None)]
    # направление сохраняется: друг 7 → дубль 2 становится друг 7 → keep 1
    assert _plan([(11, 7, 2, "assistant", False)]) == [(11, "moved", 7, 1, None)]


def test_plan_removes_link_between_merged():
    assert _plan([(12, 1, 2, "relative", False)]) == [(12, "removed", 1, 1, None)]


def test_plan_duplicate_of_symmetric_link_in_either_direction():
    existing = {((1, 7, "colleague")): (50, False)}
    assert _plan([(13, 2, 7, "colleague", False)], existing) == [(13, "duplicate", 1, 7, None)]
    # обратная запись той же симметричной связи — тоже дубль
    existing = {((7, 1, "colleague")): (51, False)}
    assert _plan([(14, 2, 7, "colleague", False)], existing) == [(14, "duplicate", 1, 7, None)]
    # несимметричная связь в обратную сторону дублём не считается
    existing = {((7, 1, "assistant")): (52, False)}
    assert _plan([(15, 2, 7, "assistant", False)], existing) == [(15, "moved", 1, 7, None)]


def test_plan_duplicate_spouse_carries_keep_link_only_for_same_marriage():
    former = {((1, 7, "spouse")): (60, True)}
    # оба брака бывшие — дубль с указанием связи keep (даты сольются)
    assert _plan([(16, 2, 7, "spouse", True)], former) == [(16, "duplicate", 1, 7, 60)]
    # у дубля бывший, у keep действующий — просто дубль, связь keep не трогаем
    current = {((1, 7, "spouse")): (61, False)}
    assert _plan([(17, 2, 7, "spouse", True)], current) == [(17, "duplicate", 1, 7, None)]


def test_plan_current_spouse_beats_former():
    existing = {((1, 7, "spouse")): (62, True)}
    assert _plan([(18, 2, 7, "spouse", False)], existing) == [(18, "current", 1, 7, 62)]
    # но если у keep есть другой действующий супруг — конфликт
    family = [(1, 8, "spouse", False)]
    with pytest.raises(MergeConflict, match="У гостя уже есть супруг"):
        _plan([(19, 2, 7, "spouse", False)], existing, family)


def test_plan_parent_conflicts():
    # у ребёнка уже два родителя — третьим стать нельзя
    family = [(8, 7, "parent", False), (9, 7, "parent", False)]
    with pytest.raises(MergeConflict, match="не больше двух родителей"):
        _plan([(20, 2, 7, "parent", False)], family=family)
    # цикл: keep 1 — родитель 7, а дубль 2 — ребёнок 7; перенос сделал бы 7 родителем своего родителя
    family = [(1, 7, "parent", False)]
    with pytest.raises(MergeConflict, match="своим предком"):
        _plan([(21, 7, 2, "parent", False)], family=family)


def test_plan_spouse_move_checks_graph_and_current_spouse():
    # супругом нельзя сделать предка
    family = [(7, 1, "parent", False)]
    with pytest.raises(MergeConflict, match="предка или потомка"):
        _plan([(22, 2, 7, "spouse", False)], family=family)
    # второй действующий супруг
    family = [(1, 8, "spouse", False)]
    with pytest.raises(MergeConflict, match="У гостя уже есть супруг"):
        _plan([(23, 2, 7, "spouse", False)], family=family)
    # бывший супруг переносится свободно, партнёры граф не проверяют
    assert _plan([(24, 2, 7, "spouse", True)], family=family) == [(24, "moved", 1, 7, None)]
    assert _plan([(25, 2, 7, "partner", False)], family=family) == [(25, "moved", 1, 7, None)]


def test_plan_two_rows_of_drop_do_not_duplicate_each_other():
    # две одинаковые связи дубля (разные id — например, разные направления у несимметричной):
    # первая переносится, вторая видит её уже у keep
    rows = [(26, 2, 7, "colleague", False), (27, 7, 2, "colleague", False)]
    assert _plan(rows) == [(26, "moved", 1, 7, None), (27, "duplicate", 7, 1, None)]


def test_fill_missing_takes_only_absent_values():
    mine = {"a": 1, "b": "", "c": None}
    assert fill_missing(mine, {"a": 9, "b": 2, "c": 3, "d": 4}) == ["b", "c", "d"]
    assert mine == {"a": 1, "b": 2, "c": 3, "d": 4}


def _profile(**kw):
    base = {"first_name": "", "middle_name": "", "phone": "", "email": "", "birth_date": None,
            "gender": "", "special": False, "vip_code_id": None, "note": "",
            "preferences": {}, "fields": {}, "special_dates": []}
    return {**base, **kw}


def test_merge_profile_values_keep_wins_and_gaps_fill():
    keep = _profile(first_name="Иван", note="ключи у охраны", preferences={"food": "без глютена"},
                    special_dates=[{"date": "2020-05-01", "what": "годовщина"}])
    drop = _profile(first_name="Ваня", middle_name="Петрович", gender="m", special=True, vip_code_id=3,
                    note="любит тишину", preferences={"food": "веган", "allergy": "орехи"},
                    fields={"club": "золото"}, special_dates=[{"date": "2020-05-01", "what": "годовщина"},
                                                              {"date": "2020-09-09", "what": "др жены"}])
    updates, report = merge_profile_values(keep, drop, external=False)
    assert updates["middle_name"] == "Петрович" and updates["gender"] == "m"
    assert "first_name" not in updates                       # своё побеждает
    assert updates["special"] is True and updates["vip_code_id"] == 3
    assert updates["note"] == "ключи у охраны\nлюбит тишину"
    assert updates["preferences"] == {"food": "без глютена", "allergy": "орехи"}
    assert updates["fields"] == {"club": "золото"}
    assert len(updates["special_dates"]) == 2
    assert report == {"profile": ["middle_name", "gender", "special", "vip_code_id", "note"],
                      "preferences": ["allergy"], "fields": ["club"],
                      "special_dates": [{"date": "2020-09-09", "what": "др жены"}]}


def test_merge_profile_values_external_flag_position_and_note_rules():
    updates, report = merge_profile_values(_profile(), _profile(first_name="А"), external=True)
    assert report["profile"] == ["first_name", "external"]
    # примечание дубля, уже содержащееся в примечании keep, не дублируется
    updates, report = merge_profile_values(_profile(note="тишина и покой"), _profile(note="тишина"), external=False)
    assert "note" not in updates and "note" not in report["profile"]
    # у keep пустое примечание — переносится как есть, без ведущего перевода строки
    updates, _ = merge_profile_values(_profile(note="  "), _profile(note="важно"), external=False)
    assert updates["note"] == "важно"
    # занятые special/vip у keep не перезаписываются
    updates, report = merge_profile_values(_profile(special=True, vip_code_id=1),
                                           _profile(special=True, vip_code_id=2), external=False)
    assert "special" not in updates and "vip_code_id" not in updates
    assert report["profile"] == []


def test_not_carried_reports_only_lost_values():
    # kept — состояние ПОСЛЕ слияния: перенесённое (habits) в нём уже есть и в отчёт не попадает
    dropped = {"id": 2, "phone_display": "+7", "last_name": "Дубль", "first_name": "",
               "note": "тишина", "preferences": {"food": "веган", "habits": "сон"},
               "special_dates": [{"date": "2020-01-01", "what": "др"}], "special": False, "fields": {}}
    kept = {"last_name": "Оставить", "first_name": "", "note": "ключи\nтишина",
            "preferences": {"food": "без глютена", "habits": "сон"}, "special_dates": [],
            "special": True, "fields": {}}
    assert not_carried(dropped, kept) == {"last_name": "Дубль", "preferences": {"food": "веган"},
                                          "special_dates": [{"date": "2020-01-01", "what": "др"}]}
