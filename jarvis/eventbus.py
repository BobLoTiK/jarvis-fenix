"""Шина событий Феникса — асинхронная, с ограниченной очередью.

Идея и набор правил (изоляция сломанного подписчика, история событий,
синглтон) адаптированы из open-jarvis/OpenJarvis, `core/events.py`
(Apache-2.0). Отличие принципиальное: там подписчик исполняется в потоке
публикатора, у нас — в отдельном потоке-диспетчере.

Причина в наших контрактах: публикация происходит из потока, который
держит `cmd_lock` (обработка команды), из потока звука (`_say_lock`) и из
очереди GUI. Синхронный подписчик, которому нужно 50 мс, стал бы 50 мс
задержки на каждом событии и мог бы уронить взаимодействие блокировок.
Поэтому `publish()` только кладёт событие в очередь и не блокируется.

Правила:
    * публикация никогда не блокирует и не бросает исключений;
    * подписчик вызывается в потоке-диспетчере, его исключение логируется
      и не мешает остальным подписчикам;
    * очередь ограничена: при переполнении событие отбрасывается и
      считается в `stats()["dropped"]` — молчаливой потери нет;
    * история ограничена, нужна для диагностики и тестов;
    * событие не несёт пользовательский текст: только факты и длительности.

Поток-диспетчер создаётся лениво — импорт модуля не запускает ничего.
"""

from __future__ import annotations

import atexit
import logging
import queue
import threading
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Dict, List, Optional

log = logging.getLogger("jarvis.events")

# Пределы по умолчанию. Очередь шире, чем типичный всплеск событий одного
# хода (единицы), чтобы переполнение означало именно залипание диспетчера.
DEFAULT_QUEUE_SIZE = 512
DEFAULT_HISTORY_SIZE = 200


class EventType(str, Enum):
    """События, которые Феникс публикует на самом деле.

    Набор намеренно короткий: каждое событие ниже имеет реального
    публикатора в рабочем коде. Расширять — вместе с подписчиком.
    """

    COMMAND_START = "command_start"
    COMMAND_END = "command_end"
    COMMAND_ERROR = "command_error"
    MEMORY_STORED = "memory_stored"
    ASR_RECOGNIZED = "asr_recognized"
    ASR_REJECTED = "asr_rejected"
    TTS_START = "tts_start"
    TTS_END = "tts_end"
    LISTEN_START = "listen_start"
    LISTEN_STOP = "listen_stop"
    LOOP_GUARD_TRIGGERED = "loop_guard_triggered"
    DOCTOR_RUN = "doctor_run"
    SECURITY_ALERT = "security_alert"
    TASK_STARTED = "task_started"
    TASK_FINISHED = "task_finished"
    TASK_CANCELLED = "task_cancelled"


@dataclass(frozen=True, slots=True)
class Event:
    """Одно событие: тип, монотонная метка и данные без пользовательского текста."""

    type: EventType
    ts: float
    data: Dict[str, Any] = field(default_factory=dict)


Subscriber = Callable[[Event], None]

_STOP = object()


