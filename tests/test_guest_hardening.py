"""Гостевой режим против утечек: личные команды и контекст не доходят до ответа.

Проверяются три слоя защиты:
1) тема личной команды отклоняется до обработчиков (`AccessStage`);
2) ответ личного быстрого правила закрывается (`stages.fast`);
3) модель не получает ни историю диалога, ни персону/факты в system prompt.
"""

from types import SimpleNamespace

import pytest

from jarvis import eventbus
from jarvis.intents.handler import IntentHandler
from jarvis.intents.stages import build_pipeline
from jarvis.intents.stages.access import AccessStage
from jarvis.intents.stages.fast import FastHandlersStage


class FakeConfig:
    def __init__(self, data=None):
        self.data = dict(data or {})

    def get(self, key, default=None):
        return self.data.get(key, default)

    def set(self, key, value):
        self.data[key] = value
        return True


class FakeHandler:
    def __init__(self, config, fast=None, brain=None):
        self.config = config
        self._fast_handlers_cache = fast or []
        self.brain = brain
        self.dialog = []
        self._llm_context = 20


class Ctx:
    def __init__(self, cmd, handler):
        self.cmd = cmd
        self.handler = handler


@pytest.fixture(autouse=True)
def clean_bus():
    eventbus.reset_bus()
    yield
    eventbus.reset_bus()


# --- слой 1: темы команд --------------------------------------------------

BLOCKED = [
    "какие у меня цели",
    "покажи факты",
    "как меня зовут",
    "что мы обсуждали",
    "мой город",
    "запомни что я люблю чай",
    "покажи память фактов",
    "добавь цель доделать отчёт",
    "какой у тебя стиль",
    "смени голос",
    "поставь таймер на 5 минут",
    "список задач",
    "открой конфиг",
    "какой у меня возраст",
    "что ты обо мне знаешь",
    "что в буфере",
    "список профилей",
    "отмени последнее действие",
    "это не то, я сказал другое",
    "какие напоминания",
    "мой город москва",
    "как меня зовут?",
    "что ты помнишь",
    "переключи режим на комбо",
    "режим команд",
    "включи режим общения",
]

ALLOWED = [
    "какая погода",
    "который час",
    "открой браузер",
    "громкость 30",
    "поставь на паузу",
    "включи музыку",
    "гостевой режим",
    "выйти из гостевого режима",
    "какой режим доступа",
    "как дела",
    "привет",
    "расскажи анекдот",
    "открой ютуб",
    "сделай скриншот",
]


@pytest.mark.parametrize("text", BLOCKED)
def test_personal_command_is_blocked_in_guest(text):
    handler = FakeHandler(FakeConfig({"access_mode": "guest"}))
    reply = AccessStage().handle(Ctx(text, handler))
    assert reply is not None


@pytest.mark.parametrize("text", ALLOWED)
def test_generic_command_is_not_blocked(text):
    handler = FakeHandler(FakeConfig({"access_mode": "guest"}))
    assert AccessStage().handle(Ctx(text, handler)) is None


@pytest.mark.parametrize("text", BLOCKED)
def test_normal_mode_is_not_blocked(text):
    handler = FakeHandler(FakeConfig())
    assert AccessStage().handle(Ctx(text, handler)) is None


def test_access_stage_runs_before_password():
    names = [stage.name for stage in build_pipeline(FakeHandler(FakeConfig()))]
    assert "access" in names and "password" in names
    assert names.index("access") < names.index("password")


# --- слой 2: ответы личных быстрых правил --------------------------------

def test_personal_fast_rule_reply_is_replaced_with_refusal():
    handler = FakeHandler(FakeConfig({"access_mode": "guest"}),
                          fast=[("memory", lambda cmd: "Факты: ...")])
    reply = FastHandlersStage().handle(Ctx("что там у меня", handler))
    assert reply == "Не выполняю: включён гостевой режим — личные данные и системные действия в нём закрыты. Повтор не поможет: это не недоразумение, а режим."


def test_generic_fast_rule_still_works_in_guest():
    handler = FakeHandler(FakeConfig({"access_mode": "guest"}),
                          fast=[("small_talk", lambda cmd: "Привет!")])
    assert FastHandlersStage().handle(Ctx("привет", handler)) == "Привет!"


def test_normal_mode_personal_rule_works():
    handler = FakeHandler(FakeConfig(),
                          fast=[("memory", lambda cmd: "Факты: ...")])
    assert FastHandlersStage().handle(Ctx("покажи факты", handler)) == "Факты: ..."


