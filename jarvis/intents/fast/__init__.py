"""Реестр быстрых обработчиков.

Порядок = приоритет (`jarvis.registry.FastHandlerRegistry`): специфичные
обработчики ВЫШЕ общих. `open_profile` выше `open` — иначе `open_fast`
съест «открой профиль».

Каждая функция: (handler, cmd) -> str | None.

Таблица `_HANDLERS` — единственный источник правды: она заполняет реестр
(для чтения списка, диагностики и подключения плагинов), а
`build_registry()` возвращает прежний список пар (имя, вызываемое),
привязанный к конкретному handler.
"""

from jarvis.intents.fast.custom import match_custom, load_custom
from jarvis.intents.fast.small_talk import small_talk
from jarvis.intents.fast.music import music_fast
from jarvis.intents.fast.screenshot import screenshot_fast
from jarvis.intents.fast.uia import uia_fast
from jarvis.intents.fast.open import open_fast, open_profile_fast
from jarvis.intents.fast.voices import voices_fast
from jarvis.intents.fast.packs import packs_fast
from jarvis.intents.fast.skills import skills_fast
from jarvis.intents.fast.timers import timers_fast
from jarvis.intents.fast.goals import goals_fast
from jarvis.intents.fast.tasks import tasks_fast
from jarvis.intents.fast.persona import persona_fast
from jarvis.intents.fast.profile import profile_fast
from jarvis.intents.fast.memory import memory_fast
from jarvis.intents.fast.access import access_fast
from jarvis.intents.fast.history import history_fast
from jarvis.intents.fast.system import system_fast
from jarvis.intents.fast.debug import debug_fast
from jarvis.intents.fast.undo import undo_fast
from jarvis.intents.fast.correction import correction_fast
from jarvis.intents.fast.weather import weather_currency_fast
from jarvis.registry import FastHandlerRegistry

__all__ = ["build_registry", "load_custom", "match_custom"]


# Порядок и приоритеты зафиксированы исторически: менять — вместе с тестом
# tests/test_fast_registry.py, где этот порядок записан как контракт.
_HANDLERS = (
    ("custom", 10, match_custom),
    ("small_talk", 20, small_talk),
    ("music", 30, music_fast),
    ("screenshot", 40, screenshot_fast),
    ("uia", 50, uia_fast),
    ("open_profile", 60, open_profile_fast),
    ("open", 70, open_fast),
    ("voices", 80, voices_fast),
    ("packs", 90, packs_fast),
    # Навыки — рядом с паками: папки с манифестом и своими командами.
    ("skills", 95, skills_fast),
    ("timers", 100, timers_fast),
    # Цели выше задач: «добавь цель доделать отчёт» не должно стать
    # задачей списка «добавь цель доделать отчёт».
    ("goals", 105, goals_fast),
    ("tasks", 110, tasks_fast),
    # Режим доступа — рядом с профилем: «гостевой режим» не должен
    # уходить в свободный чат и не должен спорить с режимами работы.
    ("access", 115, access_fast),
    ("persona", 120, persona_fast),
    ("profile", 130, profile_fast),
    # Поиск по истории — рядом с памятью, но ниже: «какая память» должно
    # попадать в memory_fast, а не в поиск по диалогу.
    ("history", 140, history_fast),
    ("memory", 150, memory_fast),
    ("system", 160, system_fast),
    ("debug", 170, debug_fast),
    ("correction", 180, correction_fast),
    ("undo", 190, undo_fast),
    ("weather_currency", 200, weather_currency_fast),
)


def _bind(fn):
    """Фабрика: реестр хранит фабрики, а не привязки к одному handler."""

    def factory(handler):
        return lambda cmd: fn(handler, cmd)

    return factory


def _ensure_registered() -> None:
    """Заполняет реестр один раз. Повторный импорт не плодит дубликаты."""
    if FastHandlerRegistry.size() == len(_HANDLERS):
        return
    FastHandlerRegistry.clear()
    for name, priority, fn in _HANDLERS:
        FastHandlerRegistry.register_value(name, _bind(fn), priority=priority)


def build_registry(handler) -> list:
    """Собирает реестр для конкретного handler'а в порядке приоритетов."""
    _ensure_registered()
    return [
        (name, factory(handler))
        for name, factory in FastHandlerRegistry.items()
    ]
