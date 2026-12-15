# 🏗 Архитектура «Феникс»

> Документ описывает модули проекта, их роль и связи.
> Помогает быстро вникнуть в проект — человеку или LLM.

JASTIN — целевое видение Феникса от работодателя, а этот документ описывает
**текущую реализацию**. Путь к цели и разрывы:
[план перехода](docs/PHOENIX_JASTIN_RECONCILIATION.md), этапы R0–R6 в PLAN.md.
Пока нет совместимого Uvoxus API, ZeroMQ event bus, SQLCipher и голосовой
биометрии; это целевые работы, не основание отвергать видение.

---

## 📑 Содержание

- [🏗 Архитектура «Феникс»](#-архитектура-феникс)
  - [📑 Содержание](#-содержание)
  - [🗂 Два корня путей](#-два-корня-путей)
    - [Fallback для `PROGRAM_DIR`](#fallback-для-program_dir)
    - [В `USER_DIR` также живут](#в-user_dir-также-живут)
  - [🗺 Карта модулей](#-карта-модулей)
  - [🔄 Поток обработки фразы](#-поток-обработки-фразы)
  - [🎓 Онбординг (первый запуск)](#-онбординг-первый-запуск)
  - [👁 Observer (фоновое извлечение фактов)](#-observer-фоновое-извлечение-фактов)
  - [🎭 Персона](#-персона)
  - [💗 Mood](#-mood)
  - [🖥 UIA](#-uia)
  - [⚡ Реестр быстрых обработчиков](#-реестр-быстрых-обработчиков)
  - [👤 Универсальный профиль (`set_profile` / `get_profile`)](#-универсальный-профиль-set_profile--get_profile)
  - [🖼 GUI (Flet 1.0.3)](#-gui-flet-103)
    - [Режим запуска](#режим-запуска)
    - [Трей](#трей)
    - [Темы GUI](#темы-gui)
    - [Подписки GUI](#подписки-gui)
    - [Вкладка «Микрофон»](#вкладка-микрофон)
    - [Салют (праздничный)](#салют-праздничный)
    - [Иконка окна](#иконка-окна)
  - [👥 Мультипрофиль](#-мультипрофиль)
  - [⚙️ Поток конфига](#️-поток-конфига)
  - [🌤 Погода и курс валют](#-погода-и-курс-валют)
  - [📂 Открытие файлов в редакторе](#-открытие-файлов-в-редакторе)
  - [📦 Пак-команды с аргументами](#-пак-команды-с-аргументами)
  - [🚀 Лаунчер (`Феникс.exe`)](#-лаунчер-фениксexe)
  - [🧩 Ключевые объекты](#-ключевые-объекты)
  - [💾 Файлы данных](#-файлы-данных)
  - [🌐 Внешние зависимости](#-внешние-зависимости)
  - [🧪 Тесты](#-тесты)
  - [🏗 Инфраструктура](#-инфраструктура)
    - [`.venv311`](#venv311)
    - [Git](#git)
    - [`commit.bat`](#commitbat)
  - [📦 Сборка и установка](#-сборка-и-установка)
    - [`scripts/make_icon.py`](#scriptsmake_iconpy)
    - [`scripts/make_installer_images.py`](#scriptsmake_installer_imagespy)
    - [`scripts/build_exe.py`](#scriptsbuild_exepy)
    - [`installer.iss`](#installeriss)
    - [`create_shortcut.bat`](#create_shortcutbat)
  - [⚠️ Что важно помнить при доработке](#️-что-важно-помнить-при-доработке)
    - [Код](#код)
    - [GUI](#gui)

---

## 🗂 Два корня путей

~~~~
PROGRAM_DIR — C:\ProgramData\Phoenix\   (ASCII, для Vosk/Whisper)
USER_DIR    — %APPDATA%\Phoenix\         (личные данные юзера)
~~~~

> **Почему:** Vosk (C++ на Kaldi) **ломается** на не-ASCII путях
> (`C:\Users\Максим\...`). Поэтому модель Vosk и кэш Whisper — **всегда
> в `PROGRAM_DIR`** (ASCII). Остальное — в `USER_DIR` (кириллица ок).

**Управляет `jarvis/paths.py`:**

| Метод | Путь |
|---|---|
| `paths.program_dir()` | `C:\ProgramData\Phoenix` |
| `paths.user_dir()` | `%APPDATA%\Phoenix` |
| `paths.program_models_dir()` | `C:\ProgramData\Phoenix\models` |
| `paths.program_whisper_cache_dir()` | `C:\ProgramData\Phoenix\whisper-cache` |
| `paths.logs_dir()` | `%APPDATA%\Phoenix\logs` |
| `paths.profiles_dir()` | `%APPDATA%\Phoenix\profiles` |
| `paths.config_path()` | `%APPDATA%\Phoenix\config.json` |

### Fallback для `PROGRAM_DIR`

1. `C:\ProgramData\Phoenix`
2. `C:\Phoenix`
3. `%TEMP%\Phoenix`
4. `<рядом с exe>\runtime`

### В `USER_DIR` также живут

- `timers.json` — напоминания.
- `tasks.json` — задачи.
- `dialog.json` — в `profiles/<user>/`.

---

## 🗺 Карта модулей

~~~~
jarvis/
├── main.py           — точка входа, Jarvis, barge-in, cmd_lock
├── config.py         — Config в памяти + подписки
├── config_manager.py — атомарная запись (FileLock per-path)
├── paths.py          — PROGRAM_DIR / USER_DIR
├── brain.py          — LLM: Ollama или облако; parse() / chat_stream() / onboarding_chat()
├── cloud_llm.py      — облачные провайдеры (OpenAI-совместимые, Anthropic), SSE-стрим
├── secrets_store.py  — ключи API: шифрование Windows DPAPI + отпечаток SHA-256
├── cache_maintenance.py — чистка __pycache__ при смене версии (правки файлов на диске)
├── eventbus.py       — шина событий: очередь + один поток-диспетчер
├── registry.py       — типизированные реестры: быстрые обработчики, проверки doctor
├── loopguard.py      — страж повторов и пинг-понга в составных командах
├── history_search.py — поиск по сохранённым разговорам (только локальные файлы)
├── memory_policy.py  — политика памяти фактов: ключи, категории, дубли
├── fact_gate.py      — гейт фактов: что из ответа LLM можно писать в память
├── taint.py          — метки данных и политика стоков (секрет не уходит)
├── boundary.py       — шлюз на выходе: redact/warn/block, fail-closed
├── background.py     — фоновые задачи: id, вывод, ожидание, отмена
├── access.py         — режимы доступа: обычный/гостевой, явный отказ
├── skills.py         — навыки: манифест, права, постепенное раскрытие
├── goals.py          — цели пользователя в профиле: запись, закрытие, лимит
├── doctor.py         — `python -m jarvis.doctor`: сводка готовности, код возврата
├── intents/          — пакет (после рефакторинга)
│   ├── handler.py    — IntentHandler, pipeline, подписки
│   ├── context.py    — Ctx для стадий
│   ├── clarification.py — session-only target/time/unit, общий deadline/валидация
│   ├── verbs.py      — COMMAND_VERBS, CANCEL, SEARCH_VERBS
│   ├── password.py   — хеш пароля, миграция, DANGER_ACTIONS
│   ├── sites.py      — SITES из packs/sites.json
│   ├── execute.py    — dispatch: action → функция + UIA-обработчики
│   ├── stages/       — 12 стадий pipeline
│   │   ├── base.py       — class Stage
│   │   ├── cancel.py     — «стоп», «хватит»
│   │   ├── onboarding.py — LLM-диалог + _looks_like_command
│   │   ├── correction.py — learning.find_correction
│   │   ├── password.py   — пароль + «удали профиль»
│   │   ├── memory.py     — dialog
│   │   ├── pending.py    — уточнения
│   │   ├── clipboard.py  — 4 команды буфера
│   │   ├── modes.py      — commands/llm/combo
│   │   ├── compound.py   — «открой стим и запусти доту»
│   │   ├── clarification.py — вопрос о недостающем слоте
│   │   ├── fast.py       — вызов реестра
│   │   └── llm.py        — brain.parse + chat_stream
│   └── fast/         — 21 быстрый обработчик (реестр)
│       ├── custom.py, small_talk.py, music.py, screenshot.py
│       ├── uia.py, open.py, voices.py, packs.py
│       ├── timers.py, goals.py, tasks.py, persona.py, profile.py
│       ├── history.py, memory.py, system.py, debug.py
│       └── undo.py, correction.py, weather.py
├── reply.py          — Reply (text | stream)
├── gui.py            — Flet GUI + PALETTES + fireworks
├── history.py        — стек отмены
├── stt.py            — Vosk (wake) + Whisper, HF_HOME временно
├── vad.py            — Silero VAD ONNX + SpeechHangover
├── tts.py            — фасад над tts_engines, per-call token
├── nonverbal.py      — политика звуковых реакций
├── audio_output.py   — общий PCM-плеер/микшер
├── recognition.py    — ASR evidence и сверка критичных деталей
├── language/         — числа, морфология, единицы, время
├── memory_context.py — отбор личного контекста по запросу
├── tts_engines/      — BaseEngine + Silero / Piper / SAPI / Fish (облако)
├── modes.py          — commands / llm / combo
├── voices.py         — смена голоса активного движка
├── packs.py          — загрузка/выгрузка паков
├── profile.py        — profiles/<user>/profile.json + subscribe
├── persona.py        — персона: стиль, черты, backstory
├── mood.py           — эмоциональное состояние (neutral/happy/...)
├── prosody.py        — эмоции из голоса (RMS + pitch + ZCR)
├── uia.py            — окна, вкладки, кнопки (21 браузер по PID)
├── memory.py         — profiles/<user>/dialog.json (атомарно)
├── observer.py       — фоновое извлечение фактов через LLM
├── first_run.py      — greeting, is_first_run, mark_done
├── learning.py       — факты + коррекции
├── weather.py        — погода/курс + настраиваемый TTL
├── timers.py         — напоминания (USER_DIR, атомарно)
├── tasks.py          — задачи (USER_DIR, атомарно)
├── actions.py        — окна, медиа, _looks_like_cmd, _activate_window_hard
├── text_utils.py     — normalize(), strip_cjk(), prepare_text()
├── celebrations.py   — поздравление с ДР (триггеры из config)
├── files.py          — папки (Desktop, Downloads, ...)
├── apps.py           — каталог приложений
├── installed.py      — индекс меню «Пуск»
├── steam.py          — индекс игр Steam
├── matching.py       — нечёткое сравнение + транслитерация
├── model.py          — загрузка Vosk (всегда в ASCII-путь)
├── recorder.py       — запись макросов
├── tray.py           — трей: иконка в daemon-потоке, меню, выход
└── (vision.py / hermes.py / resources.py — НЕ существуют,
                     это планы на Этап 8, файлов в репозитории нет)
~~~~

---

## 🔄 Поток обработки фразы

~~~~
Микрофон
   ↓
stt.Listener (Vosk) — текст + word confidence
   ↓
stt.WhisperTranscriber — уточняет (HF_HOME временно → ASCII)
   ↓
main.Jarvis._process → обращение/окно диалога + PCM/ASR gate; сомнение → повтор
   ↓
intents.IntentHandler.handle(raw) → password ветка или language.analyze_command → normalize
   ↓
Pipeline (12 стадий, порядок важен):
   ├── cancel       — отмена
   ├── pending      — ответ на слот, до онбординга и коррекции
   ├── onboarding   — первый запуск
   ├── correction   — сохранённая коррекция (не для заполненного слота)
   ├── password     — защита опасных действий
   ├── memory       — память диалога
   ├── clipboard    — буфер
   ├── modes        — режим
   ├── compound     — составные команды; остановка на вопросе/пароле
   ├── clarification — недостающий target/time/unit
   ├── fast         — прежний приоритет реестра, включая custom
   └── llm          — локальный разбор/диалог
   ↓
main.Jarvis.say(reply) ← _say_lock (обработку команды защищает cmd_lock)
   ├── если text → speaker.play_async()
   └── если stream → speaker.speak_stream() + tee → gui.add_stream_chunk()
   ↓
tts.Speaker → tts_engines: Silero / Piper / SAPI / Fish (облако)
~~~~

**Порядок:** `mood.apply_from_text(cmd)` вызывается в handler после разбора
результата. Просодия применяется в голосовом `_process` до handler.
Сомнительная расшифровка не доходит до этих шагов.

---

`intents/clarification.py` использует существующий `_pending_question`.
Временное состояние не сохраняется в профиль: одно ожидание, 30 с (monotonic),
три неудачных ответа. Новый поддержанный запрос/отмена/смена профиля очищают его.
Результат возвращается в pipeline, не вызывает исполнитель в обход защиты.
Точный поиск custom вынесен в чистый `find_custom`, его приоритет сохраняется.
Метрики handler/stages не содержат входного текста и не измеряют STT/TTS/stream.

### Файловый аудиопрогон (opt-in, не runtime UI)

`prepare` → системный русский WinRT или локальные записи → PCM16/mono/16kHz
→ варианты clean / −12 dB / шум 20 dB SNR → WAV + SHA256 + hash сценариев.
`run` → `Listener(file_mode=True).feed_pcm()` → тот же callback/VAD/hangover/
`_consume_audio`, что в микрофонном пути → endpoint Vosk → `_process`/
Whisper/ASR gate → ограниченный cancel/pending/compound/clarification/fast pipeline.
Для open/timer — журнал в памяти вместо действий; memory/mood записи выключены,
нет Observer, индексации приложений, загрузки профиля, LLM, GUI или Speaker.

`tests/audio/runtime.py` блокирует сетевые соединения; local_files_only для Whisper,
VAD без auto_download. Отслеживаются ошибки и fallback VAD/Whisper: они не могут
стать full-pass. Начало/хвост записи известны, FinalResult искусственно не вызывается.
`audio_ms` — позиция на шкале WAV, `wall_ms` — вычисления, не mouth-to-ear latency.
Корпус и отчёты локальны в USER_DIR/audio-regression; транскрипты/ответы/текст действий
сохраняются только при явном --include-transcripts. Fast-контракты идут в CI;
реальные модели и качество голоса — отдельный запуск. См. tests/audio/README.md.

## 🎓 Онбординг (первый запуск)

> **Не сценарии.** LLM ведёт **живой диалог**.

~~~~
first_run.greeting() → «Привет! Я Феникс, локальный голосовой помощник.
                        Не хочешь немного поболтать? Расскажи — чем
                        занимаешься, что нового?»

Пользователь отвечает
   ↓
stages/onboarding.py
   ├── if not first_run.is_first_run() → None
   ├── if LLM недоступна → first_run.mark_done() → None
   ├── if _looks_like_command(cmd) → None (пусть идёт в обычный handle)
   ├── history = list(dialog)[-10:]
   ├── force_done = user_msgs >= 6
   ├── result = brain.onboarding_chat(cmd, history)
   │   → {"reply": str, "name": str|None, "style": str|None, "onboarding_done": bool}
   ├── profile.set("name", ...) если LLM вернула
   ├── persona.set_field("speech_style", ...) если LLM вернула
   └── if onboarding_done or force_done → first_run.mark_done()
~~~~

**`brain.onboarding_chat()`** — отдельный промпт (`ONBOARDING_CHAT_PROMPT`).
Цели: узнать имя/стиль, **не допрашивать**, завершить за 3–5 обменов.

**`_looks_like_command(cmd)`** — быстрая проверка: если фраза начинается
с глагола-команды (`COMMAND_VERBS`), онбординг её **пропускает**.

**`first_run.py`** — минимальный:

| Функция | Что делает |
|---|---|
| `is_first_run()` | `not persona.is_onboarded()` |
| `greeting()` | текст приветствия |
| `mark_done()` | `persona.mark_onboarded()` |

---

## 👁 Observer (фоновое извлечение фактов)

> **Не спрашивает — слушает.** При согласии пользователя анализирует только
> его сообщения. Ответы Феникса исключаются перед запросом в LLM; вопросы,
> цитаты и предположения не должны становиться фактами.

~~~~
Jarvis._process → observer.observe("user", cmd)
                → observer.observe("assistant", reply)
   ↓
DialogObserver._loop (раз в 5 сек)
   ├── if len(history) < batch_size (6) → ждём
   ├── if now - last_extract < min_interval (30) → ждём
   ├── history = list(self._history)
   ├── только role=user → LLM: EXTRACT_PROMPT
   │   → {"name": ..., "city": ..., "age": ..., "style": ..., "facts": {...}}
   └── _apply(data)
       ├── profile.set("name", ...) если пусто
       ├── profile.set("default_city", ...) если пусто
       ├── profile.set("age", ...) если пусто
       ├── persona.set_field("speech_style", ...) если friendly
       └── learning.add_fact(k, v) для facts
~~~~

**Ключевое:** observer **не блокирует** диалог. Работает **параллельно**.
Каждый кандидат (`name`, `city`, `age`, `style`, факты) проходит `fact_gate`:
инструкция, секрет, вопрос, многострочный или слишком длинный текст в память
не пишутся, отказы считаются по причинам (`observer.rejected`) без значений.

**Конфиг:** `observer_enabled: false` (по умолчанию ВЫКЛЮЧЕН — согласие
даётся галочкой в «Настройки → Приватность»), `min_interval: 30.0`,
`batch_size: 6`. Ход извлечения — `logs/observer.log`.

---

## 🛡 Контроль исходящих данных (taint + boundary)

> **Секрет не уходит наружу молча.** Данные получают метки, у стоков есть
> таблица запретов, а один шлюз проверяет облачный запрос до отправки.

~~~~
execute_intent(action, intent)
   ├── taint.guard_action(action, строковые поля интента)
   │     ├── detect() → secret / pii / external
   │     ├── SINK_POLICY[action] ∩ метки → отказ, обработчик не вызван
   │     └── событие SECURITY_ALERT: сток, метки, причина — без текста
   └── _DISPATCH[action](...)

CloudLLM._post(...)
   └── boundary.guard().scan_payload(payload, "cloud:<provider>")
         ├── сканеров нет или сканер сломан → block (fail-closed)
         ├── redact → строки замаскированы до json.dumps (JSON не ломается)
         └── SECURITY_ALERT без текста
~~~~

Стоки (`taint.SINK_POLICY`): `search`, `open_site`, `type_text`,
`create_file`, `clipboard_copy_last` — им нельзя нести метку `secret`.
Режим шлюза по умолчанию `redact`; `warn` и `block` — параметр
`BoundaryGuard`. Отличие от OpenJarvis осознанное: отсутствие сканера —
отказ, а не «работаем без сканеров».

---

## ⏳ Фоновые задачи (background)

> **Долгий ход не держит соединение.** У работы есть id, вывод порциями,
> ожидание и просьба об остановке.

~~~~
POST /v1/jobs {session_id, text}
   └── background.manager().submit("api-turn", fn)
         ├── Task(id, status, output[], result, error)
         ├── поток-демон выполняет fn(task) → turn_payload(...)
         └── события TASK_STARTED / TASK_FINISHED / TASK_CANCELLED
GET /v1/jobs, GET /v1/jobs/<id>, DELETE /v1/jobs/<id>
~~~~

Отмена кооперативная: `handler.handle` нельзя безопасно выдернуть на
середине, поэтому задача помечается `cancelled`, а её результат
отбрасывается (`_run_job` проверяет `job.cancelled` до и после хода).
Вывод ограничен `MAX_OUTPUT_LINES`, завершённые задачи — до `MAX_FINISHED`.
В событиях нет ни текста запроса, ни ответа.

---

## 🔐 Режимы доступа (access)

Обычный и гостевой режим — одна настройка (`access_mode`) и один список
закрытых действий (`access.RESTRICTED_ACTIONS`). Гостевой режим не про
секретность модели, а про то, что за компьютером не хозяин.

~~~~
«гостевой режим» ──► fast.access.access_fast ──► access.set_mode("guest")
«выйти из гостя» ──► пароль (если настроен) ──► set_access_mode
guest ──► execute_intent ──► access.check(action) ──► отказ
guest ──► danger_gate ──► отказ ДО вопроса о пароле
guest ──► handler._remember / observer.observe ──► ничего не пишется
guest ──► AccessStage (личные темы) ──► отказ ДО быстрых правил
guest ──► stages/fast (личные правила) ──► ответ закрыт
guest ──► _chat_stream ([] контекста) / _system_with_context (без персоны) ──► модель чистая
~~~~

Отказ (`access.REFUSAL_GUEST`) не зависит от формулировки: повторная
попытка — тот же текст, состояние режима не меняется. Режимы работы
(`commands`/`llm`/`combo`) — другое понятие, их трогать не надо: фразы
«гостевой режим»/«режим доступа» не пересекаются с «режим команд».

---

## 🧩 Навыки (skills)

Навык — папка `skills/<имя>/` с `manifest.json` и `SKILL.md`. Команды
навыка живут по тем же правилам, что паки и свои команды: фразы матчатся
`match_custom`, исполнение — `execute_custom` (значит, опасные шаги идут
через общий парольный гейт).

~~~~
skills/focus/
  manifest.json  {name, description, permissions, commands[]}
  SKILL.md       инструкция (второй уровень раскрытия)
     │
     ├── запрет: имя не slug / нет SKILL.md / неизвестное право
     ├── запрет: команда требует право, которого нет в манифесте
     └── запрет: version не целое / команд больше 50
~~~~

Права выводятся из действий (`permission_of`): `files`, `network`,
`clipboard`, `memory`, всё остальное — `system` (консервативно; старая
команда произвольной оболочки тоже `system`). Права не дают разрешений —
они лишь не пускают навык, который врёт о том, что делает.

Постепенное раскрытие: список («какие навыки») — имя, описание, статус;
полный `SKILL.md` — только по «что умеет навык X», с лимитом
`MAX_BODY_CHARS` и пометкой об усечении.

---

## 🧠 Векторная память фактов (RAG)

> **Производная структура.** Источник правды — `profile.json` (ключ `facts`);
> `memory_index.json` можно удалить в любой момент. Реплик диалога в нём нет —
> короткая память (`dialog.json`) и долгая не дублируются.

~~~~
learning.add_fact(k, v) → vectormem.index_fact() → будим воркер
   ↓
vectormem._worker_loop (daemon «vectormem-index»)
   └── sync(): сверка facts ↔ items, эмбеддинг батчами по 16
       └── Ollama POST /api/embed → profiles/<user>/memory_index.json
   ↓
диалог: brain.chat_stream(cmd)
   └── _system_with_context(CHAT_SYSTEM, cmd)
       ├── memory_context.select_memory(cmd) → допустимые профиль/ключи фактов
       ├── vectormem.build_prompt_block(cmd, allowed_keys=...) → разрешённые top-K
       └── learning.build_context(query=cmd, include_facts=not rag) — без дублей
~~~~

**Правило трёх уровней:** эмбеддинги живы → top-K по косинусу (L1);
эмбеддингов нет → лексический поиск по словам (L2); ничего выше порога —
блок пустой (L3), и brain использует только детерминированный контекст
текущего запроса. Без запроса или релевантности личных данных в system prompt нет.

**Отбор — только при явном лидере.** Замер на живых nomic-embed-text
(14.10.2026, 5 фактов): релевантное совпадение 0.66–0.74, случайный факт
0.58–0.63 — шкалы **перекрываются**, одного порога мало. Поэтому блок
добавляется, только если лидер выше `min_score` (0.6) и отрывается от
второго места на `margin` (0.04); одинокому хиту планка выше (0.64).
Нет явного лидера — блок пуст, brain остаётся в ограниченном по запросу
контексте. Ошибка/отключение RAG и малое число фактов не возвращают полный профиль.

**Ключевое:** индексация — только в фоне, голосовой цикл её не ждёт
(горячий таймаут 2.5 с, фоновый 60 с: первый вызов грузит модель ~20 с).
Предохранитель: 3 ошибки подряд → 300 с пауза.

**«Забудь про X»** — порог 0.7, выше, чем у отбора: удаление необратимо.
Замер: настоящая цель 0.72–0.755, «похожее, но не то» ≤0.667 — разделяется
чисто, посторонний факт не сносится.

**Конфиг:** `memory_rag_enabled: false` (по умолчанию ВЫКЛЮЧЕН — согласие
даётся галочкой в «Настройки → Приватность», применяется сразу),
`memory_rag_model: "nomic-embed-text"` (`ollama pull nomic-embed-text`),
`memory_rag_top_k: 3`, `memory_rag_min_score: 0.6`,
`memory_rag_margin: 0.04`, `memory_rag_lexical_min_score: 0.35`,
`memory_rag_timeout: 2.5`, `memory_rag_max_items: 500`,
`memory_rag_lexical_fallback: true`.

---

## Язык, ASR quality gate и PCM-реакции

`jarvis/language/`: `Analysis(original, command, numbers, issue)` сохраняет исходный
текст, разбирает только известные числовые слоты и сообщает неоднозначность.
`text_utils.prepare_text()` применяет общую речь/морфологию для прямого и streaming TTS.
`recognition.py` отделяет качество сигнала от уверенности текста; метрики не содержат
саму расшифровку. Whisper не получает список ожидаемых команд/города в initial_prompt.
Проверяются все непустые сегменты; сомнительный фрагмент нельзя просто выкинуть
(он мог содержать число или «не»). Отказ — до user GUI-message/Observer/handler.

`Reply.allow_nonverbal` — явное разрешение диалогового ответа, default false.
Speaker создаёт per-call token и регистрирует его в своей политике Nonverbal.
`BaseEngine.set_wav_player(Speaker._play_wav)` направляет прямую и streaming-озвучку
Silero/Piper в один `audio_output.play_wav`. Самостоятельно созданный движок
пользуется тем же PCM-плеером без реакции.

`Nonverbal.take(token)` атомарно делает максимум одну попытку на ответ: opt-in,
вероятность, монотонный cooldown, mood → доступный CC0-сэмпл. Настройки читаются
на лету. Слабые ссылки на токены не копят старые диалоги.
Микшер ресэмплирует mono-сэмпл под TTS, копирует его в каналы речи, ставит −15 дБ
относительно RMS активной речи и ограничивает пик. При короткой речи хвост сэмпла
доигрывается тем же потоком; barge-in обрывает оба одним token.
Отдельного плеера/потока реакций и разбора LLM-тегов нет.

SAPI играет нативно, реакция пропускается без нарушения озвучки. Кашель не
автоматизирован. Плохой/пропавший сэмпл не блокирует речь. Windows-fallback на
winsound применяется до вывода первого PCM-блока, не переигрывает частично
прозвучавший ответ; временный WAV удаляется после остановки.
Дефолты/границы и включение — в README/PROJECT, происхождение — в assets/nonverbal.

### Решение «чёткая / нечёткая / не команда»

`jarvis/decision.py` — чистая функция над доказательствами, без GUI/аудио/сети:

~~~~
decide(text, quality=, match=, secondary=, candidates=) -> Decision
  kind: clear | unclear | not_a_command
~~~~

- Каналы: уверенность ASR (`recognition.Quality`), совпадение с известными
  командами (`match_score`), вторая гипотеза текста (`secondary` — Whisper против
  Vosk). Согласие двух каналов → `clear`; расхождение или слабый ASR → `unclear`.
- `unclear` — повтор/уточнение, **никогда** действие. Решения safety (пароль,
  pending, опасные действия) принимаются раньше и здесь не пересматриваются.
- Отрицание: «не выключай музыку» похоже на «выключи музыку», поэтому при «не»
  в фразе и положительном найденном совпадении решение — `unclear`.
- Семантический слой (шаг 1): `semantic_normalize` — мусор («плиз»), синонимы
  («вруби» → «включи»). Шага с эмбеддингами нет: без файла модели честный откат
  к словарю. Включение — `decision_semantic_enabled` (default false).
- Интеграция: `main._decision_needs_repeat` (флаг `decision_enabled`) и
  `custom.find_custom(..., semantic=)`; при выключенных флагах путь прежний.
- Пороги — `decision_clear_score` / `decision_unclear_score` /
  `decision_asr_min_confidence` / `decision_agreement_min`; `Thresholds.from_config`
  валидирует (0..1, `unclear <= clear`, битое → дефолт).
- Корпус `tests/fixtures/decision_cases.json` + `tests/test_decision.py`.


## 🎭 Персона

**Файл:** `jarvis/persona.py`.

**Хранится в `profile.json` → `persona`:**

~~~~json
{
  "assistant_name": "Феникс",
  "speech_style": "friendly",
  "traits": [],
  "backstory": "",
  "onboarding_done": false,
  "onboarding_at": 0.0,
  "onboarding_step": 0
}
~~~~

**Стили:** `formal` / `friendly` / `sarcastic` / `brief`.

**API:**

| Метод | Что делает |
|---|---|
| `get()` | dict (с дефолтами) |
| `set_field(key, value)` | bool |
| `normalize_style(text)` | `"строгий"` → `formal` |
| `build_prompt_block()` | блок для system prompt |
| `describe()` | человеческое описание для озвучки |
| `mark_onboarded()` | отметить завершение |
| `reset_onboarding()` | сброс |
| `is_onboarded()` | bool |

**В `brain._system_with_context()`:**

~~~~
base (CHAT_SYSTEM) + persona.build_prompt_block()
                  + mood.build_prompt_block()
                  + learning.build_context()
~~~~

**Команды (`fast/persona.py`):**

| Фраза | Действие |
|---|---|
| «поменяй стиль на строгий» | → `formal` |
| «какой у тебя стиль» | → `describe()` |
| «как тебя зовут» | → `assistant_name` |
| «давай заново познакомимся» | → `reset_onboarding()` |

---

## 💗 Mood

**Файл:** `jarvis/mood.py`.

**Состояния:** `neutral` / `happy` / `excited` / `annoyed` / `bored` / `tired`.

**Хранится в `profile.json` → `mood`:**

~~~~json
{
  "state": "happy",
  "since": 1791626400.0,
  "reason": "похвала"
}
~~~~

**API:**

| Метод | Что делает |
|---|---|
| `get()` | dict (с дефолтами) |
| `get_state()` | строка состояния |
| `set_mood(state, reason)` | установить + оповестить подписчиков |
| `detect(cmd)` | эвристика: какое состояние вызвать? |
| `apply_from_text(cmd)` | detect + set |
| `decay(max_age_sec)` | возврат к `neutral` |
| `effective_rate(base)` | множитель для TTS |
| `color()` | цвет для GUI |
| `build_prompt_block()` | блок для LLM |
| `describe()` | человеческое описание |
| `handle_mood_command(cmd)` | «как настроение», «не грусти», «успокойся» |

**Детекция из текста:**

| Регулярка | Состояние |
|---|---|
| `_RUDE` (тупой, дурак, идиот) | `annoyed` |
| `_TIRED` (устал, спать хочу) | `tired` |
| `_EXCITED` (ура, получилось, вау) | `excited` |
| `_PRAISE` (спасибо, молодец, круто) | `happy` |

**Приоритет:** `rude` > `tired` > `excited` > `praise`.

**Влияние:**

- **TTS** — `effective_rate()`: `excited` +10%, `tired` -10%.
- **GUI** — отдельная подпись настроения; рабочий индикатор показывает этап обработки.
- **LLM** — `build_prompt_block()` добавляется в system prompt.

**Decay** — фоновый поток в `main.py` раз в 60 сек вызывает `mood.decay()`.
Возврат к `neutral` через 5 минут.

**Подписки:** `mood.subscribe(cb)` → `cb(old_state, new_state)`.
GUI использует это для обновления подписи настроения.

---

## 🖥 UIA

**Файл:** `jarvis/uia.py`.

**Обёртка над `uiautomation`** (Windows UI Automation через COM).

**Два слоя.** Win32-слой (ctypes): `GetForegroundWindow`, `GetWindowTextW`,
`GetWindowThreadProcessId`, `EnumWindows` — `native_foreground_handle()`,
`native_window_title()`, `native_window_process()`, `native_windows()`.
UIA-слой остаётся для чтения дерева контролов (текст, кнопки, вкладки).

**Почему так.** `uia.GetForegroundControl()` спрашивает провайдера
фокусированного элемента, и на Electron-окне это ожидание измерено в
**61 секунду**; чтение `.Name` у всех окон верхнего уровня — столько же.
Каждая команда, которой нужно активное окно, платила эту секунду-минуту:
«какие вкладки открыты» занимала 2 минуты. Поэтому окно и его заголовок
берутся нативно (0.00–0.14 с), а UIA-контрол строится только там, где
нужно дерево — и только для Chromium-браузеров.

**Вкладки — только Chromium.** У Firefox адресная строка и панель вкладок
через UIA не читаются (61 с и пустой результат), поэтому
`find_browser_window()` для него возвращает `None`, `read_browser_url()` —
пустую строку, а `read_browser_tabs()` — хотя бы активную вкладку из
нативного заголовка окна. Это не потеря: раньше там тоже были пустые
ответы, только за минуту.

**Поиск браузера — по PID процесса**, а не по имени окна.
20+ известных процессов: `chrome.exe`, `msedge.exe`, `browser.exe`
(Яндекс), `opera.exe`, `brave.exe`, `vivaldi.exe`, `firefox.exe`,
`arc.exe`, `chromium.exe`, `librewolf.exe`, `waterfox.exe`, и др.
`_find_window_by_process()` возвращает `WindowRef` (HWND, PID, заголовок) —
без UIA-контрола.

**API:**

| Метод | Что делает |
|---|---|
| `list_windows()` | все видимые окна (для отладки) |
| `list_browsers()` | запущенные браузеры (по процессам) |
| `find_browser_window()` | найти окно любого браузера |
| `get_active_window()` | активное окно |
| `get_active_window_title()` | заголовок активного окна |
| `read_browser_tab_title()` | заголовок активной вкладки |
| `read_browser_tabs()` | список всех вкладок |
| `read_browser_url()` | URL адресной строки |
| `close_browser_tab(name)` | закрыть вкладку по имени (кнопка → средний клик → Ctrl+W, с проверкой списка вкладок) |
| `switch_browser_tab(name)` | переключиться на вкладку |
| `read_active_text(max_chars)` | текст активного окна |
| `click_button(name)` | нажать кнопку по имени |
| `click_menu_item(path)` | клик по меню («Файл > Сохранить») |
| `describe_active_window()` | описание активного окна |
| `describe_browsers()` | описание запущенных браузеров |
| `browser_process_names()` | единый список известных браузеров (21 имя процессов) |
| `tabs_unreadable()` | вкладки не читаются через UIA (Яндекс, группировка) |
| `close_browser_tab_with_fallback(name)` | закрыть вкладку, а если вкладки не читаются — Ctrl+W |
| `switch_browser_tab_with_fallback(name)` | то же для переключения |

**Команды голосом (`fast/uia.py`):**

| Фраза | Что делает |
|---|---|
| «Что открыто» | описание активного окна |
| «Прочитай окно» | текст активного окна |
| «Какой сайт открыт» | URL или заголовок |
| «Какая вкладка» | заголовок активной вкладки |
| «Какие вкладки» | список вкладок |
| «Закрой вкладку ютуб» | находит и закрывает (и проверяет: вкладок стало меньше) |
| «Закрой эту вкладку» | Ctrl+W, UIA не нужна |
| «Закрой вкладку» (без имени) | переспрос «Какую вкладку закрыть?» |
| «Переключись на вкладку эту» | «Эта вкладка уже открыта» |
| «Переключись на вкладку хабр» | активирует |
| «Нажми OK» | ищет кнопку |
| «Нажми на кнопку OK» | предлог «на» не ломает имя кнопки |
| «Нажми enter» | key_press |

**LLM-actions:** `uia_read_window`, `uia_read_url`, `uia_read_tab`,
`uia_list_tabs`, `uia_close_tab`, `uia_switch_tab`, `uia_click_button`,
`uia_active_window`, `uia_menu`.

**Особенности:**

- **Ctrl+W — только фолбэк** (`tabs_unreadable()`): если список вкладок
  читается, закрываем адресно — иначе Ctrl+W уедет в соседнюю вкладку с
  похожим именем.
- **Единый список браузеров** — `browser_process_names()` (`_BROWSER_PROCESSES`, 21
  имя): им пользуются и `uia.py`, и `actions.close_browser()` — своего списка
  имён больше никто не держит.
- **Chromium-браузеры** (Chrome, Edge, Яндекс) держат вкладки внутри
  `ToolBarControl 'Вкладки'` → `TabItemControl`.
  Ищем через `uiautomation.ToolBarControl(searchFromControl=..., Name="Вкладки")`.
- **URL** Яндекс.Браузер **не отдаёт** через UIA. Fallback — заголовок
  окна. В Chrome/Edge — работает.
- **Поиск по процессу** — работает даже если браузер не в фокусе.
- **`FindAll` не существует** у `WindowControl`. Использовать
  конструкторы `auto.EditControl(searchFromControl=...)` и
  `auto.ToolBarControl(searchFromControl=..., Name="Вкладки")`.

---

## ⚡ Реестр быстрых обработчиков

`IntentHandler._fast_handlers_cache` — **список `(имя, lambda)`**. Порядок = приоритет.

Источник порядка — `jarvis.registry.FastHandlerRegistry`: таблица
`_HANDLERS` в `fast/__init__.py` регистрирует записи с числовым
приоритетом (10, 20, 30…), `build_registry()` отдаёт их по возрастанию.
Дубликат ключа — ошибка, а не тихая замена; порядок зафиксирован тестом
`tests/test_fast_registry.py`.

Каждый: `(cmd: str) -> str | None`. Вернул строку — команда обработана. `None` — идём дальше.

> **Правило:** специфичные — **выше** общих.

Порядок (из `fast/__init__.py`):

| # | Имя | Обработчик |
|---|---|---|
| 1 | custom | `match_custom` |
| 2 | small_talk | `small_talk` |
| 3 | music | `music_fast` |
| 4 | screenshot | `screenshot_fast` |
| 5 | uia | `uia_fast` |
| 6 | open_profile | `open_profile_fast` |
| 7 | open | `open_fast` |
| 8 | voices | `voices_fast` |
| 9 | packs | `packs_fast` |
| 10 | timers | `timers_fast` |
| 11 | tasks | `tasks_fast` |
| 12 | persona | `persona_fast` |
| 13 | profile | `profile_fast` |
| 14 | history | `history_fast` |
| 15 | memory | `memory_fast` |
| 16 | system | `system_fast` |
| 17 | debug | `debug_fast` |
| 18 | correction | `correction_fast` |
| 19 | undo | `undo_fast` |
| 20 | weather_currency | `weather_currency_fast` |

- **Кэш:** список строится **один раз** в `__init__` (`_fast_handlers_cache`).
- **Исключения** в обработчике **логируются**, но **не роняют** команду.

---

## 📡 Шина событий

`jarvis/eventbus.py` — события о фактах, а не о тексте команд.

~~~~
COMMAND_START/END/ERROR, MEMORY_STORED, LOOP_GUARD_TRIGGERED, DOCTOR_RUN,
ASR_*, TTS_*, LISTEN_*  (последние — задел, публикаторов пока нет)
~~~~

- `publish()` только кладёт событие в **ограниченную очередь** (512) и не
  блокируется: публикация идёт из потока с `cmd_lock` и из потока звука.
- Разбирает события **один поток-диспетчер**. Исключение подписчика
  логируется, остальные подписчики продолжают работать.
- Переполнение очереди считается в `stats()["dropped"]` — молчаливой
  потери нет. `flush()` ждёт разбора, `close()` останавливает поток.
- В событии **нет пользовательского текста**: только длительности, режим,
  роль сообщения. Публикатор не падает, даже если шина сломана.

## 🩺 Сводка готовности

`python -m jarvis.doctor [--network] [--json]` — проверки из
`CheckRegistry`: python, venv, каталог пользователя, конфиг, профиль,
модели, пакеты, память, режим доступа, навыки, состояние шины, Ollama
(только с `--network`).

- отсутствие необязательного — `WARN`; `FAIL` даёт код возврата 1;
- секреты не печатаются (у конфига только число ключей);
- проверки ничего не меняют: чтение, `find_spec`, короткий HTTP.

---

## 🧾 Политика памяти фактов

`jarvis/memory_policy.py` — чистая логика записи фактов, без файлов.

- **Ключ** нормализуется: нижний регистр, ё→е, леммы слов, притяжательное
  слово в начале отбрасывается. `«мой Город!» → «город»`.
- **Категории:** человек, места, предпочтения, привычки, техника, прочее —
  по подсказкам в ключе и значении.
- **Дубли при записи:** синоним ключа пишется в существующий ключ; то же
  значение под другим ключом сливается в новый ключ (старый убирается),
  чтобы ответ «запомнил» был правдой. Уже известный факт не пишется на диск.
- **Старые дубли** схлопывает `learning.cleanup_facts()` — команда «почисти
  память фактов». Автоматически не запускается: молча менять данные
  пользователя нельзя.
- **Сводка:** «память фактов» (полная, по категориям), хвост ответа «какая
  память» (короткая), проверка `memory` в `doctor` (предупреждает о парах
  ключей).

Отбор фактов для промпта политикой **не** занимается: он остаётся в
`memory_context.select_memory`, где личные данные выдаются только под запрос.

---

## 🎯 Цели

`jarvis/goals.py` — словесный список задач пользователя в профиле
(ключ `goals`), `jarvis/intents/fast/goals.py` — голосовые фразы.

- **Почему отдельный ключ, а не `facts`:** факт — знание о человеке, цель —
  незавершённое действие с датой закрытия. Смешав их, «память фактов»
  начала бы пересказывать список дел, а отбор фактов для промпта тянул бы
  в LLM рабочие планы без запроса.
- **Формат:** `{"text", "created", "closed"}`. Закрытая цель остаётся в
  профиле (видно, сколько закрыто), удаление — отдельное действие.
- **Запись** атомарная: `profile.mutate("goals", …)`. Ошибка записи не
  выдаётся за успех. Одинаковые открытые цели не дублируются, лимит —
  `MAX_GOALS = 30`, длина текста — `MAX_TEXT = 200`.
- **Номер цели** — позиция в открытом списке: «2», «вторую», «последнюю».
  После закрытия номера сдвигаются — это словесный список, а не
  идентификаторы.
- **Голос:** «цель — …» / «добавь цель …» (запись), «какие цели» / «мои
  цели» / «что у меня в целях» (список), «закрой цель 2» /
  «цель 1 выполнена» (закрытие), «удали цель 2» (удаление). «Какая
  память» добавляет в конец «Цели: открыто N из M».
- **Место в реестре:** приоритет 105 — выше `tasks_fast` (110), иначе
  «добавь цель доделать отчёт» стало бы задачей списка. Глаголы
  «закрой»/«удали» перехватываются только при слове «цель» в фразе, так
  что «удали задачу X» по-прежнему уходит в задачи.
- **LLM-путь:** действия `add_goal`, `list_goals`, `close_goal`, `remove_goal`
  в `brain.ACTIONS` и `_DISPATCH` с примерами во всех трёх системных
  промптах. Ответы те же, что у голосовых фраз (общий `_add`/`goals_fast`).
- **`doctor`** в проверке `memory` добавляет «целей открыто N из M».

---

## 👤 Универсальный профиль (`set_profile` / `get_profile`)

**Раньше:** куча `re.match` под каждую фразу. **Костыли.**

**Сейчас:** LLM **сама разбирает**:

~~~~
«меня зовут Максим» → {"action": "set_profile", "key": "name", "value": "Максим"}
«какой город»       → {"action": "get_profile", "key": "default_city"}
~~~~

**Regex `_profile_fast`:** **тире обязательно** — `я\s*[-—]\s*Имя`.
Голое `я ` **не матчится** (иначе «я хочу спать» создаёт профиль).

**Обработчики:** `_do_set_profile` / `_do_get_profile` в `execute.py`.

**Нормализация ключей:** `_KEY_MAP` — `"имя" → "name"`, `"город" → "default_city"`,
`"city" → "default_city"`, `"мой город" → "default_city"`.

---

## 🎙 Распознавание: эскалация на второй движок (этап 3)

`jarvis/asr_router.py` — тонкий слой над движками, не замена `stt.py`.
`Transcript(text, quality, engine, latency)`; `CallableEngine` заворачивает
любой `fn(pcm, rate)`. `Router.run()`: основной движок → если `decision`
говорит «нечётко» или `matched=False`, то второй (Whisper) → `transcripts_agree`
→ при расхождении `disagreement` (повтор), иначе итоговый текст. `Budget`
(сколько эскалаций в минуту) и `Cache` (тот же текст не гоняем дважды)
экономят тяжёлый движок; отмена (`stop_event`) проверяется до и после вызова.

Включение — `asr_escalate_enabled` (по умолчанию **выключено**): тогда
`Jarvis._escalate_recognize` идёт через роутер, а Vosk остаётся wake-словом
и запасным движком. Без флага прежний путь не меняется.

## 🔊 Эхо и перебивание (этап 4)

- `jarvis/echo.py` — прежний native AEC (RenderTap как эталон).
- `jarvis/echo_loopback.py` — эталон из системы, когда звук идёт мимо нашего
  PCM: `probe_loopback()` проверяет WASAPI loopback в PortAudio, `ReferenceDelay`
  сдвигает эталон на задержку, `choose_reference()` выбирает local/loopback/none.
  На этой машине loopback недоступен — проба это фиксирует, а не притворяется.
- `jarvis/aec_backend.py` — `aec_backend = "native" | "webrtc"`; WebRTC только
  при установленном пакете, иначе native и причина в логе (`make_echo_path`).
- `jarvis/barge.py` — очерёдность разговора: `too_soon` (свой хвост сразу после
  начала речи), `quiet` (уровень без запаса), `short` (щелчок), `barge`.
  Флаг `barge_policy_enabled` по умолчанию **выключен**; хук в
  `Listener._process_barge`, микрофон во время речи не выключается.

## 🧩 Плагины (этап 6)

`jarvis/plugins.py` + `jarvis/intents/stages/plugins.py`:

- манифест `plugin.json` на папку: `name`, `version`, `entry`, `commands`
  (фразы → action), `capabilities` (только read-only `command`/`status`/
  `settings`), `timeout_sec`;
- код — отдельным процессом (`python -I`, без окна), таймаут и убийство;
  падение — ответ «плагин не ответил», ядро живо;
- настройки плагина — свой JSON рядом, не общий `config.json`;
- согласие: `plugins_enabled=false`, `plugins_allowed=[]`;
- команды — стадией после быстрых правил, до LLM; второго pipeline нет;
- магазина, денег и лицензирования нет.

## ⬆️ Обновления (`jarvis/updater.py`)

Проверка `https://api.github.com/repos/BobLoTiK/jarvis-fenix/releases/latest`,
сравнение версий по числовым частям, скачивание установщика и помощник установки.
Сеть — только по галочке `update_check_enabled` (один запрос за запуск) или по
кнопке; установка — только по кнопке.

- **Тип установки** определяется файлами: `.git` → исходники (обновление не
  ставится), `launcher.py` / `jarvis/__init__.py` / `.venv311` → обычная
  установка, только `Феникс.exe` → автономная Nuitka-сборка (её установщик
  требует UAC). Поэтому `installer_nuitka.iss` не должен содержать `launcher.py`
  и `*.py` из `jarvis/` — `build_nuitka_app.py` это и так запрещает.
- **Разбор ответа строгий:** только https и хосты GitHub (редирект проверяется на
  каждом шаге), только ожидаемые имена ассетов, ограниченный размер тела, тело
  релиза — только текст (`notes` обрезается).
- **Скачивание** — потоково в `%APPDATA%\Phoenix\updates\*.part`, сверка размера
  и SHA-256 (`SHA256SUMS.txt` релиза и/или `digest` из API), `os.replace` только
  после проверки. Без контрольной суммы файл не запускается вообще.
- **Установка** — помощник на PowerShell в `%APPDATA%\Phoenix\updates`
  (UTF-8 с BOM: PowerShell 5.1 иначе ломается на кириллице), значения через
  переменные окружения `PHOENIX_UPDATE_*`, запуск с `CREATE_NO_WINDOW` (не
  `DETACHED_PROCESS`: с ним `powershell.exe` молча завершается). Помощник ждёт
  выхода процесса и освобождения мьютексов `Local\JarvisPhoenixSingleInstance` и
  `Local\JarvisPhoenixLauncherSetup`, заново сверяет SHA-256, ставит
  `/VERYSILENT /SUPPRESSMSGBOXES /NOCANCEL /CLOSEAPPLICATIONS /NORESTART /SP-
  /DIR=<текущий каталог>`, сверяет `ProductVersion`, пишет `last_update.json` и
  запускает Феникс (`skipifsilent` в установщике не даёт перезапуска сам).
- **Порядок выхода:** GUI кладёт `("update_quit", None)` в очередь; обработчик
  делает `jarvis.shutdown()` и `gui.quit()` — тот же путь, что «Выход» в трее.
- **Честность:** SHA-256 из того же релиза не подпись автора; успех
  подтверждается версией файла, а при неудаче запускается прежняя версия и окно
  с причиной показывается после возврата приложения. Откат на предыдущую сборку
  не реализован.

## 🌐 Локальный стык API (`health` / `capabilities` / `turn`)

`jarvis/api_server.py` — договор об именах и формате с другими проектами, не
общее ядро. Сервер только на `127.0.0.1`, за флагом `api_enabled=False`,
порт `api_port` (8765). Токен — `secrets_store` (DPAPI, имя `api_token`);
Bearer сравнивается через `hmac.compare_digest`.

~~~~
GET  /v1/health        {"schema":1,"status":"ok","version":...}
GET  /v1/capabilities  {"capabilities":["health","capabilities","turn","pending"],...}
POST /v1/turn          {"session_id":"...","text":"..."}
     -> {"status":"ok"|"pending"|"error","pending":false|"question"|"password","text":...}
~~~~

- `session_id` обязателен: `handle()` помнит состояние между вызовами. Формат
  `[A-Za-z0-9._:-]{1,128}`; иначе 400.
- `pending` — статус, а не «выполнено». Пароль через API **не принимается**:
  ответ `{"status":"pending","pending":"password"}` без вызова ядра.
- Стрим-ответ собирается в текст тем же `safety.guard_stream` и завершается
  `finalize_stream(answer)` — как в голосовом пути, без второго pipeline.
- Ходы сериализуются одним lock'ом: параллельные запросы не ломают pending.
- Приватность: наружу уходит только ответ на присланный текст; профиль, история
  и память не отдаются. В лог — метод/путь/код, без текста и токена.
- `allow_reuse_address=False`: занятый порт — ошибка, иначе Windows разрешает
  второй bind на тот же порт.
- `jarvis/peer_client.py` — клиент к такому же стыку (`health`, `capabilities`,
  `ask`), ошибки — `PeerError` с кодом HTTP.
- GUI: карточка «Локальный API»; сервер поднимается из GUI (у ядра уже есть
  handler) на старте и по галочке, гасится в `Gui.stop()`.
- Тесты — `tests/test_api_server.py` (живой localhost, без моков транспорта).

## 🖼 GUI (Flet 1.0.3)

~~~~
Flet Main Thread
   ├── _Sidebar (слева): Главная / Диалог / Микрофон / Голос и звук / Персона / Настройки / Мои команды / Облако / Движки
   ├── Контент-область (кеш _tabs)
   ├── page.run_task(_process_queue)
   └── page.run_task(_mic_level_loop)

Jarvis Thread
   ├── listener.phrases() → _process(cmd) ← cmd_lock
   ├── handler.handle(cmd) → Reply
   └── say(reply) ← cmd_lock
~~~~

> **Связь:** `queue.Queue()` → `gui._queue`.
> **Важно:** Flet — **в главном потоке** (`gui.run_main()`), Jarvis — **в фоне**.

### Конструктор команд

`gui_commands.CommandBuilder` редактирует обычные custom_commands через
`command_builder`: схема, валидация, конфликт фраз, атомарная запись Config.
Редактор не вызывает executor даже для предпросмотра. Шестая вкладка использует
тот же `_tabs`, черновик переживает навигацию и смену темы; пароль не захватывается.
Подписчик handler обновляет custom при сохранении; паковые записи читаются отдельно,
не попадают в `_config_custom_original`. Новые фразы exact-only. Typed power actions
исполняются через прежние password/custom/execute_steps, с preflight до первого шага.
Новый знак птицы и набор SVG/PNG — пакетные ресурсы; в Flet передаются байтами,
поэтому не требуют HTTP/CDN, cwd или новых runtime-зависимостей.

### Вкладки «Облако» и «Движки»

`gui_cloud.CloudScreen` (индекс 7) держит собственный черновик `cloud_*` и
пишет его одним сохранением через `config.update(expected_values=...)`: общий
черновик с «Настройками» разъезжался бы. Ключ в черновик не попадает — только
в `secrets_store` (DPAPI); проверка ключа идёт отдельным потоком и возвращает
результат событием `cloud_probe` в существующую очередь GUI.

`engines.EngineInfo` — чистый каталог движков: статус по файлам и пакетам,
активность по конфигу, установка с колбэком прогресса. `gui_engines.EnginesScreen`
(индекс 8) только рисует его: построение экрана ничего не качает, Ollama
опрашивается фоном (`engines_status`, loopback `/api/tags`, таймаут 2 с),
установка — по кнопке в отдельном потоке, прогресс и завершение приходят
событиями `engines_progress` / `engines_done`. Пока установка идёт, экран не
пересобирается, чтобы не потерять прогресс.

### Главная: состояния, ввод и история

Нативный `_Sidebar` хранит выбранный индекс; кнопки и переходы из трея
используют те же `_tabs`. Палитра разделяет функциональный синий и медный
бренд. Карточки сценариев — штатные Flet Button: только заполнение поля,
без вызова handler. Панель ввода и селекторы закреплены под прокручиваемой
историей. Тег модели берётся из Config без сетевого запроса/статуса online.

FenixGUI хранит модель отображаемых сообщений `_messages`; это не постоянная
память профиля. Пересборка темы создаёт новые контролы с актуальной палитрой,
сохраняя запись текущего стрима и обычный черновик, но не парольный ввод.
Состояния: idle, listening, recognizing, thinking, speaking, awaiting,
password, error. Awaiting/password выводятся из существующего handler pending.

GUI-worker защищён отдельным non-blocking `_command_lock`: повторные клики
не накапливают запросы. `cmd_lock` по-прежнему защищает ядро от конкуренции
GUI и голоса. Состояния/сообщения/ошибки worker передаются через очередь;
сырое исключение с потенциальным паролем не попадает в GUI-ошибку.
Стоп — только `speaker.stop()`, не отмена handler/HTTP/действий ОС.
Прямые импорты и worker проверяются `tests/test_gui_chat.py`; это не desktop E2E.

### Пипетка, тосты и подсказки

`jarvis/gui_pipette.py`: `pipette_window_spec()` — пилюля 136×56 (клиент Flet не
даёт окну стать уже ~136 px), `apply_window_spec()` применяет свойства в
безопасном порядке «max/min → size → флаги», `saved_window_spec()` и
`restore_window_spec()` возвращают геометрию. `FenixGUI.set_pipette_mode()`
меняет свойства того же окна и `_root.content` на `Pipette`; клик по пилюле
возвращает рельс и прежний размер. При возврате пределы сначала расширяются
большими числами: `max_width=None` клиент не применяет как «снять предел».

`jarvis/gui_toast.py` — стек тостов (до трёх, 320 px, снизу по центру, отступ
84 px от низа, чтобы не наезжать на статус-бар). `FenixGUI.toast()` и
`_show_status()` идут через него; без окна остаётся SnackBar.

Подсказки первого запуска — `HomeScreen._build_hints()` (три строки и
«Понятно»), состояние в `ui_home_hints_seen`; свитч в «Настройках → Внешний вид»
зовёт `FenixGUI.set_home_hints()`.

### Диалог: дни, «печатает…», повтор

`jarvis/gui_dialog.py` держит чистые помощники: `day_label` сравнивает дату
записи с сегодня/вчера и иначе печатает «8 ноября», `needs_separator` решает,
нужна ли линия между сообщениями, `next_day` даёт ISO-дату для новой записи.
Записи `_messages` теперь содержат `date` (в памяти; история не сохраняется на
диск), поэтому `_history_controls` строит список «разделитель + сообщение», а
`_apply_message` дописывает разделитель только при смене дня.

Плашка «Феникс печатает…» — `_typing` в `_apply_state`: пока состояние
`thinking`/`recognizing` и поток ещё не начался (`_stream_bubble is None`),
контрол висит в конце истории; `_sync_typing` удаляет его при первом куске
потока, возврате в `idle` или ошибке. «Повторить» у сообщения пользователя
кладёт текст в поле ввода и планирует фокус через `page.run_task`, без отправки.

### Палитра команд и фокус-режим

`jarvis/gui_palette.py` — оверлей `Ctrl+K`, без второй навигации: команды
палитры вызывают существующие методы `FenixGUI` (`_select_tab`,
`_on_mic_toggle`, `set_vertical_mode`, `set_focus_mode`, `_on_theme_change`,
`_palette_stop_speech`). `default_commands()` собирает 9 вкладок из
`NAV_ITEMS`/`NAV_ORDER`, 4 действия и 2 темы; `filter_commands()` ранжирует
начало названия выше вхождения, группу — как запасной вариант (лимит 6).
`CommandPalette` — Stack с подложкой и карточкой 520 px, список строк
пересобирается на каждый ввод; Enter выполняет первую строку, Esc и клик по
подложке закрывают, оверлей живёт в `page.overlay` и удаляется при закрытии.

Клавиши ловит `FenixGUI._handle_shortcut` (вызывается первым из
`_on_home_key`): `Ctrl+K` — палитра, `Ctrl+Shift+F` — фокус-режим, `Esc` —
закрыть палитру. `set_focus_mode` скрывает рельс (`_rail.visible`) и шапку со
статус-баром Главной (`HomeScreen.set_focus`), вертикальная полоса при этом не
трогается. Тесты — `tests/test_gui_palette.py` (10), живой прогон — в CHANGELOG.

### Дизайн-токены и раскладка Главной

`jarvis/gui_tokens.py` — короткий общий набор: `SPACE` (4/8/12/16/24/32),
`RADIUS` (8/12/18/pill), `TYPE` (display 30 / title 21 / subtitle 15 / body 14 /
label 13 / caption 11), `text(role, ...)`, поверхности `card`/`pill`, `shadow`
двух уровней и измеримый контраст `contrast(a, b)` по WCAG 2.1. Числа больше не
пишутся по месту: новый экран берёт роли, а не «11 px на глаз».

Главная собрана теми же ролями: шапка — приветствие по местному часу
(`greeting`, границы 5/12/17/23) и строка «дата · время»; «Полоса» — единственный
брендовый акцент шапки (заливка `.10` и рамка `.35` бренда), «Виджеты» остаются
тихими. Под аурой — статус-пилюля с точкой состояния, внизу — статус-бар из
чипов: микрофон (`listening_enabled`), локальный API и порт, модель и версия.
Значения читаются из существующего Config/ядра, без сетевых запросов.
`refresh_clock` обновляет часы, дату и приветствие одним тиком в секунду.

Тесты: `tests/test_gui_tokens.py` (шкала, роли, поверхности, контраст обеих
палитр), `tests/test_gui_home.py` (приветствие по часам и внутри тика,
статус-бар по Config, четыре кнопки, «Полоса» последняя).

### Вертикальный режим: полоса у края экрана

`jarvis/gui_vertical.py` + карточка «Полоса на краю экрана» в «Настройках».
Режим меняет **содержимое корня страницы** (`_root.content`: `_rail_row` ↔
`VerticalBar`), а не окно и не `ft.run`: история, `_messages`, черновик и
pending-состояние остаются теми же объектами. Настройки:
`ui_vertical_enabled` (False), `ui_vertical_width` (240, границы 220–320),
`ui_vertical_panel` (`log` | `notes` | `plan`), `ui_vertical_pinned` (False),
`ui_vertical_autohide_ms` (900).

- Состояние рисует та же `PhoenixAura` (параметры `size`, `foreground`), поэтому
  второго аниматора и второго источника состояния нет. `solar_shapes` получила
  `center`/`scale`: на Главной по-прежнему 300 px, в полосе 140 px.
- Окно: без рамки, `always_on_top`, `shadow=True` (системная тень вокруг окна),
  высота — рабочая область (`SPI_GETWORKAREA` через ctypes, без новых
  зависимостей). Без рабочей области (не Windows/сбой) высоту и позицию не
  выдумываем.
- **Геометрия применяется повторно после первого `update`** (`_show_window_now`):
  клиент Flet задаёт размер окна при подключении и затирает значения, выставленные
  до handshake. Проверено скрытым прогоном: без повторного применения окно
  открывалось 1280 px с `always_on_top=False`. Тот же эффект у включения режима
  на уже показанном окне (на живом прогоне ширина осталась 900 px), поэтому
  `set_vertical_mode` дополнительно планирует `_reapply_vertical_geometry_later`
  (0.2 и 0.9 с, пока режим включён).
- Переход в режим есть и на Главной: `HomeScreen.vertical_btn` → `_open_vertical`
  → тот же `FenixGUI.set_vertical_mode(True)`; отдельного пути в полосу нет.
- **Шторка.** `curtain_geometry()` считает две позиции окна: `shown`
  (`right - width`) и `hidden` (`right - TAB_WIDTH`), `slide_frames()` — кадры
  анимации с точным последним кадром, `Curtain` — состояние (закреплена, курсор
  внутри, открыта). Само окно двигает `FenixGUI._vertical_move()`: кадры
  проигрываются задачей `page.run_task` с `asyncio.sleep`, поколение
  (`_curtain_gen`) отменяет устаревшую анимацию. `_vertical_hover()` открывает по
  входу курсора и планирует скрытие по уходу (`_schedule_hide` →
  `_vertical_hide_if_idle`), `set_vertical_pinned()` пишет `ui_vertical_pinned` и
  держит полосу открытой. Без рабочей области шторка ничего не двигает.
- Ручка (18 px) — отдельная кнопка-полоса: фиксированная ширина, риска и шеврон,
  `on_hover` подсвечивает её и передаёт вход/уход в GUI, `on_click` переключает
  шторку. Ручка **не** `expand`: иначе она делила ширину с карточкой (найдено
  живым прогоном: карточка выходила 165 px вместо 236).
- **Ручка 2.0.** Три зоны: бейдж непрочитанного сверху, по центру
  риска/уровень/шеврон, точки панелей снизу. Уровень (`set_level`) — колонка
  2…44 px по уже посчитанному `listener.current_rms`, тикает
  `_vertical_level_loop` (200 мс) только пока режим включён; второго захвата и
  потока нет. Непрочитанное (`set_unread`) копит `_vertical_mark_unread` на
  ответах ассистента, пока `Curtain.open` ложно, и снимается наведением или
  открытием. Клик по точке панели вызывает `set_vertical_panel` и метит время в
  `_dot_touch`, чтобы тот же клик не переключил шторку (`_on_tab_click` сверяет
  окно 0.35 с).
- `ui_vertical_never_hide` (False) — «не прятать»: `Curtain.set_never_hide` и
  `wants_autohide` учитывают флаг наравне с булавкой; переключается «глазом» в
  подвале полосы и свитчем в «Настройках», пишется только при успехе записи.
- Оформление: карточка с градиентом, скругление левых углов 16 px, рамка и
  `BoxShadow`; переключатель панелей — три пилюли с `expand` (без расчёта
  ширины от `ui_vertical_width`, чтобы раскладка не зависела от DPI), активная —
  в цвете бренда.
- Позиция `gui_x`/`gui_y` в режиме полосы не пишется (перетаскивание полосы не
  должно испортить место обычного окна), при выходе — восстанавливается.
- Заметки и план — `%APPDATA%\Phoenix\vertical_notes.txt` / `vertical_plan.txt`,
  атомарная запись через `paths.user_dir()`; ошибка записи не считается успехом.
- Тесты — `tests/test_gui_vertical.py` (107); проверяются чистые функции,
  геометрия шторки, кадры, `Curtain` (закрепление/автоскрытие/«не прятать»),
  уровень, бейдж и точки панелей, оформление полосы на фейковом GUI и
  переключение режима без окна (desktop E2E — отдельный прогон, см. CHANGELOG:
  живой прогон с показом окна выполнялся вручную).

### Режим запуска

~~~~json
"launch_mode": "gui"
~~~~

| Значение | Что делает |
|---|---|
| `"gui"` | окно видимо (по умолчанию) |
| `"tray"` | окно скрыто, в трее иконка (daemon-поток); «Выход» в меню закрывает Феникса |

### Трей

> **`jarvis/tray.py::start_tray()`** поднимает иконку **до** `ft.run()` в
> daemon-потоке: свой message loop pystray живёт отдельно от главного потока
> Flet. Нет pystray/PIL — нет трея, в логе warning, Феникс работает.
> `gui.set_tray_active()` выставляет `prevent_close` заранее, в GUI есть тумблер
> «Трей». Меню: показать и скрыть окно, выход. Тесты — `tests/test_tray.py`.
> Отдельно-процессная схема (`tray_runner.py`) не понадобилась.

### Темы GUI

~~~~
PALETTES = { "dark": {...}, "light": {...} }
_apply_palette(name)
_detect_system_theme() — HKCU\...\AppsUseLightTheme
_mic_level_loop → раз в 5 сек проверяет тему Windows
_rebuild_ui_for_theme → сохраняет историю чата
~~~~

### Подписки GUI

- `profile.subscribe(self._on_profile_switch)` — пересборка UI при смене профиля.
- `mood.subscribe(self._on_mood_change)` — подпись настроения отдельно от рабочего статуса.

### Вкладка «Микрофон»

- `Listener.current_rms` — RMS.
- `Listener.peak` — пик за сессию.
- `Listener.utterances` — распознано.
- `_on_mic_test` — **через очередь** (`set_mic_test_result`).
- `mic_watchdog` → `("open_mic_tab", None)`.

### Салют (праздничный)

- `gui.launch_fireworks(duration)` — кладёт в очередь.
- `_launch_fireworks_async(duration)` — анимация через **Stack + Container**
  (не Canvas — API капризный).
- `n_bursts` зависит от длительности.

### Иконка окна

`jarvis/icon.ico` → `page.window.icon`.

---

## 👥 Мультипрофиль

~~~~
%APPDATA%\Phoenix\profiles\
├── <user1>\
│   ├── profile.json    ← name, default_city, facts, tts_voice, persona, mood
│   └── dialog.json
└── <user2>\
~~~~

- Активный профиль — по имени Windows-юзера.
- `profile.switch(name)` — один `RLock`.
- `profile.subscribe(callback)` — подписка (old_name, new_name).
- Миграция из старого `user_profile.json`.

---

## ⚙️ Поток конфига

~~~~
%APPDATA%\Phoenix\config.json → Config.__init__ → config_manager.load()
   ↓
Config._data (в памяти) — источник истины
   ↓
config.get("key") / config.set("key", value)
   ├── config_manager.save() — атомарно
   │   ├── OK → оповещение подписчиков
   │   └── FAIL → откат в памяти (Config.set/update)
   └── ...
~~~~

**Подписки:**

| Метод | Что делает |
|---|---|
| `Config.subscribe(callback)` | добавить |
| `Config.unsubscribe(callback)` | удалить |

**Кто подписан:**

- `main.py` → `_on_config_change` (tts_voice, voice_rate, mode, barge_enabled).
- `handler.py` → `_on_config_change` (memory_max, llm_context_messages).
- `brain.py` → `_on_config_change` (llm_model, ollama_url; плюс ключи облака —
  смена провайдера/модели/адреса пересобирает облачный клиент на лету).

---

## 🌤 Погода и курс валют

~~~~
weather.py
   ├── _CACHE: dict — (key, timestamp, data)
   ├── _CACHE_LOCK: threading.Lock
   ├── _config — ссылка на Config (set_config)
   ├── _current_ttl() — читает weather_cache_ttl_sec каждый раз
   ├── _cached(key, fetcher) — TTL применяется на каждый вызов
   └── _http_get_json — User-Agent из __version__
~~~~

**TTL:** 600 сек (10 мин) по умолчанию.

**Источники:** `open-meteo.com` (погода), `cbr-xml-daily.ru` (курс ЦБ).

---

## 📂 Открытие файлов в редакторе

~~~~
actions.open_in_editor(path, prefer="auto")
   ├── "notepad++" → _find_notepadpp()
   ├── "vscode"    → _find_vscode()
   ├── "system"    → os.startfile()
   └── "auto"      → [_find_notepadpp, _find_vscode] → os.startfile()
~~~~

**Активация окна** — `_activate_window_hard(title_part)`:

- `win32gui.EnumWindows`
- `AttachThreadInput` (обход блокировки `SetForegroundWindow`)
- `SetForegroundWindow` + `BringWindowToTop`

---

## 📦 Пак-команды с аргументами

~~~~
actions.spec_from_string(s)
   ├── open_app: → ...
   ├── http(s):// → url
   ├── steam:// → uri
   ├── browser/браузер → browser
   ├── _looks_like_cmd(s) → ("cmd", shlex.split(s, posix=False))
   │   (для "shutdown /s /t 10", "cmd /k ipconfig", "rundll32.exe ...")
   ├── .bat/.cmd → path
   └── os.path.exists(s) → path
~~~~

- **`_CMD_VERBS`** — известные системные команды (`shutdown`, `cmd`, `rundll32`, ...).
- **Zip Slip защита** — при распаковке Vosk: `resolved.is_relative_to(base)`.

---

## 🚀 Лаунчер (`Феникс.exe`)

`launcher.py` → `Феникс.exe` (PyInstaller). При запуске:

~~~~
1. Ищет Python 3.11.
2. Нет → вопрос в едином окне подготовки: [Продолжить] [Не сейчас].
3. Проверяет .venv311. Нет → создаёт.
4. Проверяет fingerprint requirements и native Flet 1.0.3–1.0.x. Изменились → pip install после согласия.
   Диагностика возможностей — на машине пользователя, с кэшем в USER_DIR.
5. Проверяет Vosk-модель в C:\ProgramData\Phoenix\models.
6. Проверяет Ollama.
7. Запускает .venv311\Scripts\pythonw.exe -m jarvis.
~~~~

- **Подготовка** — `launcher_ui.py`, Tk в EXE, очередь между UI и worker. MessageBox — аварийный fallback; активная отмена установки не добавлена. См. docs/BOOTSTRAP_WINDOW_UPDATE.md.
- **Логи** — `logs/launcher.log`.
- **Мьютекс** — `Local\JarvisPhoenixSingleInstance` (без админа).
- **Zip Slip защита** при распаковке Vosk.

---

## 🧩 Ключевые объекты

| Объект | Модуль | Роль |
|---|---|---|
| `Config` | `config.py` | Конфиг в памяти + подписки |
| `IntentHandler` | `intents/handler.py` | Оркестрация pipeline |
| `Brain` | `brain.py` | LLM: `parse()` / `chat_stream()` / `onboarding_chat()` |
| `Speaker` | `tts.py` | Синтез, per-call token |
| `Listener` | `stt.py` | Vosk, ring buffer |
| `WhisperTranscriber` | `stt.py` | Расшифровка |
| `Jarvis` | `main.py` | Связка, wake, `cmd_lock` |
| `FenixGUI` | `gui.py` | Flet GUI, fireworks |
| `Reply` | `reply.py` | `text` \| `stream` |
| `history` | `history.py` | Стек отмены |
| `celebrations` | `celebrations.py` | Поздравление с ДР (из config) |
| `persona` | `persona.py` | Персона, стиль, промпт-блок |
| `mood` | `mood.py` | Эмоциональное состояние |
| `prosody` | `prosody.py` | Эмоции из голоса (RMS + pitch + ZCR) |
| `VAD` | `vad.py` | Silero VAD ONNX + `SpeechHangover` |
| `uia` | `uia.py` | UI Automation |
| `DialogObserver` | `observer.py` | Фоновое извлечение фактов |
| `fact_gate` | `fact_gate.py` | Гейт фактов: инъекции и секреты не попадают в память |
| `taint` | `taint.py` | Метки данных и политика стоков (секрет не уходит) |
| `boundary` | `boundary.py` | Шлюз на выходе: redact/warn/block, fail-closed |
| `background` | `background.py` | Фоновые задачи: id, вывод, ожидание, отмена |
| `access` | `access.py` | Режимы доступа: обычный/гостевой, явный отказ |
| `skills` | `skills.py` | Навыки: манифест, права, постепенное раскрытие |
| `first_run` | `jarvis/first_run.py` | greeting, `is_first_run`, `mark_done` |
| `PROJECT.md` | `PROJECT.md` (корень) | источник правды: инварианты, правила, история ошибок |

---

## 💾 Файлы данных

| Файл | Где |
|---|---|
| `config.json` | `%APPDATA%\Phoenix\` |
| `profiles/<user>/profile.json` | `%APPDATA%\Phoenix\` |
| `profiles/<user>/dialog.json` | `%APPDATA%\Phoenix\` |
| `timers.json` / `tasks.json` | `%APPDATA%\Phoenix\` |
| `models/vosk-model-small-ru-0.22/` | `C:\ProgramData\Phoenix\` |
| `whisper-cache/` | `C:\ProgramData\Phoenix\` |
| `logs/` | `%APPDATA%\Phoenix\` |
| `system_caps.json` | `%APPDATA%\Phoenix\` (локальная диагностика пользователя) |

---

## 🌐 Внешние зависимости

| Сервис | URL | Зачем |
|---|---|---|
| Ollama | `http://127.0.0.1:11434` | LLM |
| open-meteo.com | `geocoding-api.open-meteo.com` | Геокодинг |
| open-meteo.com | `api.open-meteo.com` | Погода |
| cbr-xml-daily.ru | `www.cbr-xml-daily.ru` | Курс ЦБ |
| HuggingFace | `rhasspy/piper-voices` | Голоса Piper |
| torch.hub (GitHub) | `snakers4/silero-models` | Silero TTS (v5_5) |
| GitHub | `snakers4/silero-vad` | Silero VAD ONNX |
| HuggingFace | `deepdml/faster-whisper-large-v3-turbo-ct2` | Whisper |
| alphacephei.com | `vosk-model-small-ru-0.22` | Vosk |
| python.org | `python-3.11.9-amd64.exe` | Установщик Python |

**Облачные (в планах):** Groq, Edge TTS.

---

## 🧪 Тесты

| Файл | Что тестирует |
|---|---|
| `tests/test_intents.py` | 34 сценария без LLM/сети (всего 41) |
| `tests/stress_intents.py` | Стресс-тест: 102 ситуации (интенты + мусор + враждебный ввод) |
| `tests/test_config_manager.py` | параллельная запись |
| `tests/test_weather.py` | погода/курс с моками |
| `tests/test_caps.py` | структура `system_caps.json` |
| `tests/test_mood.py` | Mood: состояние, детекция, decay, влияние (29 тестов) |
| `tests/test_uia.py` | UIA: логика обёртки с моками, сопоставление имён, закрытие вкладки, единый список браузеров, «нет библиотеки» (49 тестов) |
| `tests/test_uia_fast.py` | UIA-команды: отказ без библиотеки, Ctrl+W-фолбэк, формы записи фраз (17 тестов) |

Полный набор — `tests/`; фактический результат зависит от платформы и зависимостей.
`tests/test_nonverbal.py` проверяет политику, PCM, cooldown, остановку, eligibility,
источники и установщик без реального звука. Новые языковые/ASR/память-регрессии —
`test_numeric_language.py`, `test_recognition_quality.py`, `test_memory_scope.py`,
`test_brain_rag.py`, `test_audit_regressions.py`.

**CI:** `check_syntax.py` → `snapshot.py --check` → pytest → 41 интент-сценарий
(34 без LLM/сети) → 102 стресс-сценария. `requirements-ci.txt` содержит Flet,
numpy, num2words и pymorphy3, без весов ASR/TTS и Windows-аудиозависимостей.
Ручные проверки — в `tests/manual/`; актуальные результаты/ограничения в tests/README.

---

## 🏗 Инфраструктура

### `.venv311`

**Python 3.11** в отдельном venv — обход падения Vosk на 3.13/3.14.

### Git

**`.gitignore`:**

~~~~
.venv311/     config.json     profiles/     logs/
system_caps.json     models/     voices/
dist/     build/     timers.json     tasks.json
*.bak*
jarvis/intents_old.py
~~~~

**`SNAPSHOT.md`** — генерируется `snapshot.py`. Исключает `.venv311`,
`profiles/`, `system_caps.json`, `*.bak*`.

### `commit.bat`

Активирует `.venv311` → `snapshot.py` → `git add .` → `commit` → `push`.

---

## 📦 Сборка и установка

### `scripts/make_icon.py`

Генерирует `jarvis/icon.ico` (16/24/32/48/64/128/256). Синий круг с «J».

### `scripts/make_installer_images.py`

Генерирует BMP для Inno Setup из `jarvis/icon.ico`:

| Файл | Размер | Назначение |
|---|---|---|
| `installer_banner.bmp` | 164×314 | вертикальный баннер |
| `installer_small.bmp` | 55×55 | маленькая иконка вверху справа |

### `scripts/build_exe.py`

Собирает `launcher.py` → `dist/Феникс.exe` (~9 МБ) + копия в корень.

### `installer.iss`

Inno Setup 6.7 → `Феникс_Setup.exe`. Ставит в `C:\ProgramData\Phoenix`.
Ярлыки, автозапуск, деинсталлятор.

**Ключевые директивы:**

| Директива | Значение |
|---|---|
| `WizardStyle` | `modern` — современный вид |
| `WizardImageFile` | `installer_banner.bmp` — баннер |
| `WizardSmallImageFile` | `installer_small.bmp` — иконка |
| `PrivilegesRequired` | `lowest` — не требует админа |
| `ArchitecturesInstallIn64BitMode` | `x64compatible` |
| `Excludes` | `__pycache__,*.pyc` — мусор не тащится |

> **`DarkMode=1`** — **не поддерживается** в Inno Setup 6.7.3.

### `create_shortcut.bat`

Создаёт ярлык на рабочем столе для `Феникс.exe`.

---

## ⚠️ Что важно помнить при доработке

### Код

1. **Не читай `config.json` напрямую** — `config.get()`.
2. **Не пиши в `config.json` напрямую** — `Config.set()` или `config_manager.save()`.
3. **Не плоди глобальное состояние** — кроме `Config._GLOBAL`.
4. **Нормализация (города, валюты, паков) — задача LLM.**
5. **Логи в `actions.log`** — главный инструмент отладки.
6. **`check_all.bat`** — первое, что запускаешь после правок (4 шага, компактный итог).
7. **`normalize(cmd)` в `IntentHandler.handle()`** — единая точка.
8. **Per-call stop-token в `tts.py`.**
9. **`ft.Button`** вместо `ElevatedButton`/`TextButton`.
10. **`ft.BoxShadow`** — без `blur_style`.
11. **Реестр `fast/__init__.py`** — новые правила **туда**.
12. **`open_profile` — выше `open`.**
13. **`set_profile` / `get_profile`** — через LLM.
14. **Активация окон — `win32gui` + `AttachThreadInput`.**
15. **`paths.py`** — единственное место для путей.
16. **Модели Vosk/Whisper — ВСЕГДА в `PROGRAM_DIR` (ASCII).**
17. **`HF_HOME` для Whisper — временно.**
18. **Vosk API — только из listener-потока.**
19. **Pack-команды с аргументами — `_looks_like_cmd` + `shlex`.**
20. **Атомарная запись везде — `mkstemp` + `os.replace`.**
21. **Zip Slip защита при распаковке.**
22. **`cmd_lock` в Jarvis — сериализация голос↔GUI.**
23. **`Local\` мьютекс — без админа.**
24. **Онбординг — через LLM.** `stages/onboarding.py` + `brain.onboarding_chat()`.
25. **Observer — фоновое извлечение фактов.** `observer.observe()` не блокирует.
26. **Персона — в system prompt.** `persona.build_prompt_block()` → `_system_with_context()`.
27. **Mood — в system prompt и TTS.** `mood.build_prompt_block()` + `mood.effective_rate()`.
28. **Праздничные триггеры — в `config.json`.** `enabled: false` по умолчанию.
29. **UIA — поиск браузера по PID процесса**, не по имени окна.
30. **`FindAll` не существует** у `WindowControl`. Используй `auto.EditControl(searchFromControl=...)` и `auto.ToolBarControl(searchFromControl=..., Name="Вкладки")`.
31. **`_COMPOUND_VERBS` — единый `COMMAND_VERBS`** в `intents/verbs.py`.
32. **Пакет `intents/`** — новые правила в `fast/`, стадии в `stages/`.
33. **Правки только в VS Code.** Терминал портит кодировку и BOM.
34. **UTF-8 без BOM.** `files.encoding: utf8`, `files.autoGuessEncoding: false`.
35. **Ctrl+W — фолбэк, а не первый ход.** Жать только когда список вкладок
    не читается (`tabs_unreadable()`): при читаемом списке Ctrl+W закрывает
    соседнюю вкладку с похожим именем.

### GUI

1. **GUI Flet — только в главном потоке.** Jarvis — в фоне.
2. **Связь GUI ↔ Jarvis — через `queue.Queue()`.**
3. **`PALETTES` в `gui.py`** — две темы.
4. **`weather_cache_ttl_sec`** — настраиваемый TTL.
5. **Личные данные — только в `config.json`, `profiles/`, `system_caps.json`.**
6. **Python 3.11** — только `.venv311`.
7. **`snapshot.py`** — исключать `.venv311`, `profiles/`, `system_caps.json`, `*.bak*`.

### GUI: диагностика входа и проба голоса

`gui_audio.SoundSettings` строит «Микрофон»/«Голос и звук» и хранит состояние
проверок между пересборками темы. FenixGUI остаётся владельцем страницы и очереди.
Фоновые проверки отправляют `sound_result`; только обработчик GUI меняет контролы.
Уровень берётся из существующего Listener.current_rms + level_updated_at (monotonic),
без второго аудиопотока. Прослушивание: фиксированный Reply → Jarvis.say → Speaker;
nonblocking GUI/core command locks, _say_lock ядра и обычный stop/barge-in сохранены.
Диагностика не вызывает handler/LLM, не добавляет сообщения или факты в память.


### Актуальная поставка

Установщик копирует только curated `build/release-payload`; runtime-лаунчер и Inno используют оба mutex. Подробности и Windows acceptance: [docs/INSTALLER_UPDATE.md](docs/INSTALLER_UPDATE.md). Оптимизация потокового TTS остаётся отдельной задачей; этот аудит её не реализует.