# --- слой 3: промпт и контекст модели -------------------------------------

def _brain_with_markers(monkeypatch, config):
    from jarvis import learning, mood, persona, vectormem
    monkeypatch.setattr(persona, "build_prompt_block", lambda: "\nPERSONA")
    monkeypatch.setattr(mood, "build_prompt_block", lambda: "\nMOOD")
    monkeypatch.setattr(learning, "build_context",
                        lambda include_facts=True, query=None: "\nFACTS")
    monkeypatch.setattr(learning, "select_context",
                        lambda query: SimpleNamespace(facts=[]))
    monkeypatch.setattr(vectormem, "build_prompt_block", lambda q, k=None, allowed_keys=None: "")
    from jarvis.brain import Brain
    brain = Brain.__new__(Brain)
    brain._config = config
    brain.cloud = None
    return brain


def test_system_prompt_has_no_personal_blocks_in_guest(monkeypatch):
    brain = _brain_with_markers(monkeypatch, FakeConfig({"access_mode": "guest"}))
    assert brain._system_with_context("BASE") == "BASE"


def test_system_prompt_has_personal_blocks_in_normal(monkeypatch):
    brain = _brain_with_markers(monkeypatch, FakeConfig())
    text = brain._system_with_context("BASE")
    assert text.startswith("BASE") and "PERSONA" in text and "FACTS" in text


def test_guest_prompt_stripped_even_when_cloud_sends_profile(monkeypatch):
    brain = _brain_with_markers(
        monkeypatch,
        FakeConfig({"access_mode": "guest", "cloud_send_profile": True}))
    brain.cloud = object()
    assert brain._system_with_context("BASE") == "BASE"


def test_guest_chat_stream_gets_empty_history():
    class Recorder:
        def __init__(self):
            self.calls = []

        def chat_stream(self, cmd, history=None):
            self.calls.append((cmd, history))
            return iter(())

    brain = Recorder()
    handler = IntentHandler.__new__(IntentHandler)
    handler.config = FakeConfig({"access_mode": "guest"})
    handler.dialog = [{"role": "user", "content": "секрет хозяина"}]
    handler._llm_context = 20
    handler.brain = brain
    list(handler._chat_stream("привет"))
    assert brain.calls == [("привет", [])]


def test_normal_chat_stream_gets_history():
    class Recorder:
        def __init__(self):
            self.calls = []

        def chat_stream(self, cmd, history=None):
            self.calls.append((cmd, history))
            return iter(())

    brain = Recorder()
    handler = IntentHandler.__new__(IntentHandler)
    handler.config = FakeConfig()
    handler.dialog = [{"role": "user", "content": "привет"}]
    handler._llm_context = 20
    handler.brain = brain
    list(handler._chat_stream("как дела"))
    assert brain.calls == [("как дела", [{"role": "user", "content": "привет"}])]


def test_guest_city_answer_does_not_change_host_profile(monkeypatch):
    from jarvis import profile, weather
    from jarvis.intents.stages.pending import PendingStage
    saved = []
    monkeypatch.setattr(profile, 'set', lambda key, value: saved.append((key, value)))
    monkeypatch.setattr(weather, 'get_weather', lambda city, day='today': {'city': city})
    monkeypatch.setattr(weather, 'describe_weather', lambda w: 'Ясно, +5')
    handler = FakeHandler(FakeConfig({'access_mode': 'guest'}))
    handler._pending_question = {'type': 'city_for_weather', 'expires_at': 10 ** 12,
                                'day': 'today'}
    reply = PendingStage().handle(Ctx('москва', handler))
    assert saved == []
    assert 'Ясно, +5' in reply and 'Запомнил' not in reply


def test_normal_mode_city_answer_is_saved(monkeypatch):
    from jarvis import profile, weather
    from jarvis.intents.stages.pending import PendingStage
    saved = []
    monkeypatch.setattr(profile, 'set', lambda key, value: saved.append((key, value)))
    monkeypatch.setattr(weather, 'get_weather', lambda city, day='today': {'city': city})
    monkeypatch.setattr(weather, 'describe_weather', lambda w: 'Ясно, +5')
    handler = FakeHandler(FakeConfig())
    handler._pending_question = {'type': 'city_for_weather', 'expires_at': 10 ** 12,
                                'day': 'today'}
    reply = PendingStage().handle(Ctx('москва', handler))
    assert saved == [('default_city', 'москва')]
    assert 'Запомнил' in reply
