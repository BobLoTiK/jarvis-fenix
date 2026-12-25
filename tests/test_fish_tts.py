"""Fish Audio TTS: движок, разбор потокового WAV, фабрика, голоса.

Без сети и без звука: urlopen и _output_wav подменяются.
"""

import io
import json
import struct
import threading
import urllib.error
import wave

import pytest

from jarvis import secrets_store, voices
from jarvis.tts_engines import factory, fish
from jarvis.tts_engines.fish import FishEngine

KEY = "sk-fish-test-key-not-real-0000000000"


def _fmt(rate=24000):
    return struct.pack("<HHIIHH", 1, 1, rate, rate * 2, 2, 16)


def _stream_wav(payload=b"\x01\x00" * 2400, rate=24000):
    """WAV как у Fish: размеры RIFF/data — плейсхолдеры 0xFFFFFFxx."""
    return (
        b"RIFF" + struct.pack("<I", 0xFFFFFF24) + b"WAVE"
        + b"fmt " + struct.pack("<I", 16) + _fmt(rate)
        + b"data" + struct.pack("<I", 0xFFFFFF00) + payload
    )


class _FakeResponse:
    def __init__(self, data, content_type="audio/wav"):
        self._data = data
        self.headers = {"Content-Type": content_type}

    def read(self, size=-1):
        return self._data if size < 0 else self._data[:size]

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _engine(monkeypatch, key=KEY):
    monkeypatch.setattr(FishEngine, "_load_key", staticmethod(lambda: key))
    monkeypatch.setattr(FishEngine, "_model", lambda self: "s3-pro-free")
    return FishEngine("anastasia", "medium", 1.15)


def test_fish_declares_russian_voices():
    assert FishEngine.name == "fish"
    assert set(FishEngine.voices) == {"anastasia", "molly", "zhensky", "jarvis"}
    assert FishEngine.VOICE_IDS["anastasia"] == "ef7303ce0aaa4ffeb518b86afb6c5c9c"
    assert FishEngine.VOICE_IDS["jarvis"] == "bcc0c8f4345b413e81177a07d0212f71"
    assert set(FishEngine.VOICE_IDS) == set(FishEngine.voices)
    for ref in FishEngine.VOICE_IDS.values():
        assert len(ref) == 32 and all(c in "0123456789abcdef" for c in ref)


def test_fish_without_key_is_unavailable(monkeypatch):
    monkeypatch.setattr(FishEngine, "_load_key", staticmethod(lambda: None))
    with pytest.raises(RuntimeError, match="fish_api_key"):
        FishEngine()
    monkeypatch.setattr(secrets_store, "has_secret", lambda name: False)
    assert FishEngine.probe_available() is False


def test_fish_secret_constant_and_probe_with_key(monkeypatch):
    assert secrets_store.FISH_API_KEY == "fish_api_key"
    monkeypatch.setattr(secrets_store, "has_secret",
                        lambda name: name == "fish_api_key")
    assert FishEngine.probe_available() is True


def test_fish_synthesize_request_headers_and_wav_repair(monkeypatch):
    engine = _engine(monkeypatch)
    calls = []

    def fake_urlopen(request, timeout=None):
        calls.append((request, timeout))
        return _FakeResponse(_stream_wav())

    monkeypatch.setattr(fish.urllib.request, "urlopen", fake_urlopen)
    wav_bytes = engine.synthesize("Привет, Максим!", "anastasia", 1.15)

    assert len(calls) == 1
    request, timeout = calls[0]
    assert request.full_url == fish.API_URL
    assert request.get_header("Authorization") == f"Bearer {KEY}"
    assert request.get_header("Content-type") == "application/json"
    assert request.get_header("Model") == "s3-pro-free"
    assert 0 < timeout <= 60
    body = json.loads(request.data.decode("utf-8"))
    assert body["reference_id"] == FishEngine.VOICE_IDS["anastasia"]
    assert body["format"] == "wav"
    assert body["sample_rate"] == 24000
    assert body["prosody"]["speed"] == pytest.approx(1.15)
    assert "Привет, Максим!" in body["text"]

    # Заголовок починен: файл открывается штатным wave и длится ровно 0.1 с.
    with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
        assert wf.getnframes() == 2400
        assert wf.getframerate() == 24000
        assert wf.getnchannels() == 1
    assert struct.unpack("<I", wav_bytes[4:8])[0] == len(wav_bytes) - 8
    data_off = wav_bytes.index(b"data")
    assert struct.unpack("<I", wav_bytes[data_off + 4:data_off + 8])[0] == 4800
    assert wav_bytes[data_off + 8:] == b"\x01\x00" * 2400


def test_fish_rate_1_has_no_prosody(monkeypatch):
    engine = _engine(monkeypatch)
    seen = {}

    def fake_urlopen(request, timeout=None):
        seen["body"] = json.loads(request.data.decode("utf-8"))
        return _FakeResponse(_stream_wav())

    monkeypatch.setattr(fish.urllib.request, "urlopen", fake_urlopen)
    engine.synthesize("Текст.", "anastasia", 1.0)
    assert "prosody" not in seen["body"]


def test_fish_raw_reference_id_and_unknown_voice(monkeypatch):
    engine = _engine(monkeypatch)
    raw = "0123456789abcdef0123456789abcdef"
    assert engine._reference_id(raw) == raw
    assert engine._reference_id("нет_такого") == FishEngine.VOICE_IDS["anastasia"]


def test_fish_rejects_text_answer(monkeypatch):
    engine = _engine(monkeypatch)
    monkeypatch.setattr(
        fish.urllib.request, "urlopen",
        lambda request, timeout=None: _FakeResponse(b'{"error":"bad"}', "application/json"))
    with pytest.raises(RuntimeError, match="вместо аудио"):
        engine.synthesize("Текст.")


