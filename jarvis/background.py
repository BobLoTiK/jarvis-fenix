"""Фоновые задачи: id, вывод порциями, ожидание, остановка.

Идея из практики DSH (фоновые job'ы инструментов): у долгой работы есть
идентификатор, накопленный вывод, возможность дождаться и попросить
остановку. В Фениксе это нужно не «для красоты»: локальный API выполняет
ход диалога синхронно, и облачный ответ с таймаутом 45 с держит HTTP-запрос
всё это время. Через этот менеджер такой ход становится задачей с id, а
клиент опрашивает её и может попросить остановку.

Что важно и о чём честно:
    * остановка кооперативная — уже начатая команда не прерывается на
      середине (нельзя безопасно выдернуть `handler.handle`), поэтому
      отменённая задача помечается `cancelled`, а её результат отбрасывается;
    * вывод задач ограничен (последние строки), чтобы долгая работа не
      съела память;
    * завершённые задачи хранятся до лимита: это журнал, а не архив;
    * в шину уходят только id, имя и статус — ни текста запроса, ни ответа.
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from jarvis import eventbus

log = logging.getLogger("jarvis.background")

STATUS_QUEUED = "queued"
STATUS_RUNNING = "running"
STATUS_DONE = "done"
STATUS_FAILED = "failed"
STATUS_CANCELLED = "cancelled"

ACTIVE = (STATUS_QUEUED, STATUS_RUNNING)
MAX_OUTPUT_LINES = 200
MAX_FINISHED = 50


@dataclass
class Task:
    """Одна фоновая работа. Поля меняются под замком менеджера."""

    id: str
    name: str
    status: str = STATUS_QUEUED
    created_at: float = field(default_factory=time.monotonic)
    started_at: float = 0.0
    finished_at: float = 0.0
    output: List[str] = field(default_factory=list)
    result: Any = None
    error: str = ""
    cancel_requested: bool = False

    @property
    def active(self) -> bool:
        return self.status in ACTIVE

    @property
    def cancelled(self) -> bool:
        """Для самой задачи: пора ли прекращать работу."""
        return self.cancel_requested

    def note(self, line: str) -> None:
        """Добавляет строку вывода (порциями, без бесконечного роста)."""
        text = str(line or "").strip()
        if not text:
            return
        self.output.append(text[:300])
        if len(self.output) > MAX_OUTPUT_LINES:
            del self.output[: len(self.output) - MAX_OUTPUT_LINES]

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "status": self.status,
            "active": self.active,
            "created_at": round(self.created_at, 3),
            "started_at": round(self.started_at, 3) if self.started_at else 0.0,
            "finished_at": round(self.finished_at, 3) if self.finished_at else 0.0,
            "output": list(self.output),
            "result": self.result,
            "error": self.error,
            "cancel_requested": self.cancel_requested,
        }


class TaskManager:
    """Запускает функции в потоках и хранит их состояние по id."""

    def __init__(self, max_finished: int = MAX_FINISHED) -> None:
        self._lock = threading.Lock()
        self._tasks: Dict[str, Task] = {}
        self._max_finished = max(1, int(max_finished))

    # --- запуск ----------------------------------------------------

    def submit(self, name: str, fn: Callable[[Task], Any]) -> Task:
        """Запускает `fn(task)` в демон-потоке. Возвращает задачу сразу."""
        task = Task(id=uuid.uuid4().hex[:12], name=str(name or "task")[:80])
        with self._lock:
            self._tasks[task.id] = task
            self._prune()
        thread = threading.Thread(
            target=self._run, args=(task, fn), name=f"task-{task.name}"[:64], daemon=True)
        thread.start()
        eventbus.publish(eventbus.EventType.TASK_STARTED,
                         {"id": task.id, "name": task.name})
        return task

    def _run(self, task: Task, fn: Callable[[Task], Any]) -> None:
        with self._lock:
            task.status = STATUS_RUNNING
            task.started_at = time.monotonic()
        error = ""
        result = None
        try:
            result = fn(task)
        except Exception as exc:  # задача не должна ронять процесс
            error = f"{type(exc).__name__}: {exc}"[:300]
            log.exception("Задача %s (%s) упала", task.id, task.name)
        with self._lock:
            task.finished_at = time.monotonic()
            task.result = result
            if error:
                task.error = error
                task.status = STATUS_FAILED
            elif task.cancel_requested:
                task.status = STATUS_CANCELLED
                task.result = None
            else:
                task.status = STATUS_DONE
            self._prune()
        eventbus.publish(eventbus.EventType.TASK_FINISHED,
                         {"id": task.id, "name": task.name, "status": task.status})

    # --- чтение ----------------------------------------------------

    def get(self, task_id: str) -> Optional[Task]:
        with self._lock:
            return self._tasks.get(str(task_id or ""))

    def list(self, active_only: bool = False) -> List[Task]:
        with self._lock:
            tasks = list(self._tasks.values())
        if active_only:
            tasks = [task for task in tasks if task.active]
        return sorted(tasks, key=lambda item: item.created_at)

    def wait(self, task_id: str, timeout: Optional[float] = None) -> Optional[Task]:
        """Ждёт завершения до `timeout` секунд. Возвращает задачу (может быть active)."""
        deadline = None if timeout is None else time.monotonic() + max(0.0, timeout)
        task = self.get(task_id)
        while task is not None and task.active:
            if deadline is not None and time.monotonic() >= deadline:
                break
            time.sleep(0.02)
            task = self.get(task_id)
        return task

    # --- отмена ----------------------------------------------------

    def cancel(self, task_id: str) -> Optional[Task]:
        """Просит задачу остановиться. Уже начатую работу не прерывает."""
        with self._lock:
            task = self._tasks.get(str(task_id or ""))
            if task is None:
                return None
            if task.active:
                task.cancel_requested = True
        if task.active:
            eventbus.publish(eventbus.EventType.TASK_CANCELLED,
                             {"id": task.id, "name": task.name})
        return task

    # --- хранение --------------------------------------------------

    def _prune(self) -> None:
        """Вызывается под замком: держим только последние завершённые."""
        finished = [task for task in self._tasks.values() if not task.active]
        excess = len(finished) - self._max_finished
        if excess <= 0:
            return
        for task in sorted(finished, key=lambda item: item.finished_at)[:excess]:
            self._tasks.pop(task.id, None)

    def stats(self) -> dict:
        with self._lock:
            tasks = list(self._tasks.values())
        return {
            "total": len(tasks),
            "active": sum(1 for task in tasks if task.active),
            "failed": sum(1 for task in tasks if task.status == STATUS_FAILED),
        }


_manager: Optional[TaskManager] = None
_manager_lock = threading.Lock()


def manager() -> TaskManager:
    """Общий менеджер процесса."""
    global _manager
    if _manager is not None:
        return _manager
    with _manager_lock:
        if _manager is None:
            _manager = TaskManager()
        return _manager


def reset() -> None:
    """Сбрасывает общий менеджер — для тестов."""
    global _manager
    with _manager_lock:
        _manager = None


__all__ = [
    "ACTIVE",
    "MAX_FINISHED",
    "MAX_OUTPUT_LINES",
    "STATUS_CANCELLED",
    "STATUS_DONE",
    "STATUS_FAILED",
    "STATUS_QUEUED",
    "STATUS_RUNNING",
    "Task",
    "TaskManager",
    "manager",
    "reset",
]
