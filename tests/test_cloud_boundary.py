"""Облако и шлюз: секрет не уходит провайдеру, маскировка не ломает запрос.

Живого провайдера нет: opener подменён, сетевых запросов — ноль.
"""

import json

import pytest

from jarvis import boundary, cloud_llm, eventbus, taint

TOKEN = "sk-test-0123456789abcdef"
KEY = "sk-key-only-in-header"


class FakeResponse:
    def __init__(self, payload: bytes = b""):
        self._payload = payload

    def read(self, limit=None):
        return self._payload if limit is None else self._payload[:limit]

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


@pytest.fixture(autouse=True)
def clean_state():
    boundary.reset()
    eventbus.reset_bus()
    yield
    boundary.reset()
    eventbus.reset_bus()


def make_client(captured, calls=None):
    def opener(request, timeout=None):
        if calls is not None:
            calls.append(request.full_url)
        captured["body"] = json.loads(request.data.decode("utf-8"))
        captured["headers"] = dict(request.header_items())
        return FakeResponse(json.dumps({"choices": [{"message": {"content": "ответ"}}]}).encode())

    return cloud_llm.CloudLLM("openai", KEY, "gpt-4o-mini", opener=opener)


def test_secret_masked_before_leaving_device():
    captured = {}
    client = make_client(captured)
    reply = client.chat([{"role": "user", "content": f"вот мой токен {TOKEN}"}])
    assert reply == "ответ"
    body = json.dumps(captured["body"], ensure_ascii=False)
    assert TOKEN not in body
    assert taint.MASK in body
    # Ключ API живёт в заголовке и не маскируется: запрос должен пройти.
    assert captured["body"]["model"] == "gpt-4o-mini"


def test_clean_request_untouched():
    captured = {}
    client = make_client(captured)
    client.chat([{"role": "user", "content": "как дела"}])
    assert captured["body"]["messages"][0]["content"] == "как дела"


def test_block_mode_stops_request_before_network():
    boundary.set_mode(boundary.MODE_BLOCK)
    captured, calls = {}, []
    client = make_client(captured, calls)
    with pytest.raises(cloud_llm.CloudLLMError):
        client.chat([{"role": "user", "content": f"токен {TOKEN}"}])
    assert calls == []
    assert "body" not in captured


def test_alert_raised_for_redacted_cloud_request():
    seen = []
    eventbus.bus().subscribe(eventbus.EventType.SECURITY_ALERT, seen.append)
    make_client({}).chat([{"role": "user", "content": f"токен {TOKEN}"}])
    eventbus.bus().flush(timeout=1.0)
    assert len(seen) == 1
    assert seen[0].data["destination"] == "cloud:openai"
    assert seen[0].data["labels"] == ("secret",)
    assert TOKEN not in json.dumps(seen[0].data, ensure_ascii=False)


def test_anthropic_payload_also_scanned():
    captured = {}
    def opener(request, timeout=None):
        captured["body"] = json.loads(request.data.decode("utf-8"))
        return FakeResponse(json.dumps(
            {"content": [{"type": "text", "text": "ok"}]}).encode())

    client = cloud_llm.CloudLLM("anthropic", KEY, "claude-sonnet-4-20250514", opener=opener)
    client.chat([{"role": "system", "content": "ты ассистент"},
                 {"role": "user", "content": f"мой пароль: {TOKEN}"}])
    body = json.dumps(captured["body"], ensure_ascii=False)
    assert TOKEN not in body
    assert taint.MASK in body
