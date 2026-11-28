"""Тесты шины событий: асинхронность, изоляция подписчиков, переполнение.

Проверяем именно наши контракты, а не копию чужого поведения:
    * публикация не блокирует поток;
    * исключение подписчика не мешает остальным;
    * переполнение очереди считается, а не теряется молча;
    * пустая шина не создаёт потоков и ничего не ломает.
"""

import threading
import time

import pytest

from jarvis import eventbus
from jarvis.eventbus import EventBus, EventType


@pytest.fixture()
def bus_obj():
    b = EventBus(name="test-bus", queue_size=64)
    yield b
    b.close(timeout=1.0)


def test_publish_without_subscribers_is_safe(bus_obj):
    """Событие без подписчиков доводится до диспетчера и учитывается."""
    bus_obj.publish(EventType.COMMAND_START, {"mode": "combo"})
    assert bus_obj.flush(1.0)
    stats = bus_obj.stats()
    assert stats["published"] == 1
    assert stats["dropped"] == 0
    assert stats["failed"] == 0


def test_subscriber_receives_event_and_data(bus_obj):
    """Подписчик получает событие с тем же типом и данными."""
    seen = []
    bus_obj.subscribe(EventType.COMMAND_END, seen.append)

    bus_obj.publish(EventType.COMMAND_END, {"duration_ms": 12.5})
    assert bus_obj.flush(1.0)

    assert len(seen) == 1
    assert seen[0].type is EventType.COMMAND_END
    assert seen[0].data == {"duration_ms": 12.5}
    assert seen[0].ts > 0


def test_subscriber_exception_does_not_stop_others(bus_obj):
    """Упавший подписчик не мешает следующему и считается в failed."""
    calls = []

    def broken(event):
        calls.append("broken")
        raise RuntimeError("подписчик сломался")

    def healthy(event):
        calls.append("healthy")

    bus_obj.subscribe(EventType.COMMAND_START, broken)
    bus_obj.subscribe(EventType.COMMAND_START, healthy)

    bus_obj.publish(EventType.COMMAND_START)
    assert bus_obj.flush(1.0)

    assert calls == ["broken", "healthy"]
    assert bus_obj.stats()["failed"] == 1
    assert bus_obj.stats()["published"] == 1


def test_publish_does_not_block_publisher(bus_obj):
    """Медленный подписчик не тормозит поток, который публикует."""
    started = threading.Event()
    release = threading.Event()

    def slow(event):
        started.set()
        release.wait(2.0)

    bus_obj.subscribe(EventType.TTS_START, slow)
    bus_obj.publish(EventType.TTS_START)
    assert started.wait(1.0), "диспетчер не начал работу"

    began = time.perf_counter()
    for _ in range(20):
        bus_obj.publish(EventType.COMMAND_START, {"n": 1})
    elapsed = time.perf_counter() - began

    release.set()
    assert bus_obj.flush(2.0)
    # 20 публикаций при залипшем диспетчере должны уложиться в считанные
    # миллисекунды: никакой синхронной работы в потоке публикатора.
    assert elapsed < 0.5, f"публикация заняла {elapsed:.3f} с — она блокирует"


def test_queue_overflow_is_counted_not_raised():
    """Переполнение очереди отбрасывает события и считает их."""
    b = EventBus(name="test-overflow", queue_size=2, history_size=10)
    gate = threading.Event()

    def stuck(event):
        gate.wait(2.0)

    b.subscribe(EventType.COMMAND_START, stuck)
    try:
        for _ in range(50):
            b.publish(EventType.COMMAND_START)  # не должно бросить
        assert b.stats()["dropped"] > 0, "переполнение не замечено"
    finally:
        gate.set()
        b.flush(2.0)
        b.close(timeout=1.0)


def test_history_is_bounded(bus_obj):
    """История не растёт без границ и хранит свежие события."""
    small = EventBus(name="test-history", history_size=5)
    try:
        for i in range(12):
            small.publish(EventType.COMMAND_START, {"i": i})
        assert small.flush(1.0)
        items = small.history()
        assert len(items) == 5
        assert items[-1].data["i"] == 11
    finally:
        small.close(timeout=1.0)


def test_unsubscribe_stops_delivery(bus_obj):
    """После отписки подписчик больше не вызывается."""
    seen = []
    bus_obj.subscribe(EventType.COMMAND_END, seen.append)
    bus_obj.publish(EventType.COMMAND_END)
    assert bus_obj.flush(1.0)
    assert len(seen) == 1

    bus_obj.unsubscribe(EventType.COMMAND_END, seen.append)
    bus_obj.publish(EventType.COMMAND_END)
    assert bus_obj.flush(1.0)
    assert len(seen) == 1


def test_double_subscribe_is_ignored(bus_obj):
    """Та же функция не регистрируется дважды — иначе двойные события."""
    seen = []
    bus_obj.subscribe(EventType.MEMORY_STORED, seen.append)
    bus_obj.subscribe(EventType.MEMORY_STORED, seen.append)
    bus_obj.publish(EventType.MEMORY_STORED)
    assert bus_obj.flush(1.0)
    assert len(seen) == 1
    assert bus_obj.subscribers_count(EventType.MEMORY_STORED) == 1


def test_publish_after_close_is_ignored():
    """После закрытия публикация ничего не делает и не падает."""
    b = EventBus(name="test-closed")
    b.close(timeout=1.0)
    b.publish(EventType.COMMAND_START)  # без исключения
    assert b.stats()["published"] == 0


