"""Цели: хранение в профиле и голосовые команды.

Профиль подменён словарём в памяти: настоящий `profile.json` пользователя
не читается и не пишется. Проверяем связку «команда → goals → профиль».
"""

import copy

import pytest

from jarvis import goals, profile
from jarvis.intents.fast.goals import goals_fast


@pytest.fixture()
def store(monkeypatch):
    """Профиль в памяти: ключа goals может не быть вовсе."""
    data = {}
    writes = []

    def _get(key, default=None):
        return data[key] if key in data else default

    def _mutate(key, func):
        writes.append(key)
        try:
            data[key] = func(copy.deepcopy(data.get(key)))
        except KeyError:
            return False
        return True

    monkeypatch.setattr(profile, "get", _get)
    monkeypatch.setattr(profile, "mutate", _mutate)
    return data, writes


class FakeHandler:
    """goals_fast не использует handler: параметр нужен для сигнатуры."""

    config = {}


def say(cmd):
    return goals_fast(FakeHandler(), cmd)


# ----------------------------------------------------------------------
# Хранение
# ----------------------------------------------------------------------

def test_add_persists_goal(store):
    data, writes = store
    goal, reason = goals.add("доделать отчёт")

    assert reason == "added"
    assert goal["text"] == "доделать отчёт"
    assert [g["text"] for g in data["goals"]] == ["доделать отчёт"]
    assert writes == ["goals"]


def test_add_strips_junk_and_truncates(store):
    goal, reason = goals.add("  доделать отчёт!!!  ")
    assert reason == "added"
    assert goal["text"] == "доделать отчёт"


def test_add_empty_is_rejected(store):
    data, writes = store
    assert goals.add("   ") == (None, "empty")
    assert "goals" not in data
    assert writes == []


def test_duplicate_open_goal_is_not_stored_twice(store):
    data, _ = store
    goals.add("доделать отчёт")
    goal, reason = goals.add("Доделать отчёт.")

    assert reason == "duplicate"
    assert goal["text"] == "доделать отчёт"
    assert len(data["goals"]) == 1


def test_closed_goal_can_be_added_again(store):
    """Закрытая цель не мешает завести такую же новую: работа повторяется."""
    goals.add("доделать отчёт")
    goals.close(1)
    _goal, reason = goals.add("доделать отчёт")
    assert reason == "added"


def test_close_marks_time_and_keeps_goal(store):
    data, _ = store
    goals.add("доделать отчёт")
    closed, reason = goals.close(1)

    assert reason == "closed"
    assert closed["closed"] > 0
    assert len(data["goals"]) == 1
    assert goals.open_goals() == []


def test_close_missing_number_is_honest(store):
    assert goals.close(3) == (None, "missing")


def test_remove_drops_goal_entirely(store):
    data, _ = store
    goals.add("доделать отчёт")
    removed, reason = goals.remove(1)

    assert reason == "removed"
    assert removed["text"] == "доделать отчёт"
    assert data["goals"] == []


def test_remove_missing_number_is_honest(store):
    assert goals.remove(1) == (None, "missing")


def test_store_failure_is_not_success(store, monkeypatch):
    monkeypatch.setattr(profile, "mutate", lambda key, func: False)
    assert goals.add("доделать отчёт") == (None, "error")
    assert goals.close(1) == (None, "missing")


def test_limit_blocks_new_goals(store):
    for i in range(goals.MAX_GOALS):
        assert goals.add(f"цель {i}")[1] == "added"
    assert goals.add("лишняя") == (None, "limit")


def test_broken_entries_are_ignored(store):
    data, _ = store
    data["goals"] = ["строка", {"text": ""}, {"text": "  "}, {"текст": "нет текста"},
                     {"text": "настоящая"}]
    assert [g["text"] for g in goals.all_goals()] == ["настоящая"]


def test_all_goals_survives_non_list(store):
    data, _ = store
    data["goals"] = {"text": "не список"}
    assert goals.all_goals() == []


def test_parse_number_digits_and_words(store):
    assert goals.parse_number("2") == 2
    assert goals.parse_number("вторую") == 2
    assert goals.parse_number("третьей") == 3
    assert goals.parse_number("последнюю", 4) == 4
    assert goals.parse_number("отчёт") is None


def test_format_list_numbers_open_goals(store):
    goals.add("доделать отчёт")
    goals.add("позвонить маме")
    text = goals.format_list()

    assert text.startswith("Цели: 1) доделать отчёт; 2) позвонить маме.")
    assert "Закрыто" not in text


def test_format_list_mentions_closed_count(store):
    goals.add("доделать отчёт")
    goals.add("позвонить маме")
    goals.close(1)
    text = goals.format_list()

    assert text.startswith("Цели: 1) позвонить маме.")
    assert "Закрыто: 1." in text


def test_format_list_empty(store):
    assert "нет" in goals.format_list().lower()


def test_format_list_hides_long_tail(store):
    for i in range(12):
        goals.add(f"дело {i}")
    text = goals.format_list()
    assert "ещё 2" in text


