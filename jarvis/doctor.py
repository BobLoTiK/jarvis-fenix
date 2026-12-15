"""Сводка готовности Феникса одной командой: `python -m jarvis.doctor`.

Зачем: при разборе «почему не работает» приходится по одному проверять
Python, окружение, конфиг, профиль, модели, пакеты, Ollama. Это одна
команда, которая говорит, что в порядке, что подозрительно и что сломано —
без запуска GUI, без микрофона и без сети (сеть — только по флагу).

Правила:
    * проверки ничего не меняют: чтение, `find_spec`, короткий HTTP-запрос;
    * секреты не печатаются: у конфига показывается только число ключей;
    * отсутствующая необязательная вещь — WARN, а не FAIL;
    * FAIL означает «так работать не будет» и даёт код возврата 1.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import logging
import platform
import sys
import tempfile
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

from jarvis import eventbus, paths as _paths, profile as _profile
from jarvis.registry import CheckRegistry

log = logging.getLogger("jarvis.doctor")

OK = "ok"
WARN = "warn"
FAIL = "fail"

_STATUS_ORDER = {FAIL: 0, WARN: 1, OK: 2}

# Необязательные пакеты: отсутствие — WARN. Ключ — как импортировать.
_OPTIONAL_PACKAGES = (
    ("flet", "интерфейс"),
    ("vosk", "распознавание Vosk"),
    ("faster_whisper", "распознавание Whisper"),
    ("pymorphy3", "морфология русского"),
    ("sounddevice", "звук"),
    ("numpy", "числа/аудио"),
)

checks = CheckRegistry()


@dataclass(frozen=True, slots=True)
class Result:
    """Итог одной проверки."""

    name: str
    status: str
    detail: str


def _result(name: str, status: str, detail: str) -> Result:
    return Result(name=name, status=status, detail=detail)


# ----------------------------------------------------------------------
# Проверки
# ----------------------------------------------------------------------


@checks.register("python", priority=10)
def check_python() -> Result:
    info = f"{platform.python_version()} ({platform.machine()})"
    if sys.version_info[:2] == (3, 11):
        return _result("python", OK, info)
    return _result(
        "python",
        WARN,
        f"{info} — проверенная версия проекта 3.11.x",
    )


@checks.register("venv", priority=20)
def check_venv() -> Result:
    prefix = Path(sys.prefix)
    in_venv = (prefix / "pyvenv.cfg").exists() or "venv" in prefix.name.lower()
    if in_venv:
        return _result("venv", OK, str(prefix))
    return _result(
        "venv",
        WARN,
        f"{prefix} — не виртуальное окружение; ожидается .venv311",
    )


@checks.register("user_dir", priority=30)
def check_user_dir() -> Result:
    root = _paths.user_dir()
    try:
        root.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=str(root), prefix="doctor-", suffix=".tmp"):
            pass
    except OSError as exc:
        return _result("user_dir", FAIL, f"{root}: {exc}")
    return _result("user_dir", OK, str(root))


@checks.register("config", priority=40)
def check_config() -> Result:
    path = _paths.config_path()
    if not path.exists():
        return _result("config", WARN, f"{path.name} ещё не создан (первый запуск)")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        return _result("config", FAIL, f"{path.name} не читается: {exc}")
    if not isinstance(data, dict):
        return _result("config", FAIL, f"{path.name}: ожидался объект")
    return _result("config", OK, f"{path.name}: ключей {len(data)}")


@checks.register("profile", priority=50)
def check_profile() -> Result:
    try:
        label = _profile.current()
        path = _profile.dialog_path()
    except Exception as exc:  # noqa: BLE001 — диагностика не падает
        return _result("profile", FAIL, f"профиль недоступен: {exc}")

    if not path.exists():
        return _result("profile", OK, f"«{label}»: истории ещё нет")

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        return _result("profile", FAIL, f"«{label}»: история не читается: {exc}")

    count = len(data) if isinstance(data, list) else 0
    return _result("profile", OK, f"«{label}»: {count} сообщений в истории")


@checks.register("models", priority=60)
def check_models() -> Result:
    models_dir = _paths.program_models_dir()
    whisper_dir = _paths.program_whisper_cache_dir()

    vosk_dirs = 0
    if models_dir.exists():
        try:
            vosk_dirs = sum(
                1 for p in models_dir.iterdir() if p.is_dir() and "vosk" in p.name.lower()
            )
        except OSError:
            vosk_dirs = 0

    has_whisper = whisper_dir.exists() and any(whisper_dir.iterdir()) if whisper_dir.exists() else False

    if vosk_dirs and has_whisper:
        return _result("models", OK, f"Vosk: {vosk_dirs}, кэш Whisper есть")
    if vosk_dirs or has_whisper:
        found = "Vosk" if vosk_dirs else "кэш Whisper"
        missing = "кэш Whisper" if vosk_dirs else "модель Vosk"
        return _result("models", WARN, f"есть {found}, нет {missing}")
    return _result("models", WARN, "модели не найдены — распознавание скачает при старте")


@checks.register("packages", priority=70)
def check_packages() -> Result:
    missing = []
    for module, purpose in _OPTIONAL_PACKAGES:
        try:
            found = importlib.util.find_spec(module) is not None
        except (ImportError, ValueError):
            found = False
        if not found:
            missing.append(f"{module} ({purpose})")

    if not missing:
        return _result("packages", OK, f"все {len(_OPTIONAL_PACKAGES)} на месте")
    return _result("packages", WARN, "нет: " + ", ".join(missing))


@checks.register("memory", priority=65)
def check_memory() -> Result:
    """Память фактов: сколько помню и нет ли ключей-синонимов."""
    try:
        from jarvis import learning, memory_policy

        facts = learning.all_facts()
    except Exception as exc:  # noqa: BLE001 — диагностика не падает
        return _result("memory", FAIL, f"факты не читаются: {exc}")

    result = memory_policy.review(facts)
    detail = f"{result.total} фактов" + _goals_note()
    if result.has_duplicates:
        pairs = "; ".join(f"«{a}» и «{b}»" for a, b in result.duplicates[:2])
        return _result(
            "memory",
            WARN,
            f"{detail}, похожие ключи: {pairs} — есть команда «почисти память фактов»",
        )
    return _result("memory", OK, detail)


def _config_for_checks():
    """Конфиг для диагностики: глобальный, а без приложения — из config.json."""
    from jarvis import config as config_module

    try:
        return config_module.get_global()
    except RuntimeError:
        path = _paths.config_path()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError) as exc:
            raise RuntimeError(
                f"config.json не читается: {type(exc).__name__}") from exc
        if not isinstance(data, dict):
            raise RuntimeError("config.json: ожидался объект")
        return data


@checks.register("access", priority=70)
def check_access() -> Result:
    """Режим доступа: обычный или гостевой (без записи и без пароля)."""
    try:
        from jarvis import access

        config = _config_for_checks()
        mode = access.mode_of(config)
    except Exception as exc:  # noqa: BLE001 — диагностика не падает
        return _result("access", WARN, f"режим не читается: {type(exc).__name__}")
    if mode == access.MODE_GUEST:
        return _result("access", OK, "гостевой: личные данные и системные действия закрыты")
    return _result("access", OK, "обычный: личные данные и системные действия доступны")


@checks.register("skills", priority=75)
def check_skills() -> Result:
    """Навыки: сколько найдено, включено и не пропущено ли сломанных."""
    try:
        from jarvis import skills

        registry = skills.discover()
        config = _config_for_checks()
        active = skills.active_names(config)
    except Exception as exc:  # noqa: BLE001 — диагностика не падает
        return _result("skills", WARN, f"навыки не читаются: {type(exc).__name__}")
    detail = f"навыков {len(registry.skills)}, включено {len(active)}"
    if registry.problems:
        shown = ", ".join(f"{folder} ({reason})" for folder, reason in registry.problems[:3])
        return _result("skills", WARN, f"{detail}; пропущены: {shown}")
    return _result("skills", OK, detail)


def _goals_note() -> str:
    """Сколько целей в профиле: это тоже память, но не факты о человеке."""
    try:
        from jarvis import goals

        total = len(goals.all_goals())
        if not total:
            return ""
        return f", целей открыто {len(goals.open_goals())} из {total}"
    except Exception:  # noqa: BLE001 — диагностика не падает
        return ", цели не читаются"


@checks.register("events", priority=80)
def check_events() -> Result:
    stats = eventbus.bus().stats()
    detail = (
        f"опубликовано {stats['published']}, отброшено {stats['dropped']}, "
        f"подписчиков {stats['subscribers']}"
    )
    if stats["dropped"]:
        return _result("events", WARN, detail + " — очередь переполнялась")
    return _result("events", OK, detail)


@checks.register("ollama", priority=90)
def check_ollama() -> Result:
    """Проверка Ollama — только по флагу `--network` (по умолчанию не ходим)."""
    url = "http://127.0.0.1:11434/api/tags"
    try:
        with urllib.request.urlopen(url, timeout=1.5) as response:
            payload = json.loads(response.read().decode("utf-8", "replace") or "{}")
    except (urllib.error.URLError, OSError) as exc:
        return _result("ollama", WARN, f"не отвечает: {type(exc).__name__}")
    except (json.JSONDecodeError, ValueError):
        return _result("ollama", WARN, "ответ не JSON")

    models = payload.get("models") or []
    if not isinstance(models, list):
        models = []
    return _result("ollama", OK, f"запущена, моделей {len(models)}")


def run_checks(*, network: bool = False) -> List[Result]:
    """Прогоняет все зарегистрированные проверки, кроме сетевых без флага."""
    results: List[Result] = []
    for name, check in checks.items():
        if name == "ollama" and not network:
            continue
        try:
            result = check()
        except Exception as exc:  # noqa: BLE001 — проверка не должна ломать сводку
            result = _result(name, FAIL, f"проверка упала: {type(exc).__name__}: {exc}")
        results.append(result)
    results.sort(key=lambda r: (_STATUS_ORDER.get(r.status, 9), r.name))
    return results


def summarize(results: List[Result]) -> dict:
    """Счётчики по статусам — для отчёта и для кода возврата."""
    summary = {OK: 0, WARN: 0, FAIL: 0}
    for result in results:
        summary[result.status] = summary.get(result.status, 0) + 1
    return summary


def render(results: List[Result]) -> str:
    """Текстовая сводка: сначала проблемы, потом всё остальное."""
    labels = {OK: "OK  ", WARN: "WARN", FAIL: "FAIL"}
    lines = [f"Феникс — готовность ({platform.node()})", ""]
    for result in results:
        lines.append(f"  {labels.get(result.status, '?   ')}  {result.name:<10} {result.detail}")
    summary = summarize(results)
    lines.append("")
    lines.append(
        f"Итог: {summary.get(OK, 0)} в порядке, {summary.get(WARN, 0)} предупреждений, "
        f"{summary.get(FAIL, 0)} ошибок."
    )
    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> int:
    """Точка входа CLI. 0 — без ошибок, 1 — есть FAIL."""
    parser = argparse.ArgumentParser(
        prog="jarvis.doctor",
        description="Сводка готовности Феникса: окружение, конфиг, профиль, модели.",
    )
    parser.add_argument("--network", action="store_true", help="проверить Ollama по HTTP")
    parser.add_argument("--json", action="store_true", help="вывести машинный JSON")
    args = parser.parse_args(argv)

    results = run_checks(network=args.network)
    summary = summarize(results)
    try:
        eventbus.publish(
            eventbus.EventType.DOCTOR_RUN,
            {"ok": summary.get(OK, 0), "warn": summary.get(WARN, 0), "fail": summary.get(FAIL, 0)},
        )
    except Exception:
        log.debug("Событие doctor не опубликовалось", exc_info=True)

    if args.json:
        payload = {
            "summary": summary,
            "checks": [
                {"name": r.name, "status": r.status, "detail": r.detail} for r in results
            ],
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(render(results))

    return 1 if summary.get(FAIL, 0) else 0


if __name__ == "__main__":
    raise SystemExit(main())