def test_module_level_bus_is_singleton_and_resettable():
    """Модульная шина — одна на процесс; reset создаёт новую."""
    eventbus.reset_bus()
    first = eventbus.bus()
    assert eventbus.bus() is first

    eventbus.reset_bus()
    second = eventbus.bus()
    assert second is not first
    eventbus.reset_bus()


def test_module_publish_never_raises():
    """Модульная публикация проглатывает сбои — телеметрия не важнее работы."""
    eventbus.reset_bus()
    eventbus.publish(EventType.LISTEN_START, {"source": "test"})
    eventbus.publish(None)  # намеренно мусорный тип
    eventbus.reset_bus()


def test_emit_helper_passes_kwargs():
    """emit — читаемая форма publish с именованными данными."""
    b = EventBus(name="test-emit")
    try:
        seen = []
        b.subscribe(EventType.ASR_RECOGNIZED, seen.append)
        b.emit(EventType.ASR_RECOGNIZED, chars=12, engine="vosk")
        assert b.flush(1.0)
        assert seen[0].data == {"chars": 12, "engine": "vosk"}
    finally:
        b.close(timeout=1.0)


# ----------------------------------------------------------------------
# Настоящие подписчики проекта
# ----------------------------------------------------------------------

def test_handler_wires_real_subscribers_once(monkeypatch):
    """Обработчик подписывает журнал медленных и упавших команд ровно раз."""
    from jarvis.intents import handler as handler_module

    eventbus.reset_bus()
    monkeypatch.setattr(handler_module, "_events_wired", False)
    handler_module.wire_events()
    handler_module.wire_events()  # повторно — без дубликатов

    bus_obj = eventbus.bus()
    try:
        assert bus_obj.subscribers_count(EventType.COMMAND_END) == 1
        assert bus_obj.subscribers_count(EventType.COMMAND_ERROR) == 1
    finally:
        eventbus.reset_bus()


def test_slow_command_is_logged(caplog):
    """Медленный ход попадает в журнал, быстрый — нет."""
    from jarvis.intents import handler as handler_module

    slow = eventbus.Event(EventType.COMMAND_END, 0.0, {"handler_ms": 5000, "mode": "combo"})
    fast = eventbus.Event(EventType.COMMAND_END, 0.0, {"handler_ms": 10, "mode": "combo"})

    with caplog.at_level("WARNING", logger="jarvis.intents"):
        handler_module._log_slow_command(slow)
        handler_module._log_slow_command(fast)

    messages = [r.message for r in caplog.records if "Медленная команда" in r.message]
    assert len(messages) == 1
    assert "5000" in messages[0]


def test_command_error_subscriber_logs_type_only(caplog):
    """В журнал идёт тип исключения, а не текст команды."""
    from jarvis.intents import handler as handler_module

    event = eventbus.Event(
        EventType.COMMAND_ERROR, 0.0, {"exc": "RuntimeError", "handler_ms": 3}
    )
    with caplog.at_level("ERROR", logger="jarvis.intents"):
        handler_module._log_command_error(event)

    messages = [r.message for r in caplog.records if "Команда упала" in r.message]
    assert messages and "RuntimeError" in messages[0]


def test_publisher_survives_broken_bus(monkeypatch):
    """Сломанная шина не мешает публикации: publish проглатывает сбои."""
    def broken_bus():
        raise RuntimeError("шина недоступна")

    monkeypatch.setattr(eventbus, "bus", broken_bus)
    eventbus.publish(EventType.COMMAND_START)  # без исключения


# ----------------------------------------------------------------------
# Публикация из настоящего пути команды
# ----------------------------------------------------------------------

def _bare_handler():
    """IntentHandler без полного __init__: проверяем только handle()."""
    from jarvis.intents.handler import IntentHandler

    instance = object.__new__(IntentHandler)
    instance.mode = "combo"
    return instance


def test_handle_publishes_start_and_end(monkeypatch):
    """Один ход — ровно старт и конец, и в данных нет текста команды."""
    eventbus.reset_bus()
    handler_obj = _bare_handler()
    monkeypatch.setattr(handler_obj, "_handle_command", lambda cmd: "готово")

    seen = []
    bus_obj = eventbus.bus()
    bus_obj.subscribe(EventType.COMMAND_START, seen.append)
    bus_obj.subscribe(EventType.COMMAND_END, seen.append)

    try:
        assert handler_obj.handle("секретная команда") == "готово"
        assert bus_obj.flush(1.0)
    finally:
        eventbus.reset_bus()

    types = [e.type for e in seen]
    assert types == [EventType.COMMAND_START, EventType.COMMAND_END]
    end = seen[1].data
    assert "handler_ms" in end and end["mode"] == "combo"
    for event in seen:
        assert "секретная команда" not in str(event.data), "текст команды утёк в событие"


def test_handle_publishes_error_and_reraises(monkeypatch):
    """Исключение публикуется как COMMAND_ERROR и не проглатывается."""
    eventbus.reset_bus()
    handler_obj = _bare_handler()

    def boom(cmd):
        raise RuntimeError("внутренняя ошибка")

    monkeypatch.setattr(handler_obj, "_handle_command", boom)

    seen = []
    bus_obj = eventbus.bus()
    bus_obj.subscribe(EventType.COMMAND_ERROR, seen.append)

    try:
        with pytest.raises(RuntimeError):
            handler_obj.handle("команда")
        assert bus_obj.flush(1.0)
    finally:
        eventbus.reset_bus()

    assert len(seen) == 1
    assert seen[0].data["exc"] == "RuntimeError"
    assert "команда" not in str(seen[0].data)