def test_format_short_counts(store):
    goals.add("доделать отчёт")
    goals.add("позвонить маме")
    goals.close(1)
    assert "открыто 1 из 2" in goals.format_short()


# ----------------------------------------------------------------------
# Голосовые команды
# ----------------------------------------------------------------------

def test_voice_add_goal(store):
    assert say("цель — доделать отчёт") == "Записал цель 1: доделать отчёт."


def test_voice_add_without_separator(store):
    assert "доделать отчёт" in say("добавь цель доделать отчёт")


def test_voice_add_duplicate(store):
    say("цель доделать отчёт")
    assert say("новая цель доделать отчёт") == "Эта цель уже есть: доделать отчёт."


def test_voice_add_without_text_asks(store):
    assert "Какую цель" in say("добавь цель")


def test_voice_list_goals(store):
    say("цель доделать отчёт")
    assert say("какие цели") == "Цели: 1) доделать отчёт."


def test_voice_list_alternatives(store):
    say("цель доделать отчёт")
    for phrase in ("мои цели", "список целей", "что у меня в целях", "цели"):
        assert "доделать отчёт" in say(phrase), phrase


def test_voice_close_by_number(store):
    say("цель доделать отчёт")
    say("цель позвонить маме")
    assert say("закрой цель 1") == (
        "Цель 1 закрыта: доделать отчёт. Осталось открытых: 1."
    )


def test_voice_close_last(store):
    say("цель доделать отчёт")
    assert "Цель 1 закрыта" in say("закрой последнюю цель")


def test_voice_close_by_text(store):
    say("цель доделать отчёт")
    assert say("цель 1 выполнена") == "Цель 1 закрыта: доделать отчёт. Открытых целей не осталось."


def test_voice_close_unknown_number(store):
    say("цель доделать отчёт")
    assert say("закрой цель 5") == "Цели 5 в открытом списке нет. Открытых: 1."


def test_voice_close_by_unknown_text(store):
    say("цель доделать отчёт")
    assert "не нашла" in say("закрой цель помыть посуду")


def test_voice_remove(store):
    say("цель доделать отчёт")
    assert say("удали цель 1") == "Убрал цель: доделать отчёт. Осталось открытых: 0."


def test_voice_remove_without_number_asks(store):
    say("цель доделать отчёт")
    assert "Какую цель" in say("удали цель")


def test_voice_save_error_is_honest(store, monkeypatch):
    monkeypatch.setattr(goals, "_save", lambda goals_list: False)
    assert "не подтверждено" in say("цель доделать отчёт")


# ----------------------------------------------------------------------
# Действия LLM (brain → execute): те же тексты, что у голосовых фраз
# ----------------------------------------------------------------------

def test_llm_add_goal(store):
    from jarvis.intents.execute import _do_add_goal

    assert _do_add_goal(None, {"goal": "доделать отчёт"}, "", "") == (
        "Записал цель 1: доделать отчёт."
    )


def test_llm_add_goal_without_text_asks(store):
    from jarvis.intents.execute import _do_add_goal

    assert "Какую цель" in _do_add_goal(None, {}, "", "")


def test_llm_list_goals(store):
    from jarvis.intents.execute import _do_list_goals

    goals.add("доделать отчёт")
    assert _do_list_goals(None, {}, "", "") == "Цели: 1) доделать отчёт."


def test_llm_close_goal_by_number(store):
    from jarvis.intents.execute import _do_close_goal

    goals.add("доделать отчёт")
    assert _do_close_goal(None, {"number": 1}, "", "") == (
        "Цель 1 закрыта: доделать отчёт. Открытых целей не осталось."
    )


def test_llm_remove_goal_by_number(store):
    from jarvis.intents.execute import _do_remove_goal

    goals.add("доделать отчёт")
    assert _do_remove_goal(None, {"number": "1"}, "", "") == (
        "Убрал цель: доделать отчёт. Осталось открытых: 0."
    )


def test_llm_actions_are_registered():
    from jarvis import brain
    from jarvis.intents import execute

    for action in ("add_goal", "list_goals", "close_goal", "remove_goal"):
        assert action in brain.ACTIONS
        assert action in execute._DISPATCH


# ----------------------------------------------------------------------
# doctor и «какая память»
# ----------------------------------------------------------------------

def test_doctor_reports_goals_count(store):
    from jarvis import doctor

    goals.add("доделать отчёт")
    goals.add("позвонить маме")
    goals.close(1)

    result = doctor.check_memory()
    assert result.status == doctor.OK
    assert "целей открыто 1 из 2" in result.detail


def test_doctor_silent_without_goals(store):
    from jarvis import doctor

    assert "целей" not in doctor.check_memory().detail


def test_memory_answer_mentions_goals(store):
    from jarvis.intents.fast.memory import memory_fast

    goals.add("доделать отчёт")
    text = memory_fast(FakeHandler(), "какая память")
    assert "Цели: открыто 1 из 1." in text


def test_memory_answer_without_goals_has_no_goals_tail(store):
    from jarvis.intents.fast.memory import memory_fast

    text = memory_fast(FakeHandler(), "какая память")
    assert "Цели" not in text
