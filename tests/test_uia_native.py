"""Нативный слой UIA: окно, браузер и заголовки без ожидания провайдера.

Причина появления: `GetForegroundControl()` и чтение `.Name` у чужих
контролов на этой машине ждали провайдера 61 секунду, и каждая команда
«какие вкладки открыты» занимала 2 минуты. Тесты фиксируют, что новые
пути не ходят в COM там, где хватает Win32.
"""

from types import SimpleNamespace
from unittest.mock import patch

import pytest

from jarvis import uia


# =================================================================
# find_browser_window: Chromium и остальные
# =================================================================

def test_find_browser_window_no_browser():
    with patch.object(uia, "_browser_handle_and_process", return_value=(0, "")):
        assert uia.find_browser_window() is None


def test_find_browser_window_firefox_does_not_touch_uia():
    """Firefox не оборачивается в UIA-контрол: вкладки всё равно не читаются."""

    def _boom():
        raise AssertionError("UIA не нужна для не-Chromium браузера")

    with patch.object(uia, "_browser_handle_and_process",
                      return_value=(7, "firefox.exe")), \
         patch.object(uia, "_ensure_init", _boom):
        assert uia.find_browser_window() is None


def test_find_browser_window_chromium_returns_control():
    control = SimpleNamespace(Name="YouTube - Chrome")
    fake_auto = SimpleNamespace(ControlFromHandle=lambda hwnd: control)

    with patch.object(uia, "_browser_handle_and_process",
                      return_value=(7, "chrome.exe")), \
         patch.object(uia, "_ensure_init", return_value=fake_auto):
        assert uia.find_browser_window() is control


# =================================================================
# read_browser_url: у не-Chromium честное «» без UIA
# =================================================================

def test_read_browser_url_no_browser():
    with patch.object(uia, "_browser_handle_and_process", return_value=(0, "")):
        assert uia.read_browser_url() == ""


def test_read_browser_url_firefox_is_instant_empty():
    def _boom():
        raise AssertionError("UIA не должна вызываться для Firefox")

    with patch.object(uia, "_browser_handle_and_process",
                      return_value=(7, "firefox.exe")), \
         patch.object(uia, "_ensure_init", _boom):
        assert uia.read_browser_url() == ""


# =================================================================
# read_browser_tab_title: нативный заголовок
# =================================================================

def test_tab_title_from_native_window_text():
    with patch.object(uia, "_browser_handle_and_process",
                      return_value=(7, "firefox.exe")), \
         patch.object(uia, "native_window_title",
                      return_value="DeepSeek Platform — Mozilla Firefox"):
        assert uia.read_browser_tab_title() == "DeepSeek Platform"


def test_tab_title_no_browser():
    with patch.object(uia, "_browser_handle_and_process", return_value=(0, "")), \
         patch.object(uia, "native_window_title", return_value=""), \
         patch.object(uia, "_get_browser_window", return_value=None):
        assert uia.read_browser_tab_title() == ""


# =================================================================
# list_windows и _find_window_by_process
# =================================================================

def test_list_windows_deduplicates_titles():
    windows = [(1, 11), (2, 22), (3, 33)]
    titles = {1: "Chrome", 2: "Chrome", 3: "VS Code"}

    with patch.object(uia, "native_windows", return_value=windows), \
         patch.object(uia, "native_window_title",
                      side_effect=lambda hwnd: titles[hwnd]):
        assert uia.list_windows() == ["Chrome", "VS Code"]


def test_find_window_by_process_returns_light_window():
    """Никаких UIA-контролов: только HWND, PID и заголовок."""
    windows = [(10, 100), (20, 200)]
    names = {100: "explorer.exe", 200: "chrome.exe"}

    module = SimpleNamespace(
        Process=lambda pid: SimpleNamespace(name=lambda: names[pid])
    )

    with patch.object(uia, "native_windows", return_value=windows), \
         patch.object(uia, "native_window_title",
                      return_value="YouTube - Chrome"), \
         patch.dict("sys.modules", {"psutil": module}):
        found = uia._find_window_by_process({"chrome.exe"}, timeout=0.5)

    assert found is not None
    assert found.ProcessId == 200
    assert found.Name == "YouTube - Chrome"
    assert found.hwnd == 20


def test_active_browser_process_prefers_foreground():
    with patch.object(uia, "native_foreground_handle", return_value=5), \
         patch.object(uia, "native_window_process", return_value="chrome.exe"), \
         patch.object(uia, "get_active_window",
                      side_effect=AssertionError("UIA не нужна")):
        assert uia.active_browser_process() == "chrome.exe"


@pytest.mark.parametrize("process", ["firefox.exe", "msedge.exe"])
def test_active_browser_process_from_foreground_any_browser(process):
    with patch.object(uia, "native_foreground_handle", return_value=5), \
         patch.object(uia, "native_window_process", return_value=process):
        assert uia.active_browser_process() == process
