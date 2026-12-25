"""Fish Audio — облачный TTS (api.fish.audio/v1/tts).

Ключ хранится только в secrets_store (DPAPI, имя fish_api_key) и не
попадает ни в config.json, ни в журнал. Движок явный: в auto не входит,
потому что каждый ответ уходит в облако Fish Audio и расходует лимит/кредит.

Голос — reference_id из библиотеки Fish Audio (русские голоса). Голос по
умолчанию — «Анастасия» (ef7303ce0aaa4ffeb518b86afb6c5c9c), тот же, что
проверен в AIRI. Принимается и голый 32-символьный hex-reference_id.

WAV 24 кГц mono PCM16 отдаётся в общий WAV-путь (play_wav): тот же
проигрыватель, те же stop-token/AEC-хуки, что у Piper и Silero.
"""

import json
import logging
import re
import time
import urllib.error
import urllib.request

from jarvis.tts_engines.base import BaseEngine

log = logging.getLogger("jarvis.tts")

API_URL = "https://api.fish.audio/v1/tts"
DEFAULT_MODEL = "s3-pro-free"
SAMPLE_RATE = 24000
TIMEOUT_SEC = 30.0
#: Fish периодически рвёт соединение на TLS/чтении (WinError 10054, таймаут
#: handshake): 23.12.2026 из 8 запросов подряд прошёл 1. Повторяем только
#: сетевые сбои; HTTP-ошибки (401/402/5xx) не повторяем и не ждём.
_NET_ATTEMPTS = 3
_RETRY_PAUSES = (0.6, 1.4)
_MAX_RESPONSE_BYTES = 12 * 1024 * 1024
_MAX_TEXT_CHARS = 1500

_SENTENCE_END = re.compile(r"[.!?…]+\s+")
_REFERENCE_RE = re.compile(r"^[0-9a-f]{32}$")


