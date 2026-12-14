"""Облачная LLM: по умолчанию уходит только системная инструкция и реплика.

Проверяется, что история диалога не покидает машину без отдельного согласия
`cloud_send_history`, а с ним — по-прежнему передаётся.
"""

from jarvis.brain import Brain


class FakeConfig:
    def __init__(self, data=None):
        self.data = dict(data or {})

    def get(self, key, default=None):
        return self.data.get(key, default)


class FakeCloud:
    def __init__(self):
        self.messages = []

    def chat(self, messages, temperature=None, max_tokens=None, json_mode=False):
        self.messages.append([dict(m) for m in messages])
        return "ответ облака"

    def chat_stream(self, messages, temperature=None, max_tokens=None):
        self.messages.append([dict(m) for m in messages])
        yield "ответ облака"


def _brain(config, cloud=None):
    brain = Brain.__new__(Brain)
    brain.available = True
    brain.cloud = cloud
    brain._config = config
    brain.temperature = 0.7
    brain.timeout = 5
    brain.failure_hint = ""
    brain._system_with_context = lambda base, cmd: "SYS"
    return brain


HISTORY = [
    {"role": "user", "content": "меня зовут Максим, живу в Москве"},
    {"role": "assistant", "content": "Приятно познакомиться"},
]


def test_cloud_chat_default_has_no_history():
    cloud = FakeCloud()
    brain = _brain(FakeConfig(), cloud)
    answer = brain.chat("привет", HISTORY)
    assert answer == "ответ облака"
    assert cloud.messages == [[
        {"role": "system", "content": "SYS"},
        {"role": "user", "content": "привет"},
    ]]


def test_cloud_chat_with_flag_sends_history():
    cloud = FakeCloud()
    brain = _brain(FakeConfig({"cloud_send_history": True}), cloud)
    brain.chat("привет", HISTORY)
    assert cloud.messages[0][1:] == HISTORY + [{"role": "user", "content": "привет"}]


def test_cloud_stream_default_has_no_history():
    cloud = FakeCloud()
    brain = _brain(FakeConfig(), cloud)
    assert "".join(brain.chat_stream("привет", HISTORY)) == "ответ облака"
    assert cloud.messages == [[
        {"role": "system", "content": "SYS"},
        {"role": "user", "content": "привет"},
    ]]


def test_cloud_stream_with_flag_sends_history():
    cloud = FakeCloud()
    brain = _brain(FakeConfig({"cloud_send_history": True}), cloud)
    list(brain.chat_stream("привет", HISTORY))
    assert cloud.messages[0][1:] == HISTORY + [{"role": "user", "content": "привет"}]


def test_local_model_still_gets_history():
    captured = {}
    brain = _brain(FakeConfig(), None)

    def fake_request(messages, timeout, **kwargs):
        captured["messages"] = messages
        return "локальный ответ"

    brain._request = fake_request
    assert brain.chat("привет", HISTORY) == "локальный ответ"
    assert captured["messages"][1:-1] == HISTORY


def test_cloud_sends_history_helper_defaults_to_no():
    assert Brain._cloud_sends_history(_brain(FakeConfig())) is False
    assert Brain._cloud_sends_history(_brain(FakeConfig({"cloud_send_history": True}))) is True
    assert Brain._cloud_sends_history(_brain(None)) is False
