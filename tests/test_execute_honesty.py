"""Неудача действия — честный ответ, а не тихий уход в свободный чат.

В `jarvis/intents/execute.py` обработчик вернул `None` — и стадия `llm`
продолжала как будто команды не было: фраза уходила в чат, а пользователь
слышал рассуждение вместо «не получилось». Здесь проверяется, что отказ
системного действия произносится словами, а без цели («сверни окно») Феникс
переспрашивает.
"""

from unittest.mock import patch

import pytest

from jarvis.intents import execute as ex


class NoHistory:
    """history в этих отказах не должен вызываться — пусть падает, если вызван."""

    def push(self, payload):
        raise AssertionError(f"история не должна писаться при отказе: {payload!r}")


def run(action, **intent):
    return ex.execute_intent(None, {"action": action, **intent})


@pytest.mark.parametrize(
    "action,intent,patch_target,patch_value,expected",
    [
        ("set_volume", {"percent": 40}, "actions.set_volume", False,
         "Не удалось изменить громкость."),
        ("get_volume", {}, "actions.get_volume", None, "Громкость недоступна."),
        ("set_brightness", {"percent": 70}, "actions.set_brightness", False,
         "Не удалось изменить яркость: монитор не отвечает на управление."),
        ("get_brightness", {}, "actions.get_brightness", None,
         "Яркость недоступна: монитор не отвечает на управление."),
        ("media_key", {"key": "next"}, "actions.media_key", False,
         "Не удалось: медиа-клавиша не сработала."),
        ("switch_layout", {}, "actions.switch_layout", False,
         "Не удалось переключить раскладку."),
        ("set_layout_ru", {}, "actions.set_layout_ru", False,
         "Не удалось переключить раскладку."),
        ("set_layout_en", {}, "actions.set_layout_en", False,
         "Не удалось переключить раскладку."),
    ],
)
def test_failed_action_is_spoken_not_silent(action, intent, patch_target, patch_value, expected):
    module, attr = patch_target.split(".")
    with patch(f"jarvis.{module}.{attr}", return_value=patch_value):
        reply = ex.execute_intent(NoHistory(), {"action": action, **intent})
    assert reply == expected


def test_unknown_layout_is_reported():
    with patch("jarvis.actions.get_layout", return_value=None):
        assert run("get_layout") == "Раскладку не определил."


@pytest.mark.parametrize(
    "action,expected",
    [
        ("minimize_window", "Какое окно свернуть? Скажи название."),
        ("maximize_window", "Какое окно развернуть? Скажи название."),
        ("activate_window", "На какое окно переключиться? Скажи название."),
    ],
)
def test_window_action_without_target_asks(action, expected):
    reply = ex.execute_intent(NoHistory(), {"action": action, "target": ""})
    assert reply == expected


def test_quiet_media_key_does_not_claim_success():
    with patch("jarvis.actions.media_key", return_value=False):
        assert run("media_key", key="play") != "Готово."
