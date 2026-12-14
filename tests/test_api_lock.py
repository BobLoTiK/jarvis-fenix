"""API и голос/окно делят один cmd_lock: ход не выполняется параллельно.

Проверяется, что `ApiServer` с переданным локом действительно держит его на
время `handler.handle`, уважает уже взятый лок (ждёт) и освобождает после,
а без внешнего лока заводит свой.
"""

import threading
import time

from jarvis.api_server import ApiServer
from jarvis.reply import Reply


class FakeHandler:
    def __init__(self, lock=None):
        self._pending_password = None
        self._pending_question = None
        self.lock = lock
        self.calls = []
        self.lock_held_during_handle = None

    def handle(self, text):
        if self.lock is not None:
            self.lock_held_during_handle = self.lock.locked()
        self.calls.append(text)
        return Reply(text="ок")


def _server(handler, lock=None):
    return ApiServer(handler, port=0, token="t", lock=lock,
                     jobs=__import__("jarvis.background", fromlist=["TaskManager"]
                                     ).TaskManager())


def test_shared_lock_is_held_during_handle():
    lock = threading.Lock()
    handler = FakeHandler(lock=lock)
    server = _server(handler, lock=lock)
    payload, code = server.turn_payload("s1", "привет")
    assert code == 200 and payload["text"] == "ок"
    assert handler.lock_held_during_handle is True
    assert lock.locked() is False
    assert server._lock is lock


def test_turn_waits_for_lock_held_by_voice():
    lock = threading.Lock()
    handler = FakeHandler(lock=lock)
    server = _server(handler, lock=lock)
    acquired = threading.Event()
    release = threading.Event()

    def holder():
        with lock:
            acquired.set()
            release.wait(5)

    holder_thread = threading.Thread(target=holder)
    holder_thread.start()
    assert acquired.wait(2)

    result = {}

    def call_turn():
        result["payload"] = server.turn_payload("s1", "привет")

    turn_thread = threading.Thread(target=call_turn)
    turn_thread.start()
    time.sleep(0.15)
    assert handler.calls == []  # голос держит лок — API ждёт
    release.set()
    holder_thread.join(2)
    turn_thread.join(2)
    assert result["payload"][1] == 200
    assert handler.calls == ["привет"]
    assert lock.locked() is False


def test_without_external_lock_server_creates_its_own():
    lock = threading.Lock()
    handler = FakeHandler()
    server = _server(handler, lock=None)
    assert server._lock is not lock
    payload, code = server.turn_payload("s1", "раз")
    assert code == 200
    assert handler.lock_held_during_handle is None


def test_gui_sync_passes_cmd_lock():
    """В проводке GUI сервер получает cmd_lock приложения, а не свой лок."""
    import ast
    from pathlib import Path

    source = (Path(__file__).resolve().parents[1] / "jarvis" / "gui.py").read_text(
        encoding="utf-8")
    tree = ast.parse(source)
    found = False
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "_sync_api_server":
            segment = ast.get_source_segment(source, node)
            found = "cmd_lock" in segment and "ApiServer(" in segment
    assert found
