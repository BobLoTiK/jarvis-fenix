"""BoundaryGuard: шлюз на выходе. Сломанный сканер — отказ, а не проход.

Проверяется без сети: только решение и то, что маскировка не портит
структуру запроса.
"""

import json

import pytest

from jarvis import boundary, eventbus, taint

TOKEN = "sk-test-0123456789abcdef"
MASK = taint.MASK


@pytest.fixture(autouse=True)
def clean_state():
    boundary.reset()
    eventbus.reset_bus()
    yield
    boundary.reset()
    eventbus.reset_bus()


def collect_alerts():
    seen = []
    eventbus.bus().subscribe(eventbus.EventType.SECURITY_ALERT, seen.append)
    return seen


# --- режимы ---------------------------------------------------------------

def test_clean_text_allowed():
    result = boundary.guard().scan_outbound("открой браузер", "cloud")
    assert result.action == boundary.ACTION_ALLOW
    assert result.text == "открой браузер"
    assert not result.labels


def test_default_mode_redacts_secret():
    result = boundary.guard().scan_outbound(f"вот ключ {TOKEN}", "cloud")
    assert result.action == boundary.ACTION_REDACT
    assert TOKEN not in result.text and MASK in result.text
    assert taint.Label.SECRET in result.labels


def test_block_mode_does_not_let_text_out():
    guard = boundary.BoundaryGuard(mode=boundary.MODE_BLOCK)
    result = guard.scan_outbound(f"вот ключ {TOKEN}", "cloud")
    assert result.blocked is True
    assert result.text == f"вот ключ {TOKEN}"  # решение «не отправлять», текст не нужен


def test_warn_mode_allows_but_marks():
    guard = boundary.BoundaryGuard(mode=boundary.MODE_WARN)
    result = guard.scan_outbound(f"вот ключ {TOKEN}", "cloud")
    assert result.action == boundary.ACTION_WARN
    assert TOKEN not in result.text


def test_unknown_mode_rejected():
    with pytest.raises(ValueError):
        boundary.BoundaryGuard(mode="чепуха")


# --- fail-closed ----------------------------------------------------------

def test_no_scanners_is_a_refusal_not_a_pass():
    guard = boundary.BoundaryGuard(scanners=[])
    result = guard.scan_outbound("обычный текст", "cloud")
    assert result.blocked is True
    assert result.reason == boundary.REASON_NO_SCANNERS


def test_broken_scanner_blocks():
    class Boom:
        def scan(self, text):
            raise RuntimeError("сканер сломался")

    guard = boundary.BoundaryGuard(scanners=[Boom()])
    result = guard.scan_outbound("обычный текст", "cloud")
    assert result.blocked is True
    assert result.reason == boundary.REASON_SCANNER_FAILED


def test_scanner_error_does_not_escape():
    class Boom:
        def scan(self, text):
            raise RuntimeError("сканер сломался")

    # Исключение не должно вылетать наружу: вызывающий код не готов к нему.
    assert boundary.BoundaryGuard(scanners=[Boom()]).scan_outbound("x", "cloud").blocked


# --- события --------------------------------------------------------------

def test_alert_published_without_text():
    seen = collect_alerts()
    boundary.guard().scan_outbound(f"вот ключ {TOKEN}", "cloud:openai")
    eventbus.bus().flush(timeout=1.0)
    assert len(seen) == 1
    data = seen[0].data
    assert data["destination"] == "cloud:openai"
    assert data["action"] == boundary.ACTION_REDACT
    assert data["labels"] == ("secret",)
    assert TOKEN not in json.dumps(data, ensure_ascii=False)


def test_no_alert_for_clean_text():
    seen = collect_alerts()
    boundary.guard().scan_outbound("обычный текст", "cloud")
    eventbus.bus().flush(timeout=1.0)
    assert seen == []


# --- структура запроса ----------------------------------------------------

def test_payload_is_masked_without_breaking_json():
    payload = {
        "model": "gpt-4o-mini",
        "messages": [{"role": "user", "content": f"вот {TOKEN}"}],
        "temperature": 0.2,
    }
    guarded, verdict = boundary.guard().scan_payload(payload, "cloud:openai")
    assert verdict.action == boundary.ACTION_REDACT
    assert guarded["temperature"] == 0.2
    assert guarded["messages"][0]["content"] == f"вот {MASK}"
    assert TOKEN not in json.dumps(guarded, ensure_ascii=False)
    assert json.loads(json.dumps(guarded, ensure_ascii=False)) == guarded


def test_payload_block_mode_stops_request():
    guard = boundary.BoundaryGuard(mode=boundary.MODE_BLOCK)
    payload = {"messages": [{"role": "user", "content": f"вот {TOKEN}"}]}
    _, verdict = guard.scan_payload(payload, "cloud")
    assert verdict.blocked is True


def test_payload_aggregates_several_strings():
    payload = {"a": f"{TOKEN}", "b": "чисто", "c": ["ещё", f"второй {TOKEN}"]}
    _, verdict = boundary.guard().scan_payload(payload, "cloud")
    assert verdict.action == boundary.ACTION_REDACT
    assert verdict.labels.names() == ("secret",)


def test_payload_without_strings_allowed():
    _, verdict = boundary.guard().scan_payload({"a": 1, "b": None, "c": [2, 3.5]}, "cloud")
    assert verdict.action == boundary.ACTION_ALLOW
