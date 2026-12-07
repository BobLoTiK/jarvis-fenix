"""Режим доступа: отказ явный, одинаковый и не обходится повтором.

Гостевой режим проверяется на трёх слоях сразу: политика (`jarvis.access`),
ворота опасных действий (`danger_gate`) и исполнение (`execute_intent`).
История и Observer в гостя тоже не пишут — это личные данные.
"""

import pytest

from jarvis import access, eventbus, memory, observer as observer_module
from jarvis.intents import execute
from jarvis.intents import password as password_module
from jarvis.intents.fast.access import access_fast
from jarvis.intents.handler import IntentHandler


class FakeConfig:
    def __init__(self, data=None):
        self.data = dict(data or {})

    def get(self, key, default=None):
        return self.data.get(key, default)

    def set(self, key, value):
        self.data[key] = value
        return True


class FakeHandler:
    def __init__(self, config):
        self.config = config
        self.asked = []

    def _ask_password(self, intent):
        self.asked.append(intent)
        return "Скажи пароль."


@pytest.fixture(autouse=True)
def clean_bus():
    eventbus.reset_bus()
    yield
    eventbus.reset_bus()


# --- политика -------------------------------------------------------------

def test_default_mode_is_normal():
    assert access.mode_of(FakeConfig()) == access.MODE_NORMAL
    assert access.mode_of(None) == access.MODE_NORMAL


def test_garbage_mode_does_not_lock_the_house():
    config = FakeConfig({"access_mode": "что-то странное"})
    assert access.mode_of(config) == access.MODE_NORMAL


def test_guest_mode_blocks_restricted_actions():
    config = FakeConfig({"access_mode": "guest"})
    assert access.check("get_profile", config) == access.REFUSAL_GUEST
    assert access.check("search_history", config) == access.REFUSAL_GUEST
    assert access.check("clipboard_read", config) == access.REFUSAL_GUEST


def test_guest_mode_allows_ordinary_actions():
    config = FakeConfig({"access_mode": "guest"})
    assert access.check("volume_up", config) is None
    assert access.check("open_app", config) is None


def test_normal_mode_blocks_nothing():
    config = FakeConfig()
    assert access.check("get_profile", config) is None


def test_set_mode_writes_config():
    config = FakeConfig()
    assert access.set_mode(config, "guest") == access.MODE_GUEST
    assert config.get("access_mode") == access.MODE_GUEST
    assert access.set_mode(config, "normal") == access.MODE_NORMAL


def test_leave_needs_password_only_when_guest_and_password_set():
    assert access.leave_needs_password(FakeConfig({"danger_password": "hash"})) is False
    assert access.leave_needs_password(
        FakeConfig({"access_mode": "guest"})) is False
    assert access.leave_needs_password(
        FakeConfig({"access_mode": "guest", "danger_password": "hash"})) is True


def test_describe_mentions_mode():
    assert "гостевой" in access.describe(FakeConfig({"access_mode": "guest"}))
    assert "обычный" in access.describe(FakeConfig())


# --- быстрые команды ------------------------------------------------------

def test_enter_guest_by_voice():
    config = FakeConfig()
    handler = FakeHandler(config)
    reply = access_fast(handler, "гостевой режим")
    assert config.get("access_mode") == access.MODE_GUEST
    assert "гостевой" in reply
    assert handler.asked == []


def test_enter_guest_twice_is_idempotent():
    config = FakeConfig({"access_mode": "guest"})
    assert "уже" in access_fast(FakeHandler(config), "режим гостя")


def test_leave_guest_without_password_is_free():
    config = FakeConfig({"access_mode": "guest"})
    reply = access_fast(FakeHandler(config), "выйти из гостевого режима")
    assert config.get("access_mode") == access.MODE_NORMAL
    assert "обычный" in reply.lower()


