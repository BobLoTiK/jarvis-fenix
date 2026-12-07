"""Режим доступа голосом: «гостевой режим», «выйти из гостевого режима».

Фразы выбраны так, чтобы не пересекаться с режимами работы
(`commands`/`llm`/`combo`): те реагируют на «режим команд», «режим ии» и
«обычный режим». Здесь — только слова про гостя и «режим доступа».

Выход из гостя с настроенным паролем идёт через обычный механизм
подтверждения: пароль спрашивает стадия, исполняет — `execute_intent`
(действие `set_access_mode`).
"""

import logging
import re

from jarvis import access

log = logging.getLogger("jarvis.intents")

_ENTER = re.compile(r"гостев\w*\s+(режим|доступ)|режим\s+гост(я|ю)|включи\s+гост")
_EXIT = re.compile(r"выйти\s+из\s+гостев\w*|снять\s+гостев\w*\s+режим|обычн\w*\s+доступ")
_STATUS = re.compile(r"какой\s+(режим\s+доступа|доступ)|режим\s+доступа")


def access_fast(handler, cmd: str) -> str | None:
    config = getattr(handler, "config", None)

    # Выход проверяется раньше входа: «выйти из гостевого режима» содержит
    # слова гостя, но это выход, а не повторный вход.
    if _EXIT.search(cmd):
        if not access.is_guest(config):
            return "Сейчас обычный режим — выходить не из чего."
        if access.leave_needs_password(config):
            return handler._ask_password({"action": "set_access_mode",
                                          "mode": access.MODE_NORMAL})
        access.set_mode(config, access.MODE_NORMAL)
        return "Вернул обычный режим доступа."

    if _ENTER.search(cmd):
        if access.is_guest(config):
            return "Гостевой режим уже включён."
        access.set_mode(config, access.MODE_GUEST)
        return ("Включил гостевой режим: личные данные и системные действия "
                "закрыты.")

    if _STATUS.search(cmd):
        return access.describe(config)

    return None
