"""Страж повторяющихся шагов.

Идея и набор механизмов адаптированы из open-jarvis/OpenJarvis,
`agents/loop_guard.py` (Apache-2.0): хеш одинаковых вызовов, детект
пинг-понга A-B-A-B, предупреждение до блокировки.

Наше отличие: ключ — нормализованная часть команды, а не имя инструмента
с аргументами, и первая реакция на зацикливание — предупреждение, а не
отказ. Блокировка на первом же повторе ломала бы нормальную речь:
«открой хром» два раза подряд — это не дефект.
"""

from __future__ import annotations

import logging
from collections import deque
from dataclasses import dataclass
from typing import Deque, Dict, Optional, Set

from jarvis import eventbus as events

log = logging.getLogger("jarvis.loopguard")


@dataclass(frozen=True, slots=True)
class LoopGuardConfig:
    """Пределы. Значения подобраны под голосовые команды, не под агентов."""

    enabled: bool = True
    # Сколько раз одна и та же часть разрешена, прежде чем это цикл.
    max_identical: int = 3
    # Окно детекта пинг-понга A-B-A-B / A-B-C-A-B-C.
    ping_pong_window: int = 6
    # Сначала предупредить, блокировать только на следующем повторе.
    warn_before_block: bool = True


@dataclass(slots=True)
class Verdict:
    """Результат проверки одного шага."""

    blocked: bool = False
    warned: bool = False
    reason: str = ""


class LoopGuard:
    """Считает повторы и пинг-понг в пределах одного разбора команды."""

    def __init__(self, config: Optional[LoopGuardConfig] = None) -> None:
        self._config = config or LoopGuardConfig()
        self._counts: Dict[str, int] = {}
        self._sequence: Deque[str] = deque(maxlen=max(2, self._config.ping_pong_window))
        self._warned: Set[str] = set()

    # ------------------------------------------------------------------
    # Проверка
    # ------------------------------------------------------------------

    def check(self, key: str) -> Verdict:
        """Проверяет шаг. Возвращает verdict; сам по себе ничего не делает."""
        if not self._config.enabled:
            return Verdict()
        key = str(key or "").strip()
        if not key:
            return Verdict()

        self._sequence.append(key)
        count = self._counts.get(key, 0) + 1
        self._counts[key] = count

        reason = ""
        if count > self._config.max_identical:
            reason = "identical"
        elif self._detect_ping_pong():
            reason = "ping_pong"

        if not reason:
            return Verdict()

        return self._decide(key, reason)

    def _decide(self, key: str, reason: str) -> Verdict:
        """Первая реакция — предупреждение, дальше — блок."""
        if self._config.warn_before_block and reason not in self._warned:
            self._warned.add(reason)
            log.info("Страж шагов: предупреждение (%s) на %r", reason, key)
            return Verdict(warned=True, reason=reason)

        log.info("Страж шагов: блокировка (%s) на %r", reason, key)
        try:
            events.publish(
                events.EventType.LOOP_GUARD_TRIGGERED,
                {"reason": reason},
            )
        except Exception:  # телеметрия не важнее работы
            log.debug("Событие стража не опубликовалось", exc_info=True)
        return Verdict(blocked=True, reason=reason)

    def _detect_ping_pong(self) -> bool:
        """A-B-A-B или A-B-C-A-B-C в хвосте последовательности."""
        sequence = list(self._sequence)
        for period in (2, 3):
            if len(sequence) >= period * 2:
                tail = sequence[-period * 2 :]
                pattern = tail[:period]
                if all(tail[i] == pattern[i % period] for i in range(len(tail))):
                    return True
        return False

    # ------------------------------------------------------------------
    # Служебное
    # ------------------------------------------------------------------

    @property
    def warned_reasons(self) -> Set[str]:
        return set(self._warned)

    def reset(self) -> None:
        self._counts.clear()
        self._sequence.clear()
        self._warned.clear()


__all__ = ["LoopGuard", "LoopGuardConfig", "Verdict"]
