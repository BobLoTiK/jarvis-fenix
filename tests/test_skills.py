"""Навыки: манифест, права, постепенное раскрытие и включение команд.

Проверяется главное: испорченный навык не ломает остальные, права из
манифеста сверяются с реальными действиями, а полная инструкция отдаётся
только по запросу, а не лежит в общем списке.
"""

import json

import pytest

from jarvis import skills
from jarvis.intents.fast.custom import load_custom
from jarvis.intents.fast.skills import skills_fast


class FakeConfig:
    def __init__(self, data=None):
        self.data = dict({"wake_words": ["феникс"]} if data is None else data)

    def get(self, key, default=None):
        return self.data.get(key, default)

    def set(self, key, value):
        self.data[key] = value
        return True


class FakeHandler:
    def __init__(self, config):
        self.config = config
        self.custom = []


def make_skill(root, name, *, description="Полезный навык", permissions=None,
               commands=None, body="Инструкция навыка.", manifest=None):
    folder = root / name
    folder.mkdir(parents=True)
    data = manifest if manifest is not None else {
        "name": name,
        "version": 1,
        "description": description,
        "permissions": permissions or [],
        "commands": commands if commands is not None else [],
    }
    (folder / "manifest.json").write_text(
        data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
    if body is not None:
        (folder / "SKILL.md").write_text(body, encoding="utf-8")
    return folder


@pytest.fixture
def root(tmp_path):
    base = tmp_path / "skills"
    base.mkdir()
    return base


# --- разбор манифеста -----------------------------------------------------

def test_valid_skill_is_loaded(root):
    make_skill(root, "focus", permissions=["system"], body="# Фокус\nвключи режим")
    registry = skills.discover(root)
    assert [skill.name for skill in registry.skills] == ["focus"]
    assert registry.problems == []
    assert registry.get("focus").description == "Полезный навык"


def test_discover_sorts_and_skips_broken(root):
    make_skill(root, "beta")
    make_skill(root, "alpha")
    (root / "broken").mkdir()
    (root / "broken" / "manifest.json").write_text("{не json", encoding="utf-8")
    registry = skills.discover(root)
    assert [skill.name for skill in registry.skills] == ["alpha", "beta"]
    assert registry.problems and registry.problems[0][0] == "broken"


def test_missing_manifest_is_reported(root):
    (root / "empty").mkdir()
    registry = skills.discover(root)
    assert registry.skills == []
    assert registry.problems == [("empty", "нет manifest.json")]


def test_missing_instruction_is_reported(root):
    make_skill(root, "nobody", body=None)
    registry = skills.discover(root)
    assert registry.skills == []
    assert registry.problems[0][1] == "нет SKILL.md"


def test_bad_name_is_reported(root):
    make_skill(root, "Плохое Имя")
    registry = skills.discover(root)
    assert registry.skills == []
    assert "имя" in registry.problems[0][1]


def test_name_must_match_folder(root):
    make_skill(root, "one", manifest={
        "name": "two", "description": "x", "version": 1,
        "permissions": [], "commands": [],
    })
    registry = skills.discover(root)
    assert registry.skills == []
    assert "совпадает" in registry.problems[0][1]


def test_long_description_is_reported(root):
    make_skill(root, "long", description="я" * 201)
    registry = skills.discover(root)
    assert registry.skills == []
    assert "длиннее" in registry.problems[0][1]


def test_unknown_permission_is_reported(root):
    make_skill(root, "root", permissions=["admin"])
    registry = skills.discover(root)
    assert registry.skills == []
    assert "неизвестное право" in registry.problems[0][1]


def test_empty_instruction_is_reported(root):
    make_skill(root, "blank", body="   ")
    registry = skills.discover(root)
    assert registry.problems[0][1] == "SKILL.md пустой"


def test_undeclared_permission_blocks_skill(root):
    make_skill(root, "files", permissions=["network"], commands=[
        {"phrases": ["создай файл"], "steps": [{"action": "create_file"}]},
    ])
    registry = skills.discover(root)
    assert registry.skills == []
    assert "нет прав: files" in registry.problems[0][1]


def test_legacy_shell_command_requires_system_rights(root):
    make_skill(root, "legacy", permissions=["files"], commands=[
        {"phrases": ["покажи ip"], "action": "cmd /k ipconfig"},
    ])
    registry = skills.discover(root)
    assert "нет прав: system" in registry.problems[0][1]


def test_declared_permissions_allow_skill(root):
    make_skill(root, "files", permissions=["files", "system"], commands=[
        {"phrases": ["создай файл"], "steps": [{"action": "create_file"}]},
    ])
    registry = skills.discover(root)
    assert [s.name for s in registry.skills] == ["files"]


def test_permission_of_known_actions():
    assert skills.permission_of("create_file") == "files"
    assert skills.permission_of("search") == "network"
    assert skills.permission_of("clipboard_read") == "clipboard"
    assert skills.permission_of("get_profile") == "memory"
    assert skills.permission_of("shutdown_pc") == "system"
    # Неизвестное действие трактуется консервативно.
    assert skills.permission_of("какое-то-новое-действие") == "system"


def test_as_dict_is_json_ready(root):
    make_skill(root, "focus", permissions=["system"], commands=[
        {"phrases": ["фокус"], "steps": [{"action": "hotkey", "target": "win+d"}]},
    ])
    skill = skills.discover(root).skills[0]
    assert skill.as_dict() == {
        "name": "focus", "description": "Полезный навык", "version": 1,
        "permissions": ["system"], "commands": 1,
    }


# --- постепенное раскрытие ------------------------------------------------

def test_brief_lists_only_enabled(root):
    make_skill(root, "focus", description="Собраться")
    make_skill(root, "noise", description="Шум")
    config = FakeConfig({"active_skills": ["focus"]})
    brief = skills.brief(config, root)
    assert "focus" in brief and "Собраться" in brief
    assert "noise" not in brief
    assert "Инструкция навыка." not in brief


def test_brief_is_empty_without_enabled(root):
    make_skill(root, "focus")
    assert skills.brief(FakeConfig({"active_skills": []}), root) == ""


def test_full_returns_body_and_truncates_long_text(root):
    make_skill(root, "focus", body="я" * (skills.MAX_BODY_CHARS + 100))
    body = skills.full("focus", root)
    assert len(body) < skills.MAX_BODY_CHARS + 100
    assert body.endswith("(инструкция сокращена)")


def test_full_unknown_skill_is_none(root):
    assert skills.full("нет-такого", root) is None


# --- включение и команды --------------------------------------------------

def test_set_active_adds_and_removes(root):
    make_skill(root, "focus")
    config = FakeConfig()
    changed, reason = skills.set_active(config, "focus", True, root)
    assert changed and reason == ""
    assert config.get("active_skills") == ["focus"]
    assert skills.set_active(config, "focus", True, root) == (False, "уже включён")
    assert skills.set_active(config, "focus", False, root)[0] is True
    assert config.get("active_skills") == []


def test_set_active_unknown_skill(root):
    make_skill(root, "focus")
    assert skills.set_active(FakeConfig(), "нет", True, root) == (False, "навык не найден")


def test_commands_only_from_enabled(root):
    make_skill(root, "focus", permissions=["system"], commands=[
        {"phrases": ["фокус"], "steps": [{"action": "hotkey", "target": "win+d"}]},
    ])
    make_skill(root, "other", permissions=["system"], commands=[
        {"phrases": ["другое"], "steps": [{"action": "hotkey", "target": "win+e"}]},
    ])
    assert skills.commands(FakeConfig(), root) == []
    enabled = FakeConfig({"active_skills": ["focus"]})
    assert [c["phrases"] for c in skills.commands(enabled, root)] == [["фокус"]]


def test_custom_commands_include_enabled_skill(root, monkeypatch):
    make_skill(root, "focus", permissions=["system"], commands=[
        {"phrases": ["фокус режим"], "steps": [{"action": "hotkey", "target": "win+d"}]},
    ])
    monkeypatch.setattr(skills, "SKILLS_DIR", root)
    config = FakeConfig({"active_skills": ["focus"]})
    entries = load_custom(config)
    assert any(entry[0] == ["фокус режим"] for entry in entries)


def test_custom_commands_do_not_include_disabled_skill(root, monkeypatch):
    make_skill(root, "focus", permissions=["system"], commands=[
        {"phrases": ["фокус режим"], "steps": [{"action": "hotkey", "target": "win+d"}]},
    ])
    monkeypatch.setattr(skills, "SKILLS_DIR", root)
    assert not any(entry[0] == ["фокус режим"] for entry in load_custom(FakeConfig()))


# --- голосовые команды ----------------------------------------------------

def test_list_command_shows_state(root, monkeypatch):
    monkeypatch.setattr(skills, "SKILLS_DIR", root)
    make_skill(root, "focus", description="Собраться")
    config = FakeConfig({"active_skills": ["focus"]})
    reply = skills_fast(FakeHandler(config), "какие навыки")
    assert "focus" in reply and "включён" in reply and "Собраться" in reply


def test_enable_command_updates_config(root, monkeypatch):
    monkeypatch.setattr(skills, "SKILLS_DIR", root)
    make_skill(root, "focus")
    handler = FakeHandler(FakeConfig())
    reply = skills_fast(handler, "включи навык focus")
    assert handler.config.get("active_skills") == ["focus"]
    assert "включён" in reply
    assert handler.custom is not None


def test_enable_unknown_skill_lists_available(root, monkeypatch):
    monkeypatch.setattr(skills, "SKILLS_DIR", root)
    make_skill(root, "focus")
    handler = FakeHandler(FakeConfig())
    reply = skills_fast(handler, "включи навык нет")
    assert "не найден" in reply and "focus" in reply


def test_disable_command(root, monkeypatch):
    monkeypatch.setattr(skills, "SKILLS_DIR", root)
    make_skill(root, "focus")
    handler = FakeHandler(FakeConfig({"active_skills": ["focus"]}))
    assert "выключен" in skills_fast(handler, "выключи навык focus")
    assert handler.config.get("active_skills") == []
    assert "выключен" in skills_fast(handler, "выключи навык focus")  # «и так выключен»


def test_full_command_returns_instructions(root, monkeypatch):
    monkeypatch.setattr(skills, "SKILLS_DIR", root)
    make_skill(root, "focus", permissions=["system"], body="# Фокус\nсделай тишину")
    reply = skills_fast(FakeHandler(FakeConfig()), "что умеет навык focus")
    assert "сделай тишину" in reply
    assert "права: system" in reply


def test_full_command_unknown_skill(root, monkeypatch):
    monkeypatch.setattr(skills, "SKILLS_DIR", root)
    make_skill(root, "focus")
    assert "не найден" in skills_fast(FakeHandler(FakeConfig()), "что умеет навык нет")


def test_unrelated_phrase_is_ignored(root, monkeypatch):
    monkeypatch.setattr(skills, "SKILLS_DIR", root)
    assert skills_fast(FakeHandler(FakeConfig()), "открой браузер") is None


def test_what_can_phrase_without_skill_word_is_not_hijacked(root, monkeypatch):
    """Любая фраза «что умеет X» — не про навыки, если нет слова «навык»."""
    monkeypatch.setattr(skills, "SKILLS_DIR", root)
    make_skill(root, "focus")
    for phrase in ("что умеет феникс", "что умеет погода",
                   "что умеет делать компьютер", "что умеет этот голос"):
        assert skills_fast(FakeHandler(FakeConfig()), phrase) is None, phrase


def test_skill_word_still_opens_full_instruction(root, monkeypatch):
    monkeypatch.setattr(skills, "SKILLS_DIR", root)
    make_skill(root, "focus", permissions=["system"])
    reply = skills_fast(FakeHandler(FakeConfig()), "что умеет навык focus")
    assert reply and "права: system" in reply