def test_fish_rejects_broken_wav(monkeypatch):
    engine = _engine(monkeypatch)
    monkeypatch.setattr(
        fish.urllib.request, "urlopen",
        lambda request, timeout=None: _FakeResponse(b"not a wav at all", "audio/wav"))
    with pytest.raises(RuntimeError, match="не является WAV"):
        engine.synthesize("Текст.")


def test_fish_http_error_mentions_status_not_key(monkeypatch):
    engine = _engine(monkeypatch)
    calls = []

    def fake_urlopen(request, timeout=None):
        calls.append(1)
        raise urllib.error.HTTPError(
            fish.API_URL, 401, "Unauthorized", None,
            io.BytesIO(b'{"message":"invalid api key"}'))

    monkeypatch.setattr(fish.urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(RuntimeError) as info:
        engine.synthesize("Текст.")
    text = str(info.value)
    assert "401" in text
    assert KEY not in text
    assert len(calls) == 1  # HTTP-ошибка не повторяется


def test_fish_network_error(monkeypatch):
    engine = _engine(monkeypatch)
    calls = []
    pauses = []

    def fake_urlopen(request, timeout=None):
        calls.append(1)
        raise urllib.error.URLError("offline")

    monkeypatch.setattr(fish.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(fish.time, "sleep", lambda s: pauses.append(s))
    with pytest.raises(RuntimeError, match="сеть недоступна"):
        engine.synthesize("Текст.")
    assert len(calls) == fish._NET_ATTEMPTS == 3
    assert pauses == [0.6, 1.4]


def test_fish_network_error_retries_then_succeeds(monkeypatch):
    engine = _engine(monkeypatch)
    calls = []

    def fake_urlopen(request, timeout=None):
        calls.append(1)
        if len(calls) < 3:
            raise urllib.error.URLError(
                "[WinError 10054] Удаленный хост принудительно разорвал соединение")
        return _FakeResponse(_stream_wav())

    monkeypatch.setattr(fish.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(fish.time, "sleep", lambda s: None)
    wav_bytes = engine.synthesize("Текст.", "jarvis", 1.15)
    assert len(calls) == 3
    assert wav_bytes[:4] == b"RIFF"


def test_fish_speak_stream_splits_sentences(monkeypatch):
    engine = _engine(monkeypatch)
    played = []
    engine.synthesize = lambda text, voice=None, rate=None: b"WAV" + text.encode("utf-8")
    engine._output_wav = lambda wav, token: played.append(wav.decode("utf-8")[3:])
    out = engine.speak_stream(
        iter(["Привет. ", "Как дела? ", "Хвост без точки"]),
        "anastasia", 1.15, threading.Event())
    assert out == "Привет. Как дела? Хвост без точки"
    assert played == ["Привет.", "Как дела?", "Хвост без точки"]


def test_fish_speak_stream_stops_on_token(monkeypatch):
    engine = _engine(monkeypatch)
    token = threading.Event()
    played = []

    def synth(text, voice=None, rate=None):
        token.set()
        return b"WAV"

    engine.synthesize = synth
    engine._output_wav = lambda wav, tok: played.append(wav)
    engine.speak_stream(iter(["Первое. ", "Второе. ", "Третье"]), "anastasia", 1.15, token)
    assert len(played) <= 1


def test_factory_registers_fish_and_checks_key(monkeypatch):
    monkeypatch.setattr(factory, "_PROBE_CACHE", {})
    monkeypatch.setattr(secrets_store, "has_secret",
                        lambda name: name == "fish_api_key")
    probe = factory._try_create("fish", "", "medium", 1.15)
    assert probe is not None and "anastasia" in probe.voices
    assert probe.is_available() is True

    monkeypatch.setattr(factory, "_PROBE_CACHE", {})
    monkeypatch.setattr(secrets_store, "has_secret", lambda name: False)
    probe = factory._probe_engine("fish")
    assert probe is not None and probe.is_available() is False


def test_factory_creates_fish_with_default_voice(monkeypatch):
    monkeypatch.setattr(factory, "_ENGINE_CACHE", {})
    monkeypatch.setattr(FishEngine, "_load_key", staticmethod(lambda: KEY))
    engine = factory._try_create("fish", "", "medium", 1.15)
    assert not isinstance(engine, FishEngine)  # пустой голос — заглушка
    assert "anastasia" in engine.voices
    engine = factory._try_create("fish", "molly", "medium", 1.15)
    assert isinstance(engine, FishEngine) and engine.voice == "molly"


def test_list_engines_filters_by_availability(monkeypatch):
    class Probe:
        def __init__(self, ok):
            self.ok = ok

        def is_available(self):
            return self.ok

    probes = {"silero": Probe(True), "piper": Probe(False),
              "sapi": Probe(True), "fish": Probe(False)}
    monkeypatch.setattr(factory, "_try_create", lambda name, *a: probes.get(name))
    assert factory.list_engines() == ["silero", "sapi"]
    probes["fish"] = Probe(True)
    assert factory.list_engines() == ["silero", "sapi", "fish"]


def test_voices_for_backend_fish(monkeypatch):
    monkeypatch.setattr(voices, "_VOICES_CACHE", {})
    monkeypatch.setattr(factory, "_PROBE_CACHE", {})
    result = voices._voices_for_backend("fish")
    assert "anastasia" in result and "molly" in result
    assert voices._normalize_voice("анастасия") == "anastasia"


def test_gui_tts_backends_include_fish():
    pytest.importorskip("flet")
    from jarvis import gui
    assert "fish" in gui.TTS_BACKENDS