def test_leave_guest_with_password_asks_it():
    config = FakeConfig({"access_mode": "guest", "danger_password": "pbkdf2_sha256:x"})
    handler = FakeHandler(config)
    reply = access_fast(handler, "обычный доступ")
    assert reply == "Скажи пароль."
    assert handler.asked == [{"action": "set_access_mode", "mode": "normal"}]
    assert config.get("access_mode") == access.MODE_GUEST


def test_status_command_always_answers():
    assert "гостевой" in access_fast(FakeHandler(FakeConfig({"access_mode": "guest"})),
                                     "какой режим доступа")
    assert "обычный" in access_fast(FakeHandler(FakeConfig()), "режим доступа")


def test_unrelated_phrase_is_ignored():
    assert access_fast(FakeHandler(FakeConfig()), "включи музыку") is None


# --- исполнение -----------------------------------------------------------

def test_execute_refuses_restricted_action_in_guest():
    handler = FakeHandler(FakeConfig({"access_mode": "guest"}))
    reply = execute.execute_intent(handler, {"action": "get_profile"})
    assert reply == access.REFUSAL_GUEST


def test_repeat_gives_the_same_refusal(monkeypatch):
    handler = FakeHandler(FakeConfig({"access_mode": "guest"}))
    first = execute.execute_intent(handler, {"action": "search_history", "query": "что мы обсуждали"})
    second = execute.execute_intent(handler, {"action": "search_history", "query": "найди в истории"})
    assert first == second == access.REFUSAL_GUEST
    # Повтор не меняет состояние: режим остался гостевым.
    assert access.mode_of(handler.config) == access.MODE_GUEST


def test_execute_allows_action_that_is_not_restricted():
    handler = FakeHandler(FakeConfig({"access_mode": "guest"}))
    reply = execute.execute_intent(handler, {"action": "set_access_mode",
                                             "mode": "normal"})
    assert handler.config.get("access_mode") == access.MODE_NORMAL
    assert "обычный" in reply.lower()


# --- ворота опасных действий ---------------------------------------------

def test_danger_gate_refuses_in_guest_without_asking_password():
    config = FakeConfig({"access_mode": "guest", "danger_password": "pbkdf2_sha256:x"})
    handler = FakeHandler(config)
    gate = password_module.danger_gate(handler, {"action": "shutdown_pc"})
    assert gate == access.REFUSAL_GUEST
    assert handler.asked == []


def test_danger_gate_asks_password_in_normal_mode():
    config = FakeConfig({"danger_password": "pbkdf2_sha256:x"})
    handler = FakeHandler(config)
    assert password_module.danger_gate(handler, {"action": "shutdown_pc"}) == "Скажи пароль."
    assert handler.asked


# --- личные данные не пишутся --------------------------------------------

def test_observer_does_not_buffer_dialog_in_guest():
    config = FakeConfig({"access_mode": "guest", "observer_enabled": True})
    brain = type("Brain", (), {"available": True})()
    dobj = observer_module.DialogObserver(config, brain, None, None)
    dobj.observe("user", "меня зовут Максим, я живу в Москве")
    assert list(dobj._history) == []


def test_observer_buffers_dialog_in_normal_mode():
    config = FakeConfig({"observer_enabled": True})
    brain = type("Brain", (), {"available": True})()
    dobj = observer_module.DialogObserver(config, brain, None, None)
    dobj.observe("user", "меня зовут Максим")
    assert len(dobj._history) == 1


def test_history_is_not_written_in_guest(monkeypatch):
    written = []
    monkeypatch.setattr("jarvis.intents.handler.memory.append", lambda msg: written.append(msg))
    handler = IntentHandler.__new__(IntentHandler)
    handler.config = FakeConfig({"access_mode": "guest"})
    handler._remember({"role": "user", "content": "личное"})
    assert written == []


def test_history_is_written_in_normal_mode(monkeypatch):
    written = []
    monkeypatch.setattr("jarvis.intents.handler.memory.append", lambda msg: written.append(msg))
    handler = IntentHandler.__new__(IntentHandler)
    handler.config = FakeConfig()
    handler._remember({"role": "user", "content": "обычное"})
    assert written == [{"role": "user", "content": "обычное"}]
