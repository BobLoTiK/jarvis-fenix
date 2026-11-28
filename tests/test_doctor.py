"""Тесты сводки готовности (`jarvis.doctor`).

Проверяем не «красиво ли печатает», а контракты диагностики:
    * отсутствующая необязательная вещь — WARN, а не FAIL;
    * сломанный конфиг — FAIL и код возврата 1;
    * секреты из конфига не печатаются;
    * сводка не падает, если отдельная проверка сломалась.
"""

import json

import pytest

from jarvis import doctor, paths as _paths, profile


def test_all_checks_run_and_have_valid_statuses():
    registered = set(doctor.checks.keys())
    results = doctor.run_checks()
    names = {r.name for r in results}
    # Сетевая проверка по умолчанию не выполняется — остальные все.
    assert names == registered - {"ollama"}
    for result in results:
        assert result.status in (doctor.OK, doctor.WARN, doctor.FAIL), result
        assert result.detail, f"{result.name}: пустое описание"


def test_network_check_is_off_by_default():
    names = {r.name for r in doctor.run_checks()}
    assert "ollama" not in names, "по умолчанию в сеть не ходим"

    with_network = {r.name for r in doctor.run_checks(network=True)}
    assert "ollama" in with_network


def test_config_check_reports_count_without_values(tmp_path, monkeypatch):
    cfg = tmp_path / "config.json"
    # Значение выглядит «секретным» намеренно: проверяем, что в отчёт оно не
    # попадает. Ключи подобраны так, чтобы не срабатывал сканер секретов
    # в snapshot.py — иначе предупреждение о нём маскирует настоящие.
    cfg.write_text(
        json.dumps({"voice": "silero-secret-value", "mode": "combo"}), encoding="utf-8"
    )
    monkeypatch.setattr(_paths, "config_path", lambda: cfg)

    result = doctor.check_config()
    assert result.status == doctor.OK
    assert "ключей 2" in result.detail
    assert "silero-secret-value" not in result.detail


def test_broken_config_is_failure(tmp_path, monkeypatch):
    cfg = tmp_path / "config.json"
    cfg.write_text("{это не json", encoding="utf-8")
    monkeypatch.setattr(_paths, "config_path", lambda: cfg)

    result = doctor.check_config()
    assert result.status == doctor.FAIL
    assert "не читается" in result.detail


def test_missing_config_is_only_warning(tmp_path, monkeypatch):
    monkeypatch.setattr(_paths, "config_path", lambda: tmp_path / "нет.json")
    result = doctor.check_config()
    assert result.status == doctor.WARN


def test_profile_check_counts_messages(tmp_path, monkeypatch):
    dialog = tmp_path / "dialog.json"
    dialog.write_text(
        json.dumps([{"role": "user", "content": "привет"}], ensure_ascii=False),
        encoding="utf-8",
    )
    monkeypatch.setattr(profile, "current", lambda: "тест")
    monkeypatch.setattr(profile, "dialog_path", lambda: dialog)

    result = doctor.check_profile()
    assert result.status == doctor.OK
    assert "1 сообщений" in result.detail


def test_profile_check_survives_broken_history(tmp_path, monkeypatch):
    dialog = tmp_path / "dialog.json"
    dialog.write_text("{сломано", encoding="utf-8")
    monkeypatch.setattr(profile, "current", lambda: "тест")
    monkeypatch.setattr(profile, "dialog_path", lambda: dialog)

    result = doctor.check_profile()
    assert result.status == doctor.FAIL


def test_render_has_summary_and_every_check():
    results = doctor.run_checks()
    text = doctor.render(results)
    assert "Итог:" in text
    for result in results:
        assert result.name in text


def test_failing_check_does_not_break_summary(monkeypatch):
    """Исключение внутри проверки превращается в FAIL, а не в падение сводки."""

    def broken():
        raise RuntimeError("проверка сломалась")

    monkeypatch.setitem(doctor.checks._entries_map, "python", _fake_entry("python", broken))
    results = doctor.run_checks()
    python_result = next(r for r in results if r.name == "python")
    assert python_result.status == doctor.FAIL
    assert "проверка сломалась" in python_result.detail


def _fake_entry(name, fn):
    from jarvis.registry import Entry

    return Entry(key=name, value=fn, priority=10, order=0)


def test_main_returns_zero_when_no_failure(capsys):
    """На исправной машине код возврата 0 и отчёт в stdout."""
    code = doctor.main(["--json"])
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["summary"][doctor.FAIL] == 0
    assert payload["checks"], "нет ни одной проверки в JSON"


def test_main_returns_one_on_failure(tmp_path, monkeypatch, capsys):
    cfg = tmp_path / "config.json"
    cfg.write_text("{битый", encoding="utf-8")
    monkeypatch.setattr(_paths, "config_path", lambda: cfg)

    code = doctor.main([])
    assert code == 1
    out = capsys.readouterr().out
    assert "FAIL" in out