class EventBus:
    """Шина с одним потоком-диспетчером и ограниченной очередью."""

    def __init__(
        self,
        *,
        queue_size: int = DEFAULT_QUEUE_SIZE,
        history_size: int = DEFAULT_HISTORY_SIZE,
        name: str = "phoenix-events",
    ) -> None:
        if queue_size <= 0:
            raise ValueError("queue_size должен быть > 0")
        self._queue_size = queue_size
        self._history_size = max(0, history_size)
        self._name = name

        self._subscribers: Dict[EventType, List[Subscriber]] = {}
        self._lock = threading.Lock()
        self._queue: "queue.Queue[object]" = queue.Queue(maxsize=queue_size)
        self._thread: Optional[threading.Thread] = None
        self._closed = False

        self._published = 0
        self._delivered = 0
        self._dropped = 0
        self._failed = 0
        self._history: List[Event] = []

    # ------------------------------------------------------------------
    # Подписка
    # ------------------------------------------------------------------

    def subscribe(self, event_type: EventType, callback: Subscriber) -> None:
        """Регистрирует подписчика. Повторная подписка того же callable игнорируется."""
        if not callable(callback):
            raise TypeError("callback должен быть вызываемым")
        with self._lock:
            listeners = self._subscribers.setdefault(event_type, [])
            if callback not in listeners:
                listeners.append(callback)

    def unsubscribe(self, event_type: EventType, callback: Subscriber) -> None:
        """Снимает подписку. Отсутствие подписки — не ошибка."""
        with self._lock:
            listeners = self._subscribers.get(event_type, [])
            try:
                listeners.remove(callback)
            except ValueError:
                pass

    def subscribers_count(self, event_type: Optional[EventType] = None) -> int:
        with self._lock:
            if event_type is not None:
                return len(self._subscribers.get(event_type, []))
            return sum(len(v) for v in self._subscribers.values())

    # ------------------------------------------------------------------
    # Публикация
    # ------------------------------------------------------------------

    def publish(self, event_type: EventType, data: Optional[Dict[str, Any]] = None) -> Event:
        """Ставит событие в очередь. Не блокирует и не бросает.

        Возвращает созданное событие — даже если оно было отброшено из-за
        переполнения, чтобы вызывающий код мог логировать то же самое.
        """
        event = Event(
            type=event_type,
            ts=time.monotonic(),
            data=dict(data) if data else {},
        )
        if self._closed:
            return event

        self._ensure_worker()
        try:
            self._queue.put_nowait(event)
        except queue.Full:
            self._dropped += 1
            # Логируем редко: переполнение означает залипание, а не поток.
            if self._dropped in (1, 10, 100, 1000):
                log.warning(
                    "Шина событий переполнена (queue_size=%d), отброшено: %d",
                    self._queue_size,
                    self._dropped,
                )
        return event

    def emit(self, event_type: EventType, **data: Any) -> Event:
        """Короткая запись `publish(type, {...})` для читаемости на месте вызова."""
        return self.publish(event_type, data)

    # ------------------------------------------------------------------
    # Поток-диспетчер
    # ------------------------------------------------------------------

    def _ensure_worker(self) -> None:
        if self._thread is not None:
            return
        with self._lock:
            if self._thread is not None or self._closed:
                return
            thread = threading.Thread(
                target=self._worker,
                name=self._name,
                daemon=True,
            )
            thread.start()
            self._thread = thread

    def _worker(self) -> None:
        while True:
            item = self._queue.get()
            try:
                if item is _STOP:
                    return
                event = item
                self._published += 1
                self._record(event)
                self._dispatch(event)
            except Exception:  # диспетчер не должен умирать
                log.exception("Диспетчер шины событий упал на событии")
            finally:
                self._queue.task_done()

    def _dispatch(self, event: Event) -> None:
        with self._lock:
            listeners = list(self._subscribers.get(event.type, ()))
        delivered = 0
        for callback in listeners:
            try:
                callback(event)
                delivered += 1
            except Exception:
                self._failed += 1
                log.exception(
                    "Подписчик %r упал на событии %s",
                    callback,
                    event.type.value,
                )
        self._delivered += delivered

    def _record(self, event: Event) -> None:
        if not self._history_size:
            return
        self._history.append(event)
        if len(self._history) > self._history_size:
            del self._history[: len(self._history) - self._history_size]

    # ------------------------------------------------------------------
    # Служебное
    # ------------------------------------------------------------------

    def flush(self, timeout: float = 1.0) -> bool:
        """Ждёт, пока очередь опустеет. Для тестов и корректного выхода.

        Возвращает True, если к моменту истечения таймаута очередь пуста.
        """
        deadline = time.monotonic() + max(0.0, timeout)
        while time.monotonic() < deadline:
            if self._queue.unfinished_tasks == 0:
                return True
            time.sleep(0.001)
        return self._queue.unfinished_tasks == 0

    def close(self, timeout: float = 1.0) -> None:
        """Останавливает диспетчер. После закрытия публикация игнорируется."""
        if self._closed:
            return
        thread = self._thread
        if thread is not None:
            try:
                self._queue.put_nowait(_STOP)
            except queue.Full:
                # Диспетчер залип: снимаем флаг и не ждём его — поток демон.
                pass
            else:
                thread.join(timeout=max(0.0, timeout))
        self._closed = True

    def history(self, limit: Optional[int] = None) -> List[Event]:
        """Копия записанных событий (свежие в конце)."""
        with self._lock:
            items = list(self._history)
        if limit is not None and limit >= 0:
            return items[-limit:] if limit else []
        return items

    def stats(self) -> Dict[str, int]:
        """Счётчики для диагностики: без пользовательских данных."""
        return {
            "published": self._published,
            "delivered": self._delivered,
            "dropped": self._dropped,
            "failed": self._failed,
            "queue_size": self._queue_size,
            "queued": self._queue.qsize(),
            "history": len(self._history),
            "subscribers": self.subscribers_count(),
        }

    def clear_history(self) -> None:
        with self._lock:
            self._history.clear()


# ----------------------------------------------------------------------
# Модульная шина
# ----------------------------------------------------------------------

_bus: Optional[EventBus] = None
_bus_lock = threading.Lock()


def bus() -> EventBus:
    """Модульная шина Феникса (создаётся при первом обращении)."""
    global _bus
    with _bus_lock:
        if _bus is None:
            _bus = EventBus()
            atexit.register(_close_at_exit)
        return _bus


def reset_bus() -> None:
    """Закрывает и забывает модульную шину — для тестов и перезапуска."""
    global _bus
    with _bus_lock:
        old = _bus
        _bus = None
    if old is not None:
        old.close(timeout=0.2)


def _close_at_exit() -> None:
    with _bus_lock:
        current = _bus
    if current is not None:
        current.close(timeout=0.2)


def publish(event_type: EventType, data: Optional[Dict[str, Any]] = None) -> None:
    """Публикация в модульную шину, безопасная при любых сбоях шины.

    Вызывающие места не должны падать из-за телеметрии: ошибка публикации
    логируется и проглатывается осознанно.
    """
    try:
        bus().publish(event_type, data)
    except Exception:
        log.debug("Публикация события %s не удалась", getattr(event_type, "value", event_type),
                  exc_info=True)


__all__ = [
    "Event",
    "EventBus",
    "EventType",
    "Subscriber",
    "bus",
    "publish",
    "reset_bus",
]