class FishEngine(BaseEngine):
    name = "fish"

    #: Голоса, прошедшие живое прослушивание пользователем 23.12.2026:
    #: женские — 1 Анастасия, 5 Молли, 6 Женский; мужской — 8 Jarvis
    #: («джарвиса оставляй»). Остальные прослушанные голоса не понравились
    #: и в выбор не входят; сырой reference_id (32 hex) всё ещё принимается.
    voices = {
        "anastasia": "Анастасия — русский женский (Fish Audio)",
        "molly": "Молли",
        "zhensky": "Женский",
        "jarvis": "Jarvis — спокойный мужской (Fish Audio)",
    }

    #: Ключ голоса → reference_id из библиотеки Fish Audio.
    VOICE_IDS = {
        "anastasia": "ef7303ce0aaa4ffeb518b86afb6c5c9c",
        "molly": "036fa03501204feeace433d2a0f46bcf",
        "zhensky": "b8eb94494a8f4f698201f5d14f70f535",
        "jarvis": "bcc0c8f4345b413e81177a07d0212f71",
    }

    default_quality = "medium"
    default_rate = 1.15

    def __init__(self, voice="anastasia", quality="medium", rate=1.15):
        key = self._load_key()
        if not key:
            raise RuntimeError(
                "Fish TTS: API-ключ не найден в хранилище секретов (fish_api_key)."
            )
        self._key = key
        self.voice = voice if voice in self.voices else "anastasia"
        self.quality = quality
        self.rate = float(rate)

    @staticmethod
    def _load_key():
        try:
            from jarvis import secrets_store
            return secrets_store.load_secret(secrets_store.FISH_API_KEY)
        except Exception:
            log.debug("Fish TTS: секрет недоступен", exc_info=True)
            return None

    @classmethod
    def probe_available(cls):
        """Дешёвая проверка для списка движков: файл секрета на месте."""
        try:
            from jarvis import secrets_store
            return bool(secrets_store.has_secret(secrets_store.FISH_API_KEY))
        except Exception:
            return False

    def is_available(self):
        return bool(self._key)

    def set_voice(self, voice):
        if voice in self.voices:
            self.voice = voice

    def set_rate(self, rate):
        self.rate = float(rate)

    def _model(self):
        try:
            from jarvis import config_manager
            model = str(config_manager.load().get("fish_tts_model") or DEFAULT_MODEL)
        except Exception:
            model = DEFAULT_MODEL
        return model.strip() or DEFAULT_MODEL

    def _reference_id(self, voice):
        key = voice or self.voice
        if key in self.VOICE_IDS:
            return self.VOICE_IDS[key]
        if _REFERENCE_RE.match(str(key)):
            return str(key)
        return self.VOICE_IDS["anastasia"]

    def synthesize(self, text, voice=None, rate=None):
        from jarvis.text_utils import prepare_text

        text = str(text or "").strip()
        if not text:
            raise ValueError("Fish TTS: пустой текст")
        if len(text) > _MAX_TEXT_CHARS:
            text = text[:_MAX_TEXT_CHARS]
        text = prepare_text(text)
        if not text.strip():
            raise ValueError("Fish TTS: после подготовки текста ничего не осталось")
        rate = float(self.rate if rate is None else rate)
        payload = {
            "text": text,
            "reference_id": self._reference_id(voice),
            "format": "wav",
            "sample_rate": SAMPLE_RATE,
        }
        if abs(rate - 1.0) > 0.02:
            payload["prosody"] = {"speed": max(0.5, min(2.0, rate))}
        headers = {
            "Authorization": f"Bearer {self._key}",
            "Content-Type": "application/json",
            "model": self._model(),
        }
        data, content_type = self._post(API_URL, headers, payload)
        data = self._repair_wav(data, content_type)
        return data

    def _post(self, url, headers, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        last_exc = None
        for attempt in range(_NET_ATTEMPTS):
            request = urllib.request.Request(url, data=body, headers=headers, method="POST")
            try:
                with urllib.request.urlopen(request, timeout=TIMEOUT_SEC) as response:
                    content_type = str(response.headers.get("Content-Type") or "")
                    data = response.read(_MAX_RESPONSE_BYTES + 1)
            except urllib.error.HTTPError as exc:
                try:
                    detail = exc.read(600).decode("utf-8", "replace")
                except Exception:
                    detail = ""
                raise RuntimeError(
                    f"Fish TTS: HTTP {exc.code}. Проверьте ключ, модель и баланс."
                    f" Ответ: {detail[:200]}"
                ) from None
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                last_exc = exc
                if attempt + 1 < _NET_ATTEMPTS:
                    pause = _RETRY_PAUSES[min(attempt, len(_RETRY_PAUSES) - 1)]
                    log.warning(
                        "Fish TTS: сетевой сбой (%s), повтор %d/%d через %.1f с",
                        type(exc).__name__, attempt + 2, _NET_ATTEMPTS, pause,
                    )
                    time.sleep(pause)
                    continue
                raise RuntimeError(
                    f"Fish TTS: сеть недоступна ({type(exc).__name__}: {exc})."
                ) from None
            if len(data) > _MAX_RESPONSE_BYTES:
                raise RuntimeError("Fish TTS: ответ больше допустимого размера")
            return data, content_type
        # Сюда не попадаем: цикл всегда выходит через return или raise.
        raise RuntimeError(f"Fish TTS: сеть недоступна ({last_exc})")

    @staticmethod
    def _repair_wav(data, content_type):
        """Проверяет и чинит WAV-заголовок потокового ответа Fish.

        Fish отдаёт потоковый WAV с плейсхолдерами размеров в RIFF и data
        (0xFFFFFFxx): штатный wave-модуль считает длительность по этому
        полю и получает «битый» файл. Реальные размеры известны по длине
        ответа — вписываем их, формат проверяем до проигрывания.
        """
        import struct

        if "text/" in (content_type or "").lower() or "json" in (content_type or "").lower():
            raise RuntimeError(
                "Fish TTS: вместо аудио пришёл текст; проверьте ключ и модель."
            )
        if len(data) < 44 or data[:4] != b"RIFF" or data[8:12] != b"WAVE":
            raise RuntimeError("Fish TTS: ответ не является WAV-файлом")
        out = bytearray(data)
        off = 12
        fmt_ok = False
        data_off = None
        while off + 8 <= len(out):
            cid = bytes(out[off:off + 4])
            size = struct.unpack_from("<I", out, off + 4)[0]
            if cid == b"fmt " and size >= 16:
                afmt, channels, rate, _br, _al, bits = struct.unpack_from(
                    "<HHIIHH", out, off + 8)
                fmt_ok = (afmt == 1 and 1 <= channels <= 2
                          and 8000 <= rate <= 192000
                          and bits in (8, 16, 24, 32))
            elif cid == b"data":
                data_off = off
                break
            off += 8 + size + (size & 1)
        if data_off is None or not fmt_ok:
            raise RuntimeError("Fish TTS: в WAV нет пригодного PCM-потока")
        data_size = len(out) - (data_off + 8)
        if data_size <= 0:
            raise RuntimeError("Fish TTS: пустой WAV")
        struct.pack_into("<I", out, data_off + 4, data_size)
        struct.pack_into("<I", out, 4, len(out) - 8)
        return bytes(out)

    def speak_stream(self, text_iter, voice, rate, token):
        buffer = ""
        full_parts = []

        def _flush(force=False):
            nonlocal buffer
            while True:
                match = _SENTENCE_END.search(buffer)
                if match is None:
                    break
                sentence = buffer[:match.end()].strip()
                buffer = buffer[match.end():]
                if sentence and not token.is_set():
                    self._play(sentence, voice, rate, token)
            if force and buffer.strip() and not token.is_set():
                self._play(buffer.strip(), voice, rate, token)
                buffer = ""

        for chunk in text_iter:
            if chunk:
                full_parts.append(chunk)
                buffer += chunk
            if token.is_set():
                break
            _flush()
        if not token.is_set():
            _flush(force=True)
        return "".join(full_parts).strip()

    def _play(self, sentence, voice, rate, token):
        from jarvis.text_utils import prepare_text

        text = prepare_text(sentence)
        if not text.strip().strip("\u200b\u200c\u200d\ufeff\u00ad"):
            return
        if token.is_set():
            return
        wav = self.synthesize(text, voice, rate)
        if not wav or token.is_set():
            return
        self._output_wav(wav, token)
