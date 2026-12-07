"""Фоновые ходы через локальный API: id, опрос, остановка, права.

Живой HTTP на 127.0.0.1 (как test_api_server.py), без внешней сети.
Ядро — заглушка; настоящий IntentHandler здесь не нужен.
"""

import json
import socket
import time
import urllib.error
import urllib.request

import pytest

from jarvis import api_server, background
from jarvis.api_server import ApiServer
from jarvis.reply import Reply

TOKEN = "test-token-jobs-0123456789"


class FakeHandler:
    def __init__(self):
        self._pending_password = None
        self._pending_question = None
        self.calls = []

    def handle(self, text):
        self.calls.append(text)
        if "медленно" in text:
            time.sleep(0.3)
        return Reply(f"эхо: {text}")


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture
def server():
    port = free_port()
    core = FakeHandler()
    jobs = background.TaskManager()
    api = ApiServer(core, port=port, token=TOKEN, version="9.9.9", jobs=jobs)
    ok, message = api.start()
    assert ok, message
    try:
        yield api, core, jobs
    finally:
        api.stop()


def request(api, path, *, method="GET", payload=None, token=TOKEN):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(api.url + path, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=10) as response:
        return response.status, json.loads(response.read().decode("utf-8"))


def request_error(api, path, *, method="GET", payload=None, token=TOKEN):
    with pytest.raises(urllib.error.HTTPError) as caught:
        request(api, path, method=method, payload=payload, token=token)
    return caught.value.code, json.loads(caught.value.read().decode("utf-8"))


def wait_job(api, job_id, statuses=("done", "failed", "cancelled"), timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        _, payload = request(api, f"/v1/jobs/{job_id}")
        if payload.get("status") in statuses:
            return payload
        time.sleep(0.02)
    raise AssertionError(f"задача {job_id} не завершилась за {timeout} с")


def test_capabilities_include_jobs(server):
    api, _core, _jobs = server
    _, caps = request(api, "/v1/capabilities")
    assert "jobs" in caps["capabilities"]


def test_job_starts_and_finishes(server):
    api, core, _jobs = server
    status, started = request(api, "/v1/jobs", method="POST",
                              payload={"session_id": "s1", "text": "привет"})
    assert status == 202
    # Быстрый ход может успеть завершиться до ответа: статус не гарантирован.
    assert started["job_id"] and started["status"] in ("queued", "running", "done")
    finished = wait_job(api, started["job_id"])
    assert finished["status"] == "done"
    assert finished["result"]["text"] == "эхо: привет"
    assert core.calls == ["привет"]
    assert finished["output"]  # вывод порциями, хотя бы одна строка


def test_unknown_job_is_404(server):
    api, _core, _jobs = server
    code, body = request_error(api, "/v1/jobs/unknown")
    assert code == 404 and "не найдена" in body["error"]


def test_jobs_list_and_stats(server):
    api, _core, _jobs = server
    _status, started = request(api, "/v1/jobs", method="POST",
                               payload={"session_id": "s1", "text": "раз"})
    wait_job(api, started["job_id"])
    _, listing = request(api, "/v1/jobs")
    assert [job["id"] for job in listing["jobs"]] == [started["job_id"]]
    assert listing["stats"]["total"] == 1
    assert listing["stats"]["active"] == 0


def test_cancel_while_running_is_honest(server):
    api, _core, _jobs = server
    _status, started = request(api, "/v1/jobs", method="POST",
                               payload={"session_id": "s1", "text": "медленно"})
    code, cancelled = request(api, f"/v1/jobs/{started['job_id']}", method="DELETE")
    assert code == 200
    assert cancelled["cancel_requested"] is True
    assert "кооперативная" in cancelled["note"]
    finished = wait_job(api, started["job_id"])
    assert finished["status"] == "cancelled"
    assert finished["result"] is None


def test_cancel_unknown_job_is_404(server):
    api, _core, _jobs = server
    code, _body = request_error(api, "/v1/jobs/unknown", method="DELETE")
    assert code == 404


def test_job_requires_token(server):
    api, _core, _jobs = server
    code, body = request_error(api, "/v1/jobs", method="POST",
                               payload={"session_id": "s1", "text": "привет"}, token=None)
    assert code == 401 and "Authorization" in body["error"]


def test_job_validation(server):
    api, _core, _jobs = server
    code, body = request_error(api, "/v1/jobs", method="POST", payload={"text": "привет"})
    assert code == 400 and "session_id" in body["error"]
    code, body = request_error(api, "/v1/jobs", method="POST",
                               payload={"session_id": "s1", "text": ""})
    assert code == 400 and "text" in body["error"]


def test_sync_turn_still_works(server):
    api, _core, _jobs = server
    status, payload = request(api, "/v1/turn", method="POST",
                              payload={"session_id": "s1", "text": "привет"})
    assert status == 200 and payload["text"] == "эхо: привет"
