"""doctor видит новые подсистемы: режим доступа и навыки."""

import json

from jarvis import config as config_module
from jarvis import doctor, skills


class FakeConfig:
    def __init__(self, data=None):
        self.data = dict(data or {})

    def get(self, key, default=None):
        return self.data.get(key, default)


def _skill(root, name, manifest=None):
    folder = root / name
    folder.mkdir(parents=True)
    data = manifest if manifest is not None else {
        "name": name, "version": 1, "description": "Полезный навык",
        "permissions": [], "commands": [],
    }
    (folder / "manifest.json").write_text(
        data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
    (folder / "SKILL.md").write_text("Инструкция.", encoding="utf-8")


def test_access_check_reports_guest_mode(monkeypatch):
    monkeypatch.setattr(config_module, "get_global",
                        lambda: FakeConfig({"access_mode": "guest"}))
    result = doctor.check_access()
    assert result.name == "access" and result.status == doctor.OK
    assert "гостевой" in result.detail


def test_access_check_reports_normal_mode(monkeypatch):
    monkeypatch.setattr(config_module, "get_global", lambda: FakeConfig())
    result = doctor.check_access()
    assert result.status == doctor.OK and "обычный" in result.detail


def test_access_check_survives_broken_config(tmp_path, monkeypatch):
    def boom():
        raise RuntimeError("нет конфига")

    monkeypatch.setattr(config_module, "get_global", boom)
    monkeypatch.setattr(doctor._paths, "config_path",
                        lambda: tmp_path / "config.json")
    result = doctor.check_access()
    assert result.status == doctor.WARN


def test_access_check_reads_config_file_without_app(tmp_path, monkeypatch):
    def boom():
        raise RuntimeError("Config не создан")

    path = tmp_path / "config.json"
    path.write_text(json.dumps({"access_mode": "guest"}), encoding="utf-8")
    monkeypatch.setattr(config_module, "get_global", boom)
    monkeypatch.setattr(doctor._paths, "config_path", lambda: path)
    result = doctor.check_access()
    assert result.status == doctor.OK and "гостевой" in result.detail


def test_skills_check_reads_config_file_without_app(tmp_path, monkeypatch):
    def boom():
        raise RuntimeError("Config не создан")

    path = tmp_path / "config.json"
    path.write_text(json.dumps({"active_skills": ["focus"]}), encoding="utf-8")
    monkeypatch.setattr(skills, "SKILLS_DIR", tmp_path / "skills")
    _skill(tmp_path / "skills", "focus")
    monkeypatch.setattr(config_module, "get_global", boom)
    monkeypatch.setattr(doctor._paths, "config_path", lambda: path)
    result = doctor.check_skills()
    assert result.status == doctor.OK and "включено 1" in result.detail


def test_skills_check_lists_a_good_skill(tmp_path, monkeypatch):
    monkeypatch.setattr(skills, "SKILLS_DIR", tmp_path)
    monkeypatch.setattr(config_module, "get_global", lambda: FakeConfig())
    _skill(tmp_path, "focus")
    result = doctor.check_skills()
    assert result.status == doctor.OK
    assert "навыков 1" in result.detail and "включено 0" in result.detail


def test_skills_check_counts_enabled(tmp_path, monkeypatch):
    monkeypatch.setattr(skills, "SKILLS_DIR", tmp_path)
    monkeypatch.setattr(config_module, "get_global",
                        lambda: FakeConfig({"active_skills": ["focus"]}))
    _skill(tmp_path, "focus")
    result = doctor.check_skills()
    assert result.status == doctor.OK and "включено 1" in result.detail


def test_skills_check_warns_about_broken_skill(tmp_path, monkeypatch):
    monkeypatch.setattr(skills, "SKILLS_DIR", tmp_path)
    monkeypatch.setattr(config_module, "get_global", lambda: FakeConfig())
    _skill(tmp_path, "broken", manifest="{не json")
    result = doctor.check_skills()
    assert result.status == doctor.WARN
    assert "broken" in result.detail


def test_skills_checks_are_registered_and_run():
    names = {result.name for result in doctor.run_checks()}
    assert "access" in names and "skills" in names
