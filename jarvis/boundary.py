"""BoundaryGuard — единая точка контроля исходящих данных.

Идея из open-jarvis/OpenJarvis, `security/boundary.py` (Apache-2.0):
один шлюз на всех выходах, режимы `redact` / `warn` / `block`, событие
безопасности в шину. Наше отличие принципиальное и осознанное: у них при
несобранном сканере шлюз пишет warning и продолжает работать **без
проверки**. Здесь это запрещено контрактом AGENTS: сломанный или
отсутствующий сканер — отказ (fail-closed), а не тихий проход.

Где применяется сейчас:
    * `cloud_llm.CloudLLM._post` — перед отправкой любого запроса наружу
      (`scan_payload` обходит строки запроса, поэтому маскировка не может
      сломать JSON);
    * действие из `taint.SINK_POLICY` — через `taint.guard_action`.

Правила:
    * текст не логируется и не попадает в события — только метки и решение;
    * пустой список сканеров — это отказ, а не «работаем без сканеров»;
    * исключение внутри сканера — отказ;
    * режим по умолчанию — `redact`: маскируем и отправляем, а не молчим.
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, field
from typing import Any, List, Optional, Protocol, Sequence, Tuple

from jarvis import eventbus, taint

log = logging.getLogger("jarvis.boundary")

MODE_REDACT = "redact"
MODE_WARN = "warn"
MODE_BLOCK = "block"
MODES: Tuple[str, ...] = (MODE_REDACT, MODE_WARN, MODE_BLOCK)

# Действия решения — стабильные строки для тестов и журнала.
ACTION_ALLOW = "allow"
ACTION_REDACT = "redact"
ACTION_WARN = "warn"
ACTION_BLOCK = "block"

REASON_NO_SCANNERS = "scanners_missing"
REASON_SCANNER_FAILED = "scanner_failed"
REASON_SECRET = "secret"

# Чем «сильнее» решение, тем выше приоритет при сведении нескольких строк.
_SEVERITY = {ACTION_ALLOW: 0, ACTION_WARN: 1, ACTION_REDACT: 2, ACTION_BLOCK: 3}


class Scanner(Protocol):
    """Сканер текста: возвращает метки и (возможно) исправленный текст."""

    def scan(self, text: str) -> Tuple["taint.TaintSet", str]:
        ...


class SecretScanner:
    """Сканер секретов: маскирует ключи, токены и пароли-присваивания."""

    def scan(self, text: str) -> Tuple["taint.TaintSet", str]:
        return taint.mask_secrets(text)


@dataclass(frozen=True, slots=True)
class ScanResult:
    """Итог проверки: что отправлять, какие метки нашли и чем это кончилось."""

    text: str = ""
    labels: "taint.TaintSet" = field(default_factory=lambda: taint.EMPTY)
    action: str = ACTION_ALLOW
    reason: str = ""

    @property
    def blocked(self) -> bool:
        return self.action == ACTION_BLOCK


class BoundaryGuard:
    """Шлюз на выходе. Один и тот же API для облака и для стоков действий."""

    def __init__(
        self,
        scanners: Optional[Sequence[Scanner]] = None,
        mode: str = MODE_REDACT,
    ) -> None:
        if mode not in MODES:
            raise ValueError(f"неизвестный режим boundary: {mode!r}")
        # None — «взять штатные», пустой список — «сканеров нет» (это отказ).
        self._scanners: List[Scanner] = (
            [SecretScanner()] if scanners is None else list(scanners)
        )
        self._mode = mode

    @property
    def mode(self) -> str:
        return self._mode

    # --- проверка -----------------------

    def _scan(self, text: str) -> ScanResult:
        """Проверка одной строки без событий: чистая функция решения."""
        if not self._scanners:
            # Тихого прохода без сканеров нет: это и есть слабое место
            # OpenJarvis, которое мы повторять не будем.
            return ScanResult(text, taint.EMPTY, ACTION_BLOCK, REASON_NO_SCANNERS)

        labels = taint.EMPTY
        current = text
        try:
            for scanner in self._scanners:
                found, current = scanner.scan(current)
                labels = labels | found
        except Exception:
            log.exception("Boundary: сканер сломался")
            return ScanResult(text, taint.EMPTY, ACTION_BLOCK, REASON_SCANNER_FAILED)

        if not labels:
            return ScanResult(current, labels, ACTION_ALLOW)
        if self._mode == MODE_WARN:
            return ScanResult(current, labels, ACTION_WARN, REASON_SECRET)
        if self._mode == MODE_BLOCK:
            return ScanResult(text, labels, ACTION_BLOCK, REASON_SECRET)
        return ScanResult(current, labels, ACTION_REDACT, REASON_SECRET)

    def scan_outbound(self, text: str, destination: str) -> ScanResult:
        """Проверяет исходящий текст. Никогда не бросает исключений наружу."""
        result = self._scan(text or "")
        if result.action != ACTION_ALLOW:
            self._alert(destination, result.action, result.labels.names(), result.reason)
        return result

    def scan_payload(self, payload: Any, destination: str) -> Tuple[Any, ScanResult]:
        """Проверяет структуру (dict/list) по строкам и возвращает её копию.

        Так маскировка не может испортить JSON: сканеры видят уже раскодированные
        строки, а сериализация идёт после. Решение агрегируется по самому
        строгому из строк — одного секрета достаточно, чтобы остановить запрос.
        """
        labels = taint.EMPTY
        worst: Optional[ScanResult] = None

        def walk(node: Any) -> Any:
            nonlocal labels, worst
            if isinstance(node, str):
                result = self._scan(node)
                labels = labels | result.labels
                if worst is None or _SEVERITY[result.action] > _SEVERITY[worst.action]:
                    worst = result
                return result.text
            if isinstance(node, list):
                return [walk(item) for item in node]
            if isinstance(node, dict):
                return {key: walk(value) for key, value in node.items()}
            return node

        guarded = walk(payload)
        result = ScanResult(
            text=worst.text if worst is not None else "",
            labels=labels,
            action=worst.action if worst is not None else ACTION_ALLOW,
            reason=worst.reason if worst is not None else "",
        )
        if result.action != ACTION_ALLOW:
            self._alert(destination, result.action, labels.names(), result.reason)
        return guarded, result

    @staticmethod
    def _alert(destination: str, action: str, labels: Tuple[str, ...], reason: str) -> None:
        eventbus.publish(
            eventbus.EventType.SECURITY_ALERT,
            {
                "destination": destination,
                "action": action,
                "labels": labels,
                "reason": reason,
            },
        )


_guard: Optional[BoundaryGuard] = None
_guard_lock = threading.Lock()


def guard() -> BoundaryGuard:
    """Общий шлюз процесса. Создаётся лениво, режим по умолчанию redact."""
    global _guard
    if _guard is not None:
        return _guard
    with _guard_lock:
        if _guard is None:
            _guard = BoundaryGuard()
        return _guard


def set_mode(mode: str) -> BoundaryGuard:
    """Меняет режим общего шлюза (редко; в тестах — обязательно)."""
    global _guard
    with _guard_lock:
        _guard = BoundaryGuard(mode=mode)
        return _guard


def reset() -> None:
    """Сбрасывает общий шлюз — для тестов."""
    global _guard
    with _guard_lock:
        _guard = None


__all__ = [
    "ACTION_ALLOW",
    "ACTION_BLOCK",
    "ACTION_REDACT",
    "ACTION_WARN",
    "BoundaryGuard",
    "MODE_BLOCK",
    "MODE_REDACT",
    "MODE_WARN",
    "MODES",
    "REASON_NO_SCANNERS",
    "REASON_SCANNER_FAILED",
    "REASON_SECRET",
    "ScanResult",
    "Scanner",
    "SecretScanner",
    "guard",
    "reset",
    "set_mode",
]
