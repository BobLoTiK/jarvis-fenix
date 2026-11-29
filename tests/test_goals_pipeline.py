"""Цели через настоящий конвейер: реестр быстрых обработчиков, не вызов функции.

Юнит-тесты `test_goals.py` вызывают `goals_fast` напрямую. Здесь проверяется,
что в живом `IntentHandler.handle()` фраза доходит именно до целей и не
перехватывается соседями: задачами («добавь …»), уточнениями, LLM-путём.
Профиль подменён словарём в памяти — настоящие данные не читаются.

Фразы записаны через «е», а не «ё»: конвейер нормализует текст до обработчика
(`prepare_text`), и «отчёт» превращается в «отчет» — это ожидаемое поведение,
а не потеря буквы в целях.
"""

import copy
from collections import deque
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from jarvis import first_run, learning, memory, mood, profile, timers
from jarvis.intents.fast import build_registry
from jarvis.intents.handler import IntentHandler
from jarvis.intents.stages import build_pipeline


@pytest.fixture()
def handler(monkeypatch):
    store = {}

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
    monkeypatch.setattr(first_run, "is_first_run", lambda: False)
    monkeypatch.setattr(memory, "append", Mock())
    monkeypatch.setattr(memory, "handle_memory_command", lambda *a: (None, False))
    monkeypatch.setattr(mood, "apply_from_text", Mock())
    monkeypatch.setattr(learning, "find_correction", Mock(return_value=None))
    monkeypatch.setattr(learning, "add_correction", Mock())

    h = IntentHandler.__new__(IntentHandler)
    h.config = {}
    h.apps = []
    h.brain = SimpleNamespace(available=False, parse=Mock(return_value={"action": "none"}))
    h.mode = "commands"
    h.dialog = deque(maxlen=100)
    h._recent_phrases = deque(maxlen=10)
    h._pending_password = h._pending_question = None
    h._installed = {}
    h._steam_games = []
    h._reset_requested = False
    h._last_cmd = h._raw_cmd = h._last_reply = ""
    h._llm_context = 20
    h.custom = []
    h.active_packs = []
    h.jarvis = None
    h.gui = None
    h.listener = None
    h.last_file = ""
    h._last_debug = ""
    h._config_custom_original = {}
    h._fast_handlers_cache = build_registry(h)
    h._pipeline = build_pipeline(h)
    h.store = store
    return h


def test_goal_add_and_list_through_pipeline(handler):
    assert handler.handle("цель — доделать отчет").text == "Записал цель 1: доделать отчет."
    assert handler.handle("какие цели").text == "Цели: 1) доделать отчет."
    assert [g["text"] for g in handler.store["goals"]] == ["доделать отчет"]


def test_goal_add_with_verb(handler):
    assert "доделать отчет" in handler.handle("добавь цель доделать отчет").text


def test_goal_close_through_pipeline(handler):
    handler.handle("цель доделать отчет")
    assert handler.handle("закрой цель 1").text == (
        "Цель 1 закрыта: доделать отчет. Открытых целей не осталось."
    )


def test_goal_remove_through_pipeline(handler):
    handler.handle("цель доделать отчет")
    assert handler.handle("удали цель 1").text == (
        "Убрал цель: доделать отчет. Осталось открытых: 0."
    )


def test_plain_task_command_is_not_a_goal(handler):
    """«Добавь в список …» — задача, а не цель: ключ goals не появляется."""
    with patch("jarvis.tasks.add", lambda text: {"text": text}) as add:
        reply = handler.handle("добавь в список купить хлеб")
    assert "goals" not in handler.store
    assert "Добавил" in reply.text or "запис" in reply.text.lower()


def test_goal_without_text_asks(handler):
    assert "Какую цель" in handler.handle("добавь цель").text
