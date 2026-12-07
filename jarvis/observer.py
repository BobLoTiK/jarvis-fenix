"""Observer — фоновое наблюдение за диалогом.

Извлекает факты только из утверждений пользователя,
сохраняет в profile / learning.

Работает параллельно основному диалогу. Не блокирует.
Если LLM недоступна — молчит.
"""

import json
import logging
import threading
import time
from collections import deque

from jarvis import access, fact_gate

log = logging.getLogger("jarvis.observer")


EXTRACT_PROMPT = """Ты — анализатор диалога. На вход даётся история сообщений.
Извлеки только прямые утверждения пользователя о себе. Вопросы, цитаты, предположения и ответы ассистента не являются фактами о пользователе.

Верни ТОЛЬКО JSON:
{
  "name": null или "Максим",
  "city": null или "Нижний Новгород",
  "age": null или 18,
  "style": null или "formal|friendly|sarcastic|brief",
  "facts": {
    "ключ": "значение"
  }
}

Правила:
- name — имя пользователя («меня зовут Максим», «я Максим»).
- city — город в ИМЕНИТЕЛЬНОМ падеже («живу в нижнем» → «Нижний Новгород»).
- age — целое число лет.
- style — если юзер описал предпочтения общения.
- facts — объект с фактами: «нравится», «не нравится», «работа», «увлечение», «настроение».
- Если факт не упомянут — null или {}.
- НЕ выдумывай. Только то, что явно сказано.
- Отвечай ТОЛЬКО JSON."""


class DialogObserver:
    """Наблюдатель диалога. Работает в отдельном потоке."""

    def __init__(self, config, brain, profile_module, learning_module,
                 min_interval: float = 30.0, batch_size: int = 6):
        self.config = config
        self.brain = brain
        self.profile = profile_module
        self.learning = learning_module

        self.min_interval = min_interval
        self.batch_size = batch_size

        self._history: deque = deque(maxlen=20)
        self._last_extract = 0.0
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

        # Отказы гейта фактов по причинам — для диагностики без значений.
        self.rejected: dict[str, int] = {}

        # Дефолт False — как в DEFAULT_CONFIG: наблюдение за диалогом
        # включается только согласием пользователя (чекбокс в GUI).
        self._enabled = bool(
            brain is not None
            and getattr(brain, "available", False)
            and config.get("observer_enabled", False)
        )
        if self._enabled:
            log.info("Observer: включён (интервал %.0f сек, батч %d)",
                     min_interval, batch_size)
        else:
            log.info("Observer: выключен (нет согласия в конфиге "
                     "или LLM недоступна)")

    def start(self) -> None:
        if not self._enabled:
            return
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._loop, daemon=True, name="observer"
        )
        self._thread.start()
        log.info("Observer: поток запущен")

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)

    def observe(self, role: str, text: str) -> None:
        """Добавляет сообщение в буфер."""
        if not self._enabled or not text:
            return
        # В гостевом режиме диалог не учит память: это личный сбор данных.
        if access.is_guest(getattr(self, "config", None)):
            return
        with self._lock:
            self._history.append({"role": role, "text": text})

    def _loop(self) -> None:
        while not self._stop.is_set():
            self._stop.wait(5.0)
            if self._stop.is_set():
                break

            now = time.time()
            with self._lock:
                history_len = len(self._history)
                if history_len < self.batch_size:
                    continue
                if now - self._last_extract < self.min_interval:
                    continue
                history = list(self._history)

            try:
                self._extract(history)
                self._last_extract = time.time()
            except Exception:
                log.exception("Observer: ошибка извлечения")

    def _extract(self, history: list) -> None:
        if not history:
            return

        lines = []
        for msg in history[-self.batch_size:]:
            if msg.get("role") == "user":
                lines.append(f"Пользователь: {msg['text']}")
        if not lines:
            return
        dialog = "\n".join(lines)

        log.debug("Observer: извлекаю факты из %d сообщений", len(history))

        # В облако переписка уходит только по явному согласию пользователя.
        # Локальная Ollama — другое дело: данные не покидают машину.
        allow = getattr(self.brain, "cloud_allows_background", None)
        if callable(allow) and not allow():
            log.info("Observer: включено облако без согласия на личные данные — "
                     "извлечение фактов пропущено")
            return

        try:
            raw = self.brain._request(
                [
                    {"role": "system", "content": EXTRACT_PROMPT},
                    {"role": "user", "content": dialog},
                ],
                timeout=15.0,
                num_predict=200,
            )
            data = json.loads(raw)
        except json.JSONDecodeError:
            log.debug("Observer: LLM вернула не JSON")
            return
        except Exception:
            log.exception("Observer: LLM не справилась")
            return

        if not isinstance(data, dict):
            return

        self._apply(data)

    def _apply(self, data: dict) -> None:
        applied = []

        name = (data.get("name") or "").strip()
        if name and not self.profile.get("name"):
            verdict = fact_gate.check_name(name)
            if verdict.ok:
                self.profile.set("name", verdict.value)
                applied.append(f"name={verdict.value}")
            else:
                self._reject("name", verdict.reason)

        city = (data.get("city") or "").strip()
        if city and not self.profile.get("default_city"):
            verdict = fact_gate.check_city(city)
            if verdict.ok:
                self.profile.set("default_city", verdict.value)
                applied.append(f"city={verdict.value}")
            else:
                self._reject("city", verdict.reason)

        age = data.get("age")
        # JSON иногда отдаёт 18.0 вместо 18 — приводим, иначе гейт отвергнет.
        if isinstance(age, float) and age.is_integer():
            age = int(age)
        if age is not None:
            verdict = fact_gate.check_age(age)
            if not verdict.ok:
                self._reject("age", verdict.reason)
            elif not self.profile.get("age"):
                self.profile.set("age", int(verdict.value))
                applied.append(f"age={verdict.value}")

        style_raw = (data.get("style") or "").strip().lower()
        if style_raw:
            verdict = fact_gate.check_style(style_raw)
            if not verdict.ok:
                self._reject("style", verdict.reason)
            else:
                try:
                    from jarvis import persona

                    current = persona.get().get("speech_style", "friendly")
                    if current == "friendly":
                        persona.set_field("speech_style", verdict.value)
                        applied.append(f"style={verdict.value}")
                except Exception:
                    log.exception("Observer: ошибка установки стиля")

        facts = data.get("facts") or {}
        if isinstance(facts, dict):
            for key, value in facts.items():
                if not isinstance(value, str) or not value.strip():
                    continue
                # Гейт: память уходит в промпт, поэтому текст из модели
                # проверяется до записи — инструкция или секрет не пройдут.
                verdict = fact_gate.check_fact(str(key), value)
                if not verdict.ok:
                    self._reject("facts", verdict.reason)
                    continue
                if self.learning.get_fact(verdict.key):
                    continue
                self.learning.add_fact(verdict.key, verdict.value)
                applied.append(f"{verdict.key}={verdict.value}")

        if applied:
            log.info("Observer: применил — %s", ", ".join(applied))

    def _reject(self, field: str, reason: str) -> None:
        """Считает отказ гейта. Значение не логируется — только поле и причина."""
        counters = getattr(self, "rejected", None)
        if counters is None:
            # экземпляр мог быть собран через __new__ в тестах
            counters = self.rejected = {}
        counters[reason] = counters.get(reason, 0) + 1
        log.info("Observer: отклонено (%s) — %s", field, reason)