# -*- coding: utf-8 -*-
"""Страж: имена вложений релиза не разъезжаются с тем, что ждёт обновлятор.

Статический: ни сети, ни сборки. Читает .github/workflows/release.yml как текст
и сверяет его с jarvis.updater.ASSET_NAMES / SUMS_NAME и jarvis.__version__.
"""
import re
from pathlib import Path

import pytest

from jarvis import __version__
from jarvis.updater import ASSET_NAMES, SUMS_NAME

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "release.yml"

# Имя вложения, которое workflow собирает из версии: Feniks_Setup_$v.exe.
_ASSET_RE = re.compile(r'Feniks_(?:Fast_)?Setup_\$\{?[A-Za-z_][A-Za-z0-9_]*\}?\.exe')


def _workflow_text():
    assert WORKFLOW.is_file(), f"нет workflow релиза: {WORKFLOW}"
    return WORKFLOW.read_text(encoding="utf-8")


def _step_block(text, title):
    """Текст шага от «- name: <title>» до следующего шага того же уровня."""
    match = re.search(r'(?m)^(?P<indent> +)- name: ' + re.escape(title) + r'\s*$', text)
    assert match, f"в release.yml нет шага «{title}»"
    start = match.end()
    indent = len(match.group("indent"))
    nxt = re.search(r'(?m)^ {0,%d}- ' % indent, text[start:])
    return text[start:start + nxt.start()] if nxt else text[start:]


def _published_names(text):
    """Имена, под которыми workflow кладёт вложения в релиз (версия подставлена)."""
    block = _step_block(text, "Вложения под ASCII-именами и контрольные суммы")
    found = {_ASSET_RE.search(line).group(0) for line in block.splitlines()
             if _ASSET_RE.search(line)}
    assert found, "шаг ASCII-имён не формирует ни одного Feniks_*_Setup_$v.exe"
    return {name.replace("$v", __version__) for name in found}


def test_updater_asset_names_match_release_workflow():
    """То, что updater ищет по версии, workflow реально публикует под ASCII-именем."""
    published = _published_names(_workflow_text())
    expected = {template.format(version=__version__) for template in ASSET_NAMES.values()}
    missing = expected - published
    assert not missing, (
        f"updater ждёт {sorted(missing)}, а release.yml такие имена не формирует "
        f"(публикует: {sorted(published)})")


def test_release_job_publishes_on_tag_and_checks_version():
    """Есть джоба, создающая релиз по тегу, и шаг сверки тега с jarvis/__init__.py."""
    text = _workflow_text()
    job = re.search(r'(?m)^ {2}publish:\s*$', text)
    assert job, "в release.yml нет джобы publish — некому публиковать релиз"
    body = text[job.end():]
    nxt = re.search(r'(?m)^ {2}[A-Za-z0-9_-]+:\s*$', body)
    body = body[:nxt.start()] if nxt else body
    assert re.search(r"if:\s*.*github\.ref_type\s*==\s*'tag'", body), (
        "джоба publish больше не ограничена тегом: релиз может создаться без тега")
    assert "gh release create" in body, (
        "джоба publish не создаёт релиз (нет «gh release create»)")
    assert _step_block(text, "Сверить тег с jarvis/__init__.py"), (
        "нет шага сверки тега с jarvis/__init__.py")


def test_sha256sums_shared_by_workflow_and_updater():
    """Контрольные суммы называются одинаково у обеих сторон."""
    text = _workflow_text()
    assert SUMS_NAME == "SHA256SUMS.txt", f"updater.SUMS_NAME изменился: {SUMS_NAME}"
    assert SUMS_NAME in text, f"release.yml больше не упоминает {SUMS_NAME}"
    assert re.search(r'\$hash\s{2}\$', text), (
        "release.yml больше не пишет строку сумм в формате «хеш  имя» (два пробела)")


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
