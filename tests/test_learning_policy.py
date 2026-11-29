"""Интеграция политики памяти: запись фактов, чистка, doctor и ответы.

Проверяем именно связку с боевым кодом, а не чистую логику (она в
`tests/test_memory_policy.py`): `learning.add_fact`, `cleanup_facts`,
проверка `doctor` и голосовые фразы в `memory_fast`.
"""

import copy

import pytest

from jarvis import doctor, learning, memory_policy, profile
from jarvis.intents.fast.memory import memory_fast


@pytest.fixture()
def facts_store(monkeypatch):
    """Профиль в памяти: без диска и без настоящих файлов пользователя."""
    store = {"facts": {}}

    def _get(key, default=None):
        return store[key] if key in store else default

    def _mutate(key, func):
        try:
            store[key] = func(copy.deepcopy(store.get(key)))
        except KeyError:
            return False
        return True

    monkeypatch.setattr(profile, "get", _get)
    monkeypatch.setattr(profile, "mutate", _mutate)

    index_calls = []
    monkeypatch.setattr(
        learning, "_notify_index", lambda func, *args: index_calls.append((func,) + args)
    )
    return store, index_calls


class FakeHandler:
    """Обработчик для memory_fast: нужен только config."""

    def __init__(self):
        self.config = {"memory_max": 100, "llm_context_messages": 20}

    def get(self, key, default=None):
        return self.config.get(key, default)


# ----------------------------------------------------------------------
# Запись фактов
# ----------------------------------------------------------------------

def test_add_fact_writes_new_fact(facts_store):
    store, index_calls = facts_store
    assert learning.add_fact("имя", "Максим") is True
    assert store["facts"] == {"имя": "Максим"}
    assert ("index_fact", "имя", "Максим") in index_calls


def test_possessive_key_merges_into_existing(facts_store):
    """«мой город» — тот же факт, что «город»: второй ключ не появляется."""
    store, _ = facts_store
    learning.add_fact("город", "Москва")
    learning.add_fact("мой город", "Тула")

    assert list(store["facts"]) == ["город"]
    assert store["facts"]["город"] == "Тула"


def test_same_value_other_key_keeps_one_fact(facts_store):
    store, index_calls = facts_store
    learning.add_fact("любимая игра", "Дота")
    learning.add_fact("игра", "Дота")

    assert len(store["facts"]) == 1
    assert "игра" in store["facts"]
    assert ("forget_fact", "любимая игра") in index_calls


def test_known_fact_is_not_rewritten(facts_store, monkeypatch):
    """Точный дубль не должен трогать диск — но «запомнил» остаётся правдой."""
    store, _ = facts_store
    learning.add_fact("город", "Москва")

    writes = []
    real_mutate = profile.mutate
    monkeypatch.setattr(
        profile, "mutate", lambda key, func: writes.append(key) or real_mutate(key, func)
    )

    assert learning.add_fact("город", "москве") is True
    assert writes == [], "дубль записан на диск повторно"
    assert store["facts"]["город"] == "Москва"


def test_empty_fact_rejected(facts_store):
    store, _ = facts_store
    assert learning.add_fact("", "значение") is False
    assert learning.add_fact("ключ", "   ") is False
    assert store["facts"] == {}


# ----------------------------------------------------------------------
# Чистка старых дублей
# ----------------------------------------------------------------------

def test_cleanup_merges_legacy_duplicates(facts_store):
    store, index_calls = facts_store
    store["facts"] = {"мой город": "Москва", "город": "Тула", "имя": "Максим"}

    merged = learning.cleanup_facts()

    assert merged, "чистка не заметила дубли"
    assert len(store["facts"]) == 2
    assert "имя" in store["facts"]
    assert ("forget_fact", "мой город") in index_calls


def test_cleanup_on_clean_memory_is_noop(facts_store):
    store, _ = facts_store
    store["facts"] = {"имя": "Максим", "любимая игра": "Дота"}
    assert learning.cleanup_facts() == []
    assert store["facts"] == {"имя": "Максим", "любимая игра": "Дота"}


# ----------------------------------------------------------------------
# Голосовые фразы
# ----------------------------------------------------------------------

@pytest.mark.parametrize(
    "phrase",
    ["память фактов", "покажи факты", "список фактов", "какие факты в памяти"],
)
def test_review_command(facts_store, phrase):
    store, _ = facts_store
    store["facts"] = {"имя": "Максим", "любимая игра": "Дота"}
    answer = memory_fast(FakeHandler(), phrase)
    assert answer is not None
    assert "Помню 2 фактов" in answer


def test_review_command_on_empty_memory(facts_store):
    answer = memory_fast(FakeHandler(), "память фактов")
    assert "нет" in answer.lower()


def test_cleanup_command_reports_result(facts_store):
    store, _ = facts_store
    store["facts"] = {"мой город": "Москва", "город": "Тула"}
    answer = memory_fast(FakeHandler(), "почисти память фактов")
    assert "Почистил" in answer
    assert len(store["facts"]) == 1


def test_cleanup_command_when_nothing_to_clean(facts_store):
    store, _ = facts_store
    store["facts"] = {"имя": "Максим"}
    answer = memory_fast(FakeHandler(), "почисти память фактов")
    assert "дублей нет" in answer


def test_memory_status_includes_facts(facts_store):
    store, _ = facts_store
    store["facts"] = {"имя": "Максим"}
    answer = memory_fast(FakeHandler(), "какая память")
    assert "Память: 100 сообщений" in answer
    assert "Фактов в памяти: 1" in answer


def test_unrelated_phrase_not_hijacked(facts_store):
    assert memory_fast(FakeHandler(), "открой хром") is None
    assert memory_fast(FakeHandler(), "что мы обсуждали про игры") is None


# ----------------------------------------------------------------------
# Проверка doctor
# ----------------------------------------------------------------------

def test_doctor_memory_ok(facts_store):
    store, _ = facts_store
    store["facts"] = {"имя": "Максим", "любимая игра": "Дота"}
    result = doctor.check_memory()
    assert result.status == doctor.OK
    assert "2 фактов" in result.detail


def test_doctor_memory_warns_on_duplicates(facts_store):
    store, _ = facts_store
    store["facts"] = {"город": "Москва", "мой город": "Тула"}
    result = doctor.check_memory()
    assert result.status == doctor.WARN
    assert "похожие ключи" in result.detail


def test_doctor_memory_survives_broken_profile(monkeypatch):
    def broken():
        raise OSError("профиль недоступен")

    monkeypatch.setattr(learning, "all_facts", broken)
    result = doctor.check_memory()
    assert result.status == doctor.FAIL
    assert "не читаются" in result.detail


def test_doctor_lists_memory_check():
    assert "memory" in doctor.checks.keys()
    names = [r.name for r in doctor.run_checks()]
    assert "memory" in names
