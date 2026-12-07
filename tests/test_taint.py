"""Тесты меток и политики стоков: секрет не уходит наружу, ошибка — отказ.

Модуль проверяется без сети и без GUI. Шина событий — настоящая, но
подписчик локальный: так видно, что событие безопасности действительно
публикуется, а текст в него не попадает.
"""

import json

import pytest

from jarvis import eventbus, taint

TOKEN = "sk-test-0123456789abcdef"
PHONE = "+7 916 123-45-67"
URL = "https://example.com/page"


@pytest.fixture()
def alerts():
    eventbus.reset_bus()
    seen = []
    eventbus.bus().subscribe(eventbus.EventType.SECURITY_ALERT, seen.append)
    yield seen
    eventbus.bus().flush(timeout=1.0)


# --- метки ----------------------------------------------------------------

def test_secret_token_is_marked():
    labels = taint.detect(f"мой ключ {TOKEN}")
    assert taint.Label.SECRET in labels
    assert labels.names() == ("secret",)


def test_phone_is_pii():
    assert taint.Label.PII in taint.detect(PHONE)


def test_url_is_external():
    assert taint.Label.EXTERNAL in taint.detect(URL)


def test_plain_text_has_no_labels():
    assert not taint.detect("открой браузер")
    assert not taint.detect("")
    assert not taint.detect(None)


def test_labels_union_and_names():
    both = taint.detect(f"{TOKEN} {PHONE}")
    assert taint.Label.SECRET in both and taint.Label.PII in both
    assert both.names() == ("pii", "secret")
    assert taint.TaintSet.of(taint.Label.SECRET) | taint.EMPTY == taint.TaintSet.of(
        taint.Label.SECRET)


def test_user_private_is_never_autodetected():
    # Метку USER_PRIVATE ставит вызывающий код, а не регулярка: иначе
    # любая фраза про профиль считалась бы утечкой.
    assert taint.Label.USER_PRIVATE not in taint.detect("меня зовут Максим")


# --- маскировка -----------------------------------------------------------

def test_mask_secrets_masks_and_counts():
    labels, masked = taint.mask_secrets(f"ключ: {TOKEN}")
    assert taint.Label.SECRET in labels
    assert TOKEN not in masked
    assert taint.MASK in masked


def test_masked_json_stays_valid():
    body = json.dumps({"messages": [{"role": "user", "content": f"вот {TOKEN}"}]},
                      ensure_ascii=False)
    _, masked = taint.mask_secrets(body)
    assert TOKEN not in masked
    assert json.loads(masked)["messages"][0]["content"].count(taint.MASK) == 1


def test_password_assignment_masked_in_text():
    # Сканеры видят уже раскодированный текст (см. boundary.scan_payload),
    # поэтому присваивание пароля маскируется вместе со значением.
    _, masked = taint.mask_secrets('password: "hunter2!"')
    assert "hunter2" not in masked
    assert taint.MASK in masked


# --- политика стоков ------------------------------------------------------

def test_search_with_secret_denied():
    decision = taint.check_sink("search", f"найди {TOKEN}")
    assert decision.allow is False
    assert decision.message == taint.MESSAGE_SECRET


def test_search_without_secret_allowed():
    assert taint.check_sink("search", "найди погоду").allow is True


def test_unknown_action_is_not_a_sink():
    # Действие вне таблицы не сток: иначе защита ломала бы обычные команды.
    assert taint.check_sink("volume_up", TOKEN).allow is True


def test_type_text_with_secret_denied():
    assert taint.check_sink("type_text", "password: hunter2").allow is False


def test_pii_alone_does_not_block_search():
    # Телефон в запросе — не повод отказывать: запрещены только секреты.
    assert taint.check_sink("search", PHONE).allow is True


# --- защита при исполнении ------------------------------------------------

def test_guard_action_blocks_and_reports(alerts):
    decision = taint.guard_action("search", {"target": "", "query": f"найди {TOKEN}"})
    assert decision.allow is False
    eventbus.bus().flush(timeout=1.0)
    assert len(alerts) == 1
    data = alerts[0].data
    assert data["destination"] == "action:search"
    assert data["action"] == "block"
    assert data["labels"] == ("secret",)
    assert TOKEN not in json.dumps(data, ensure_ascii=False)


def test_guard_action_allows_clean_command(alerts):
    assert taint.guard_action("search", {"query": "погода"}).allow is True
    eventbus.bus().flush(timeout=1.0)
    assert alerts == []


def test_guard_action_fails_closed_when_check_breaks(monkeypatch, alerts):
    def boom(text):
        raise RuntimeError("детектор сломался")

    monkeypatch.setattr(taint, "detect", boom)
    decision = taint.guard_action("search", {"query": "что угодно"})
    assert decision.allow is False
    assert decision.message == taint.MESSAGE_GUARD_FAILED
    eventbus.bus().flush(timeout=1.0)
    assert alerts and alerts[0].data["action"] == "block"


def test_guard_action_tolerates_missing_values():
    assert taint.guard_action("search", {"target": "", "query": ""}).allow is True
    assert taint.guard_action("volume_up", {}).allow is True


# --- снятие метки ---------------------------------------------------------

def test_declassify_requires_reason():
    with pytest.raises(ValueError):
        taint.declassify(taint.TaintSet.of(taint.Label.SECRET), "  ")
    assert taint.declassify(taint.detect(TOKEN), "пользователь сам попросил") == taint.EMPTY
