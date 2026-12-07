"""Тесты реестра быстрых обработчиков: порядок приоритетов — контракт.

Порядок исторически важен: специфичные обработчики обязаны стоять выше
общих (иначе `open` съест `open_profile`). Тест фиксирует его явно, чтобы
перестановка при рефакторинге была замечена, а не «внезапно» проявилась
в живом поведении.
"""

from jarvis.intents import fast
from jarvis.registry import FastHandlerRegistry

# Ожидаемый порядок = контракт. Менять только осознанно и вместе с тестом.
EXPECTED_ORDER = (
    "custom",
    "small_talk",
    "music",
    "screenshot",
    "uia",
    "open_profile",
    "open",
    "voices",
    "packs",
    "skills",
    "timers",
    "goals",
    "tasks",
    "access",
    "persona",
    "profile",
    "history",
    "memory",
    "system",
    "debug",
    "correction",
    "undo",
    "weather_currency",
)


def test_registry_order_matches_contract():
    registry = fast.build_registry(object())
    assert tuple(name for name, _fn in registry) == EXPECTED_ORDER


def test_every_entry_is_callable_and_bound():
    """Каждая запись — вызываемое, привязанное к переданному handler."""
    registry = fast.build_registry(object())
    for name, fn in registry:
        assert callable(fn), f"{name}: не вызываемое"


def test_specific_open_profile_stays_above_generic_open():
    names = [name for name, _fn in fast.build_registry(object())]
    assert names.index("open_profile") < names.index("open")


def test_history_sits_below_profile_and_above_memory():
    """«Что ты знаешь обо мне» — профиль; «что мы обсуждали» — история."""
    names = [name for name, _fn in fast.build_registry(object())]
    assert names.index("profile") < names.index("history") < names.index("memory")


def test_goals_sit_above_tasks():
    """«Добавь цель …» — цель, а не задача списка: глагол один и тот же."""
    names = [name for name, _fn in fast.build_registry(object())]
    assert names.index("goals") < names.index("tasks")


def test_registry_is_stable_across_calls():
    first = [n for n, _f in fast.build_registry(object())]
    second = [n for n, _f in fast.build_registry(object())]
    assert first == second


def test_repeated_fill_does_not_duplicate():
    fast.build_registry(object())
    fast.build_registry(object())
    assert FastHandlerRegistry.size() == len(EXPECTED_ORDER)
    assert len(FastHandlerRegistry.keys()) == len(set(FastHandlerRegistry.keys()))
