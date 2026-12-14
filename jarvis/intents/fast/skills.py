"""Навыки голосом: список, включение, выключение и полная инструкция.

Первый уровень — «какие навыки»: имена, описания и статус (коротко).
Второй уровень — «что умеет навык X»: полный SKILL.md, только когда попросят.
Так инструкция не занимает место в промпте, пока не понадобилась.
"""

import logging
import re

from jarvis import skills

log = logging.getLogger("jarvis.intents")

_ENABLE = re.compile(r"(включи|загрузи|подключи|активируй)\s+навык\s+(\S+)")
_DISABLE = re.compile(r"(выключи|отключи|убери|деактивируй)\s+навык\s+(\S+)")
_FULL = re.compile(
    # Слово «навык» обязательно: «что умеет феникс» — не про навыки.
    r"(?:что\s+умеет|покажи|открой|инструкц\w*\s+(?:по\s+)?)\s+навык\w*\s*(\S+)?"
)
_LIST = re.compile(r"(какие|список|покажи|есть)\s+навык|навык\w*\s+включен")


def _list_reply(config) -> str:
    registry = skills.discover()
    if not registry.skills:
        return skills.describe_all()

    active = set(skills.active_names(config))
    parts = []
    for skill in registry.skills:
        mark = "включён" if skill.name in active else "выключен"
        parts.append(f"{skill.name} ({mark}): {skill.description}")
    text = "Навыки: " + "; ".join(parts) + "."
    if registry.problems:
        shown = ", ".join(f"{folder} ({reason})"
                          for folder, reason in registry.problems[:3])
        text += f" Пропущены: {shown}."
    return text


def skills_fast(handler, cmd: str) -> str | None:
    config = getattr(handler, "config", None)

    m = _ENABLE.search(cmd)
    if m:
        name = m.group(2).rstrip(".,!?")
        changed, reason = skills.set_active(config, name, True)
        if not changed:
            if reason == "навык не найден":
                return f"Навык «{name}» не найден. {skills.describe_all()}"
            return f"Навык «{name}» уже включён."
        from jarvis.intents.fast.custom import reload_custom
        reload_custom(handler)
        return f"Навык «{name}» включён: его команды доступны."

    m = _DISABLE.search(cmd)
    if m:
        name = m.group(2).rstrip(".,!?")
        changed, reason = skills.set_active(config, name, False)
        if not changed:
            if reason == "навык не найден":
                return f"Навык «{name}» не найден. {skills.describe_all()}"
            return f"Навык «{name}» и так выключен."
        from jarvis.intents.fast.custom import reload_custom
        reload_custom(handler)
        return f"Навык «{name}» выключен."

    m = _FULL.search(cmd)
    if m:
        name = (m.group(1) or "").rstrip(".,!?")
        if not name:
            return _list_reply(config)
        body = skills.full(name)
        if body is None:
            return f"Навык «{name}» не найден. {skills.describe_all()}"
        registry = skills.discover()
        skill = registry.get(name)
        rights = ", ".join(sorted(skill.permissions)) if skill and skill.permissions else "нет"
        return f"Навык «{skill.name if skill else name}» (права: {rights}).\n\n{body}"

    if _LIST.search(cmd):
        return _list_reply(config)

    return None
