"""Стоки действий: секрет в аргументах не доходит до обработчика.

Проверяется на настоящем `execute_intent` с подменёнными действиями —
браузер, буфер обмена и клавиатура не вызываются.
"""

import json

import pytest

from jarvis import eventbus, taint
from jarvis.intents import execute

TOKEN = "sk-test-0123456789abcdef"
PHONE = "+7 916 123-45-67"


class Handler:
    """Заглушка: обработчикам нужен только объект с полями."""


@pytest.fixture(autouse=True)
def clean_bus():
    eventbus.reset_bus()
    yield
    eventbus.reset_bus()


def collect_alerts():
    seen = []
    eventbus.bus().subscribe(eventbus.EventType.SECURITY_ALERT, seen.append)
    return seen


def test_search_with_secret_refused(monkeypatch):
    calls = []
    monkeypatch.setattr(execute.actions, "open_search", lambda *a: calls.append(a))
    reply = execute.execute_intent(
        Handler(), {"action": "search", "query": f"найди {TOKEN}"})
    assert reply == taint.MESSAGE_SECRET
    assert calls == []


def test_clean_search_runs(monkeypatch):
    calls = []
    monkeypatch.setattr(execute.actions, "open_search", lambda engine, q: calls.append((engine, q)))
    reply = execute.execute_intent(Handler(), {"action": "search", "query": "погода"})
    assert reply == "Ищу: погода."
    assert calls == [("google", "погода")]


def test_type_text_with_secret_refused(monkeypatch):
    typed = []
    monkeypatch.setattr(execute.actions, "type_text", lambda text: typed.append(text) or True)
    reply = execute.execute_intent(
        Handler(), {"action": "type_text", "text": "password: hunter2"})
    assert reply == taint.MESSAGE_SECRET
    assert typed == []


def test_create_file_with_secret_in_name_refused(monkeypatch):
    created = []
    monkeypatch.setattr(execute.files, "create_file", lambda *a: created.append(a))
    reply = execute.execute_intent(
        Handler(), {"action": "create_file", "target": TOKEN})
    assert reply == taint.MESSAGE_SECRET
    assert created == []


def test_phone_does_not_block_search(monkeypatch):
    calls = []
    monkeypatch.setattr(execute.actions, "open_search", lambda engine, q: calls.append(q))
    reply = execute.execute_intent(Handler(), {"action": "search", "query": PHONE})
    assert reply == f"Ищу: {PHONE}."
    assert calls == [PHONE]


def test_alert_has_no_secret_text():
    seen = collect_alerts()
    execute.execute_intent(Handler(), {"action": "search", "query": f"найди {TOKEN}"})
    eventbus.bus().flush(timeout=1.0)
    assert len(seen) == 1
    data = seen[0].data
    assert data["destination"] == "action:search"
    assert data["action"] == "block"
    assert TOKEN not in json.dumps(data, ensure_ascii=False)


def test_unknown_action_still_returns_none():
    assert execute.execute_intent(Handler(), {"action": "нет-такого"}) is None


def test_denied_action_not_logged_with_secret(caplog):
    # Секрет не должен попадать даже в журнал действий.
    with caplog.at_level("DEBUG", logger="jarvis.actions"):
        execute.execute_intent(Handler(), {"action": "search", "query": f"найди {TOKEN}"})
    assert TOKEN not in caplog.text
