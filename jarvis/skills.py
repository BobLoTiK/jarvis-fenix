"""Навыки Феникса: папка с манифестом, инструкцией и правами.

Идея взята из agentskills.io: навык — это папка `skills/<имя>/`, в которой
лежит `manifest.json` (имя, описание, права, команды) и `SKILL.md` (полная
инструкция). Модель видит только имя и описание (первый уровень), полный
текст — по команде «что умеет навык X» (второй уровень). Команды навыка
включаются в общий реестр своих команд, только когда навык включён
(`active_skills`).

Права — не декорация: набор действий навыка сверяется с объявленными
правами при загрузке. Если навык использует действие, которого в манифесте
нет, он не загружается и попадает в журнал с причиной — «нет прав: files».

Формат манифеста (manifest.json):

    {
      "name": "focus",
      "version": 1,
      "description": "Что даёт навык — одна строка до 200 символов",
      "permissions": ["system"],
      "commands": [
        {"phrases": ["включи режим фокуса"], "steps": [
          {"action": "hotkey", "target": "win+d"}
        ]}
      ]
    }

Ошибка в одном навыке не ломает остальные и не мешает старту: испорченный
навык пропускается, причина — в `problems()` (её показывает «какие навыки`).
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Optional

log = logging.getLogger("jarvis.skills")

BASE_DIR = Path(__file__).resolve().parent.parent
SKILLS_DIR = BASE_DIR / "skills"

MANIFEST_NAME = "manifest.json"
BODY_NAME = "SKILL.md"

MAX_NAME_CHARS = 32
MAX_DESCRIPTION_CHARS = 200
MAX_BODY_CHARS = 4000
MAX_COMMANDS = 50

_NAME_RE = re.compile(r"^[a-z][a-z0-9_-]{1,31}$")

ALLOWED_PERMISSIONS = frozenset({"files", "system", "network", "clipboard", "memory"})

# Действия-члены семейств. Всё, что не перечислено, считается системным:
# лучше потребовать лишнее право, чем пропустить опасное действие.
_CLIPBOARD_ACTIONS = frozenset({
    "clipboard_read", "clipboard_copy_last", "clipboard_clear", "copy_selection",
})
_NETWORK_ACTIONS = frozenset({"search", "open_site"})
_FILES_ACTIONS = frozenset({
    "open_file", "open_folder", "list_folder", "create_file", "screenshot",
})
_MEMORY_ACTIONS = frozenset({
    "add_fact", "remember", "forget", "set_profile", "get_profile", "search_history",
    "add_goal", "list_goals", "close_goal", "remove_goal",
})


def permission_of(action: str) -> str:
    """Какое право нужно действию. Неизвестное — `system` (консервативно)."""
    name = str(action or "").strip().lower()
    if name in _CLIPBOARD_ACTIONS:
        return "clipboard"
    if name in _NETWORK_ACTIONS:
        return "network"
    if name in _FILES_ACTIONS:
        return "files"
    if name in _MEMORY_ACTIONS:
        return "memory"
    return "system"


@dataclass
class Skill:
    name: str
    description: str
    version: int
    permissions: frozenset
    commands: list
    body: str
    path: Path

    def as_dict(self) -> dict:
        return {
            "name": self.name,
            "description": self.description,
            "version": self.version,
            "permissions": sorted(self.permissions),
            "commands": len(self.commands),
        }


@dataclass
class Registry:
    """Результат разбора папки: навыки и причины отказов."""

    skills: list = field(default_factory=list)
    problems: list = field(default_factory=list)

    def get(self, name: str) -> Optional[Skill]:
        key = str(name or "").strip().lower()
        for skill in self.skills:
            if skill.name == key:
                return skill
        return None

    def names(self) -> list:
        return [skill.name for skill in self.skills]


def _read_json(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("манифест — не объект")
    return data


def _normalize_permissions(raw) -> frozenset:
    if raw is None:
        return frozenset()
    if not isinstance(raw, list):
        raise ValueError("permissions — не список")
    result = set()
    for item in raw:
        text = str(item or "").strip().lower()
        if text not in ALLOWED_PERMISSIONS:
            raise ValueError(f"неизвестное право: {text or '—'}")
        result.add(text)
    return frozenset(result)


def _commands_permissions(commands: Iterable) -> set:
    """Какие права реально нужны командам навыка."""
    needed = set()
    for entry in commands:
        if not isinstance(entry, dict):
            continue
        steps = entry.get("steps")
        if isinstance(steps, list) and steps:
            for step in steps:
                if isinstance(step, dict):
                    needed.add(permission_of(step.get("action")))
            continue
        # Старый формат: «action» — строка произвольной оболочки/exe.
        # Такое действие требует системного права, а не «как получится».
        needed.add("system")
    return needed


def parse_skill(folder: Path) -> tuple[Optional[Skill], Optional[str]]:
    """Разбирает одну папку. Возвращает (навык, None) или (None, причина)."""
    manifest_path = folder / MANIFEST_NAME
    body_path = folder / BODY_NAME
    if not folder.is_dir():
        return None, "не папка"
    if not manifest_path.is_file():
        return None, "нет manifest.json"
    if not body_path.is_file():
        return None, "нет SKILL.md"

    try:
        data = _read_json(manifest_path)
    except Exception as exc:
        return None, f"манифест не читается: {type(exc).__name__}"

    name = str(data.get("name") or "").strip().lower()
    if not _NAME_RE.match(name):
        return None, "имя: латиница, цифры, - и _, 2–32 символа"
    if name != folder.name.strip().lower():
        return None, "имя не совпадает с папкой"

    description = str(data.get("description") or "").strip()
    if not description:
        return None, "нет description"
    if len(description) > MAX_DESCRIPTION_CHARS:
        return None, "description длиннее 200 символов"

    version = data.get("version", 1)
    if not isinstance(version, int) or version < 1:
        return None, "version: целое ≥ 1"

    try:
        permissions = _normalize_permissions(data.get("permissions"))
    except ValueError as exc:
        return None, str(exc)

    commands = data.get("commands", [])
    if not isinstance(commands, list):
        return None, "commands — не список"
    if len(commands) > MAX_COMMANDS:
        return None, "слишком много команд"

    needed = _commands_permissions(commands)
    missing = needed - set(permissions)
    if missing:
        return None, "нет прав: " + ", ".join(sorted(missing))

    try:
        body = body_path.read_text(encoding="utf-8")
    except Exception as exc:
        return None, f"SKILL.md не читается: {type(exc).__name__}"
    if not body.strip():
        return None, "SKILL.md пустой"

    return (
        Skill(
            name=name,
            description=description,
            version=version,
            permissions=permissions,
            commands=commands,
            body=body,
            path=folder,
        ),
        None,
    )


def discover(root: Optional[Path] = None) -> Registry:
    """Сканирует папку навыков. Никогда не бросает исключений наружу."""
    base = Path(root) if root is not None else SKILLS_DIR
    registry = Registry()
    if not base.is_dir():
        return registry

    try:
        folders = sorted((p for p in base.iterdir() if p.is_dir()), key=lambda p: p.name)
    except Exception as exc:
        log.exception("skills: папка навыков не читается")
        registry.problems.append((str(base), f"папка не читается: {type(exc).__name__}"))
        return registry

    for folder in folders:
        skill, reason = parse_skill(folder)
        if skill is None:
            registry.problems.append((folder.name, reason or "неизвестная причина"))
            log.warning("skills: %s пропущен — %s", folder.name, reason)
            continue
        registry.skills.append(skill)
    return registry


def active_names(config) -> list:
    if config is None:
        return []
    raw = config.get("active_skills", [])
    if not isinstance(raw, list):
        return []
    return [str(item).strip().lower() for item in raw if str(item or "").strip()]


def enabled_skills(config, root: Optional[Path] = None) -> list:
    """Навыки, включённые в конфиге (только реально загрузившиеся)."""
    registry = discover(root)
    wanted = set(active_names(config))
    return [skill for skill in registry.skills if skill.name in wanted]


def commands(config, root: Optional[Path] = None) -> list:
    """Команды включённых навыков в формате реестра своих команд."""
    result = []
    for skill in enabled_skills(config, root):
        result.extend(skill.commands)
    return result


def set_active(config, name: str, enabled: bool, root: Optional[Path] = None) -> tuple[bool, str]:
    """Включает/выключает навык. Возвращает (изменилось, причина отказа)."""
    key = str(name or "").strip().lower()
    registry = discover(root)
    if registry.get(key) is None:
        return False, "навык не найден"
    current = active_names(config)
    if enabled:
        if key in current:
            return False, "уже включён"
        current.append(key)
    else:
        if key not in current:
            return False, "и так выключен"
        current = [item for item in current if item != key]
    config.set("active_skills", sorted(set(current)))
    return True, ""


def brief(config=None, root: Optional[Path] = None) -> str:
    """Первый уровень раскрытия: только имена и описания включённых навыков."""
    skills = enabled_skills(config, root) if config is not None else []
    if not skills:
        return ""
    lines = ["Навыки (подробности — спроси «что умеет навык <имя>»):"]
    for skill in skills:
        lines.append(f"- {skill.name}: {skill.description}")
    return "\n".join(lines)


def full(name: str, root: Optional[Path] = None) -> Optional[str]:
    """Второй уровень: полная инструкция навыка, с ограничением длины."""
    registry = discover(root)
    skill = registry.get(name)
    if skill is None:
        return None
    body = skill.body.strip()
    if len(body) > MAX_BODY_CHARS:
        body = body[:MAX_BODY_CHARS].rstrip() + "\n…(инструкция сокращена)"
    return body


def describe_all(root: Optional[Path] = None) -> str:
    """Человеческий список: что установлено, что включено."""
    registry = discover(root)
    if not registry.skills:
        problems = ""
        if registry.problems:
            problems = " Проблемных папок: " + ", ".join(
                f"{folder} ({reason})" for folder, reason in registry.problems[:3])
        return "Навыков нет: папка skills пуста." + problems
    return "Навыки: " + ", ".join(skill.name for skill in registry.skills) + "."


__all__ = [
    "ALLOWED_PERMISSIONS",
    "MAX_BODY_CHARS",
    "Registry",
    "SKILLS_DIR",
    "Skill",
    "active_names",
    "brief",
    "commands",
    "describe_all",
    "discover",
    "enabled_skills",
    "full",
    "parse_skill",
    "permission_of",
    "set_active",
]
