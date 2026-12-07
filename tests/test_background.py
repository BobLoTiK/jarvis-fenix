"""Фоновые задачи: id, вывод, ожидание, отмена и событие в шине.

Без сети и без ядра Феникса: проверяется сам менеджер и его контракт.
"""

import threading
import time

import pytest

from jarvis import background, eventbus


@pytest.fixture(autouse=True)
def clean_bus():
    eventbus.reset_bus()
    yield
    eventbus.reset_bus()


def wait_status(task, manager, statuses, timeout=2.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        current = manager.get(task.id)
        if current.status in statuses:
            return current
        time.sleep(0.01)
    return manager.get(task.id)


# --- успешная работа ------------------------------------------------------

def test_task_runs_to_done_and_keeps_result():
    manager = background.TaskManager()
    task = manager.submit("проверка", lambda job: "итог")
    finished = manager.wait(task.id, timeout=2.0)
    assert finished.status == background.STATUS_DONE
    assert finished.result == "итог"
    assert finished.error == ""


def test_task_writes_output_chunks():
    manager = background.TaskManager()

    def work(job):
        job.note("шаг 1")
        job.note("шаг 2")
        return "ok"

    task = manager.submit("вывод", work)
    finished = manager.wait(task.id, timeout=2.0)
    assert finished.output == ["шаг 1", "шаг 2"]


def test_output_is_bounded():
    manager = background.TaskManager()
    task = manager.submit("болтун", lambda job: [job.note(f"строка {i}") for i in range(300)])
    manager.wait(task.id, timeout=2.0)
    assert len(task.output) == background.MAX_OUTPUT_LINES
    assert task.output[-1] == "строка 299"


def test_empty_and_none_lines_ignored():
    manager = background.TaskManager()
    task = manager.submit("тишина", lambda job: (job.note(""), job.note(None))[0])
    manager.wait(task.id, timeout=2.0)
    assert task.output == []


# --- ошибки ---------------------------------------------------------------

def test_failure_is_recorded_not_raised():
    manager = background.TaskManager()

    def boom(job):
        raise RuntimeError("сломалось")

    task = manager.submit("падение", boom)
    finished = manager.wait(task.id, timeout=2.0)
    assert finished.status == background.STATUS_FAILED
    assert "RuntimeError" in finished.error and "сломалось" in finished.error
    assert finished.result is None


def test_one_failure_does_not_stop_other_tasks():
    manager = background.TaskManager()

    def boom(job):
        raise ValueError("x")

    def ok(job):
        return "живой"

    broken = manager.submit("плохая", boom)
    good = manager.submit("хорошая", ok)
    assert manager.wait(broken.id).status == background.STATUS_FAILED
    assert manager.wait(good.id).status == background.STATUS_DONE


# --- отмена ---------------------------------------------------------------

def test_cancel_before_finish_marks_cancelled():
    manager = background.TaskManager()
    started = threading.Event()

    def slow(job):
        started.set()
        while not job.cancelled:
            time.sleep(0.005)
        return "поздний результат"

    task = manager.submit("долгая", slow)
    assert started.wait(2.0)
    manager.cancel(task.id)
    finished = wait_status(task, manager,
                           {background.STATUS_CANCELLED, background.STATUS_DONE})
    assert finished.status == background.STATUS_CANCELLED
    assert finished.result is None
    assert finished.cancel_requested is True


def test_cancel_unknown_task_returns_none():
    assert background.TaskManager().cancel("нет-такой") is None


def test_get_unknown_task_returns_none():
    assert background.TaskManager().get("нет-такой") is None


# --- ожидание и хранение --------------------------------------------------

def test_wait_timeout_returns_active_task():
    manager = background.TaskManager()
    release = threading.Event()
    task = manager.submit("ждём", lambda job: release.wait(2.0) and "ok")
    try:
        waited = manager.wait(task.id, timeout=0.05)
        assert waited.active is True
        assert waited.status in (background.STATUS_QUEUED, background.STATUS_RUNNING)
    finally:
        release.set()


def test_list_and_active_only():
    manager = background.TaskManager()
    release = threading.Event()
    running = manager.submit("держим", lambda job: release.wait(2.0))
    done = manager.submit("быстрая", lambda job: "ok")
    manager.wait(done.id, timeout=2.0)
    try:
        assert {t.id for t in manager.list()} == {running.id, done.id}
        assert [t.id for t in manager.list(active_only=True)] == [running.id]
    finally:
        release.set()


def test_finished_tasks_are_pruned():
    manager = background.TaskManager(max_finished=2)
    ids = []
    for index in range(4):
        task = manager.submit(f"задача {index}", lambda job: "ok")
        manager.wait(task.id, timeout=2.0)
        ids.append(task.id)
    kept = {task.id for task in manager.list()}
    assert kept == set(ids[-2:])
    assert manager.get(ids[0]) is None


def test_stats_counts_states():
    manager = background.TaskManager(max_finished=5)
    done = manager.submit("ok", lambda job: "ok")
    manager.wait(done.id, timeout=2.0)
    failed = manager.submit("fail", lambda job: 1 / 0)
    manager.wait(failed.id, timeout=2.0)
    stats = manager.stats()
    assert stats["total"] == 2 and stats["failed"] == 1 and stats["active"] == 0


# --- события --------------------------------------------------------------

def test_started_and_finished_events():
    manager = background.TaskManager()
    seen = []
    eventbus.bus().subscribe(eventbus.EventType.TASK_STARTED, seen.append)
    eventbus.bus().subscribe(eventbus.EventType.TASK_FINISHED, seen.append)
    task = manager.submit("событийная", lambda job: "ok")
    manager.wait(task.id, timeout=2.0)
    eventbus.bus().flush(timeout=1.0)
    kinds = sorted(event.type.value for event in seen)
    assert kinds == ["task_finished", "task_started"]
    assert all(event.data["id"] == task.id for event in seen)
    # Текста и результата в событии нет: только id, имя и статус.
    assert all("result" not in event.data for event in seen)


def test_cancel_publishes_event():
    manager = background.TaskManager()
    seen = []
    eventbus.bus().subscribe(eventbus.EventType.TASK_CANCELLED, seen.append)
    release = threading.Event()
    task = manager.submit("отменяемая", lambda job: release.wait(2.0))
    try:
        manager.cancel(task.id)
        eventbus.bus().flush(timeout=1.0)
        assert [event.data["id"] for event in seen] == [task.id]
    finally:
        release.set()


def test_as_dict_is_json_ready():
    manager = background.TaskManager()
    task = manager.submit("json", lambda job: job.note("a") or "конец")
    manager.wait(task.id, timeout=2.0)
    data = task.as_dict()
    assert data["status"] == background.STATUS_DONE
    assert data["output"] == ["a"]
    assert data["result"] == "конец"
    assert data["active"] is False
