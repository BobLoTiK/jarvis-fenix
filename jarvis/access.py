"""Режимы доступа: обычный и гостевой.

Мотив из практики DSH: отказ по политике должен быть явным и не обходиться
повторной попыткой в другой формулировке. Гостевой режим нужен, когда за
компьютером не хозяин: Феникс отвечает и разговаривает, но личные данные,
история и системные действия закрыты.

Правила, зашитые в код:
    * режим — одно значение в config (`access_mode`), не «настройка на
      лету» в нескольких местах;
    * в гостевом режиме одинаковый отказ на любую формулировку: повтор не
      меняет состояние, подсказок «попробуй иначе» нет;
    * из гостевого режима выходит только тот, кто знает пароль (если он
      настроен); без пароля режим снимается свободно — иначе получился бы
      замок без ключа;
    * режим не прячется от пользователя: «какой режим доступа» отвечает
      всегда.
"""

from __future__ import annotations

import logging
from typing import Optional

log = logging.getLogger("jarvis.access")

MODE_NORMAL = "normal"
MODE_GUEST = "guest"
MODES = (MODE_NORMAL, MODE_GUEST)
CONFIG_KEY = "access_mode"

MODE_HUMAN = {MODE_NORMAL: "обычный", MODE_GUEST: "гостевой"}

# Действия, которые гостевой режим не выполняет. Список — единственное
# место решения: он же проверяется в execute_intent, поэтому новые
# действия не проскочат мимо политики случайно.
RESTRICTED_ACTIONS = frozenset({
    # Профиль и личные факты
    "delete_profile", "set_profile", "get_profile", "open_profile",
    # Буфер обмена (в нём бывают пароли и переписка)
    "clipboard_read", "copy_selection", "clipboard_copy_last", "clipboard_clear",
    # История разговоров
    "search_history",
    # Конфиг и журналы
    "open_config", "open_log",
    # Личные цели
    "add_goal", "list_goals", "close_goal", "remove_goal",
})

REFUSAL_GUEST = (
    "Не выполняю: включён гостевой режим — личные данные и системные действия "
    "в нём закрыты. Повтор не поможет: это не недоразумение, а режим."
)
REFUSAL_LEAVE_NEEDS_PASSWORD = (
    "Чтобы выйти из гостевого режима, скажи пароль."
)


def normalize_mode(value) -> str:
    """Всё, что не guest, — обычный режим: мусор в конфиге не запирает дом."""
    text = str(value or "").strip().lower()
    return MODE_GUEST if text in ("guest", "гостевой", "гость", "гостя") else MODE_NORMAL


def mode_of(config) -> str:
    """Текущий режим. Без конфига — обычный (не запираем тесты и CLI)."""
    if config is None:
        return MODE_NORMAL
    try:
        value = config.get(CONFIG_KEY, MODE_NORMAL)
    except Exception:
        log.debug("access: конфиг не ответил на get, считаю обычный режим")
        return MODE_NORMAL
    return normalize_mode(value)


def is_guest(config) -> bool:
    return mode_of(config) == MODE_GUEST


def set_mode(config, mode: str) -> str:
    """Пишет режим в конфиг. Возвращает то, что реально записалось."""
    value = normalize_mode(mode)
    if config is not None:
        config.set(CONFIG_KEY, value)
    log.info("access: режим доступа → %s", value)
    return value


def restricted(action: str) -> bool:
    return str(action or "") in RESTRICTED_ACTIONS


def check(action: str, config) -> Optional[str]:
    """Отказ для действия в гостевом режиме, иначе None."""
    if not is_guest(config):
        return None
    if not restricted(action):
        return None
    log.info("access: действие %r отклонено гостевым режимом", action)
    return REFUSAL_GUEST


def leave_needs_password(config) -> bool:
    """Нужен ли пароль, чтобы выйти из гостя (он настроен у хозяина?)."""
    if not is_guest(config):
        return False
    if config is None:
        return False
    try:
        return bool(str(config.get("danger_password") or "").strip())
    except Exception:
        return False


def describe(config) -> str:
    mode = mode_of(config)
    if mode == MODE_GUEST:
        return "Режим доступа: гостевой. Личные данные и системные действия закрыты."
    return "Режим доступа: обычный. Доступны личные данные и системные действия."


__all__ = [
    "CONFIG_KEY",
    "MODE_GUEST",
    "MODE_HUMAN",
    "MODE_NORMAL",
    "MODES",
    "REFUSAL_GUEST",
    "REFUSAL_LEAVE_NEEDS_PASSWORD",
    "RESTRICTED_ACTIONS",
    "check",
    "describe",
    "is_guest",
    "leave_needs_password",
    "mode_of",
    "normalize_mode",
    "restricted",
    "set_mode",
]
