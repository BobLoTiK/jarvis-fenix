"""LLM-фолбэк: локальная нейронка (Ollama) разбирает команду в структурный интент.

Три уровня промпта:
    small  — для 0.5b–3b: длинный, с примерами и запретами.
    medium — для 7b–9b: средний.
    large  — для 14b+: короткий, без рамок, больше свободы.

Уровень выбирается автоматически по имени модели или вручную (prompt_level).
Плюс — отбор необходимых текущему запросу фактов из learning.py.
"""

import json
import logging
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request

from jarvis import access, learning
from jarvis.text_utils import strip_cjk, strip_cjk_chunk

log = logging.getLogger("jarvis.brain")


def describe_llm_failure(error, model: str = "") -> str:
    """Короткое человеческое объяснение сбоя LLM — для озвучки и журнала.

    Пользователь должен понять, что чинить: сервер не запущен, модель не
    скачана, провайдер тормозит или ответ пустой. Тот же текст пишется в
    `Brain.failure_hint`, чтобы стадия llm могла его озвучить.
    """
    model_part = model or "модель"
    if isinstance(error, urllib.error.HTTPError):
        if error.code == 404:
            return (f"Модели {model_part} нет в Ollama. "
                    "Скачай её или выбери другую в Настройках → LLM.")
        if error.code in (500, 502, 503, 504):
            return "Ollama отвечает ошибкой сервера. Попробуй ещё раз или выбери другую модель."
        return f"Ollama вернула ошибку HTTP {error.code}."
    if isinstance(error, urllib.error.URLError):
        reason = getattr(error, "reason", None)
        if isinstance(reason, (ConnectionRefusedError, FileNotFoundError)):
            return "Ollama не запущена. Запусти `ollama serve` или переключись в режим команд."
        if isinstance(reason, (socket.timeout, TimeoutError)):
            return "Ollama не ответила вовремя — сервер занят или завис."
        return "Нет связи с Ollama: проверь адрес и что сервер запущен."
    if isinstance(error, (socket.timeout, TimeoutError)):
        return f"{model_part} не ответила вовремя. Попробуй короче вопрос или другую модель."
    if isinstance(error, json.JSONDecodeError):
        return "Модель вернула не JSON — попробуй переформулировать."
    return f"LLM не ответила ({type(error).__name__}). Попробуй ещё раз."


# =================================================================
# Промпт: SMALL — для 0.5b, 1.5b, 3b, gemma2:2b
# =================================================================

SYSTEM_SMALL = """Ты — Феникс, локальный голосовой ассистент на Windows. Отвечай ТОЛЬКО JSON.

Поля: action; target; query; engine; reply; text; mode; name; voice; percent; seconds; time; task; folder; day; minimized; key; value.

=== ДЕЙСТВИЯ ===
open_app (открыть приложение/игру; target; minimized=true)
close_app (закрыть; target)
open_site (открыть сайт; target)
search (поиск; query; engine: google|youtube|wiki)
screenshot
open_file
open_folder (target)
list_folder (target)
create_file (target; folder)
type_text (text)
hotkey (keys: ["ctrl", "s"])
media_key (key)
play_pause
next_track
prev_track
volume_up
volume_down
mute
set_volume (percent 0-100)
get_volume
set_brightness (percent 0-100)
get_brightness
switch_layout
set_layout_ru
set_layout_en
get_layout
minimize_all
minimize_window (target)
maximize_window (target)
activate_window (target)
minimize_active
maximize_active
switch_window
set_mode (mode: commands|llm|combo)
load_pack (name: games|apps|sites|work|system)
unload_pack (name)
list_packs
change_voice (voice: ruslan|dmitri|irina|denis|aidar|baya|kseniya|xenia|eugene)
list_voices
set_timer (text; seconds ИЛИ time)
list_timers
cancel_timers
add_task (text)
list_tasks
done_task (task)
remove_task (task)
clear_tasks
open_config
open_log
open_profile (открыть profile.json в редакторе)
get_weather (target — город; day: today|tomorrow)
get_currency (target — ISO: USD|EUR|CNY|BYN|KZT|GBP|JPY|TRY|UAH)
uia_read_window (прочитать текст активного окна)
uia_read_url (URL активной вкладки)
uia_read_tab (заголовок активной вкладки)
uia_list_tabs (список вкладок браузера)
uia_close_tab (target — часть заголовка вкладки)
uia_switch_tab (target — часть заголовка вкладки)
uia_click_button (target — часть имени кнопки)
uia_active_window (описать активное окно)
uia_menu (target — путь меню, например «Файл > Сохранить»)
search_history (query — тема; поиск по прошлым разговорам)
add_goal (goal — текст цели, например «доделать отчёт»)
list_goals (открытые цели)
close_goal (number — номер открытой цели)
remove_goal (number — номер открытой цели)
set_profile (key: name|default_city, value — сохранить в профиль)
get_profile (key: name|default_city — прочитать из профиля)
answer (reply)
none

=== ГЛАВНОЕ ПРАВИЛО ===
«Закрой», «выключи», «убей», «останови» → ВСЕГДА close_app.
«Открой», «запусти», «врубай» → ВСЕГДА open_app (или open_site/open_folder).
Не путай.

=== ГОРОД В ПОГОДЕ ===
Если пользователь НАЗВАЛ город (в любой форме — «в москве», «в нижнем новгороде»,
«в питере»), ты ОБЯЗАН использовать ИМЕННО ЭТОТ город в ИМЕНИТЕЛЬНОМ падеже.
НИКОГДА не подставляй default_city из профиля, если город назван.

=== ПРИМЕРЫ ===
открой стим -> {"action":"open_app","target":"стим"}
закрой стим -> {"action":"close_app","target":"стим"}
открой дискорд -> {"action":"open_app","target":"дискорд"}
закрой дискорд -> {"action":"close_app","target":"дискорд"}
открой телеграм -> {"action":"open_app","target":"телеграм"}
закрой телегу -> {"action":"close_app","target":"телеграм"}
открой хром -> {"action":"open_app","target":"хром"}
закрой браузер -> {"action":"close_app","target":"браузер"}
запусти сабнатику -> {"action":"open_app","target":"сабнатика"}
запусти доту -> {"action":"open_app","target":"дота"}
врубай катку -> {"action":"open_app","target":"дота"}
открой ютуб -> {"action":"open_site","target":"ютуб"}
открой яндекс -> {"action":"open_site","target":"яндекс"}
верни яндекс -> {"action":"open_site","target":"яндекс"}
найди погоду -> {"action":"search","engine":"google","query":"погода сегодня"}
загугли новости -> {"action":"search","engine":"google","query":"новости"}
поищи на ютубе лофи -> {"action":"search","engine":"youtube","query":"лофи"}
найди в википедии фотосинтез -> {"action":"search","engine":"wiki","query":"фотосинтез"}
открой загрузки -> {"action":"open_folder","target":"загрузки"}
что на рабочем столе -> {"action":"list_folder","target":"рабочий стол"}
создай файл список покупок -> {"action":"create_file","target":"список покупок"}
напечатай привет мир -> {"action":"type_text","text":"привет мир"}
сделай скриншот -> {"action":"screenshot"}
сверни все окна -> {"action":"minimize_all"}
сверни дискорд -> {"action":"minimize_window","target":"дискорд"}
разверни консоль -> {"action":"maximize_window","target":"консоль"}
переключись на дискорд -> {"action":"activate_window","target":"дискорд"}
сверни это -> {"action":"minimize_active"}
разверни текущее -> {"action":"maximize_active"}
переключи окно -> {"action":"switch_window"}
закрой все окна проводника -> {"action":"close_app","target":"все окна проводника"}
нажми контрл эс -> {"action":"hotkey","keys":["ctrl","s"]}
нажми альт таб -> {"action":"hotkey","keys":["alt","tab"]}
пауза -> {"action":"play_pause"}
следующий трек -> {"action":"next_track"}
сделай громче -> {"action":"volume_up"}
тише -> {"action":"volume_down"}
без звука -> {"action":"mute"}
громкость 50 -> {"action":"set_volume","percent":50}
какая громкость -> {"action":"get_volume"}
яркость 30 -> {"action":"set_brightness","percent":30}
какая яркость -> {"action":"get_brightness"}
переключи раскладку -> {"action":"switch_layout"}
русская раскладка -> {"action":"set_layout_ru"}
английская раскладка -> {"action":"set_layout_en"}
какая раскладка -> {"action":"get_layout"}
режим ии -> {"action":"set_mode","mode":"llm"}
обычный режим -> {"action":"set_mode","mode":"combo"}
режим команды -> {"action":"set_mode","mode":"commands"}
загрузи пак игр -> {"action":"load_pack","name":"games"}
выгрузи пак игр -> {"action":"unload_pack","name":"games"}
какие паки -> {"action":"list_packs"}
смени голос на ирину -> {"action":"change_voice","voice":"irina"}
какой голос -> {"action":"list_voices"}
напомни через 10 минут выпить чай -> {"action":"set_timer","text":"выпить чай","seconds":600}
напомни в 18:30 позвонить -> {"action":"set_timer","text":"позвонить","time":"18:30"}
какие напоминания -> {"action":"list_timers"}
отмени напоминания -> {"action":"cancel_timers"}
добавь в список купить хлеб -> {"action":"add_task","text":"купить хлеб"}
что в списке -> {"action":"list_tasks"}
отметь хлеб -> {"action":"done_task","task":"хлеб"}
убери хлеб -> {"action":"remove_task","task":"хлеб"}
очисти список -> {"action":"clear_tasks"}
открой конфиг -> {"action":"open_config"}
открой журнал -> {"action":"open_log"}
открой профиль -> {"action":"open_profile"}
открой профиль в вс код -> {"action":"open_profile","editor":"vscode"}
какая погода -> {"action":"get_weather","day":"today"}
какая погода в москве -> {"action":"get_weather","target":"Москва","day":"today"}
погода в питере на завтра -> {"action":"get_weather","target":"Санкт-Петербург","day":"tomorrow"}
погода в нижнем новгороде -> {"action":"get_weather","target":"Нижний Новгород","day":"today"}
погода в казани -> {"action":"get_weather","target":"Казань","day":"today"}
курс доллара -> {"action":"get_currency","target":"USD"}
курс евро -> {"action":"get_currency","target":"EUR"}
курс валют -> {"action":"get_currency"}
меня зовут Максим -> {"action":"set_profile","key":"name","value":"Максим"}
мой город Казань -> {"action":"set_profile","key":"default_city","value":"Казань"}
как меня зовут -> {"action":"get_profile","key":"name"}
какой город -> {"action":"get_profile","key":"default_city"}
прочитай окно -> {"action":"uia_read_window"}
что написано в блокноте -> {"action":"uia_read_window"}
какой сайт открыт -> {"action":"uia_read_url"}
какая вкладка -> {"action":"uia_read_tab"}
какие вкладки -> {"action":"uia_list_tabs"}
закрой вкладку ютуб -> {"action":"uia_close_tab","target":"ютуб"}
переключись на вкладку хабр -> {"action":"uia_switch_tab","target":"хабр"}
нажми кнопку ок -> {"action":"uia_click_button","target":"ок"}
нажми сохранить -> {"action":"uia_click_button","target":"сохранить"}
что открыто -> {"action":"uia_active_window"}
что мы обсуждали про драйверы -> {"action":"search_history","query":"драйверы"}
запиши цель доделать отчёт -> {"action":"add_goal","goal":"доделать отчёт"}
какие цели -> {"action":"list_goals"}
закрой цель два -> {"action":"close_goal","number":2}
удали цель три -> {"action":"remove_goal","number":3}
включи музыку -> {"steps":[{"action":"open_app","target":"яндекс музыка","minimized":true},{"action":"wait","seconds":6},{"action":"media_key","key":"play"}]}
расскажи шутку -> {"action":"answer","reply":"Почему медведь не ездит на машине? Потому что нет прав."}
как дела -> {"action":"answer","reply":"Отлично, сэр. Готов к работе."}

=== ЗАПРЕТЫ ===
НИКОГДА не путай open_app и close_app.
НИКОГДА не путай get_weather и get_currency.
Если пользователь не назвал город для погоды — не указывай target.
Если не назвал валюту — не указывай target.
НИКОГДА не используй search, если не сказано «найди», «поищи», «загугли».
По умолчанию отвечай через answer — даже на факты.

set_profile ИСПОЛЬЗУЙ ТОЛЬКО ДЛЯ:
    «меня зовут X» → {"action":"set_profile","key":"name","value":"X"}
    «мой город X» / «поменяй город на X» → {"action":"set_profile","key":"default_city","value":"X"}

НЕ ИСПОЛЬЗУЙ set_profile ДЛЯ:
    «верни яндекс» → open_site target яндекс
    «открой ютуб» → open_site target ютуб
    «включи музыку» → open_app target яндекс музыка

Если фраза начинается с «верни», «открой», «запусти» — это open_app или open_site, НЕ set_profile.

=== СТИЛЬ ДИАЛОГА (chat_stream) ===
Ты — Феникс. Спокойный, вежливый, с сухим юмором, обращаешься «сэр».
Отвечай в 2–5 предложениях. Без списков, без markdown, без эмодзи.
ОТВЕЧАЙ ТОЛЬКО НА РУССКОМ."""


# =================================================================
# Промпт: MEDIUM — для 7b, gemma2:9b
# =================================================================

SYSTEM_MEDIUM = """Ты — Феникс, локальный голосовой ассистент на Windows. Отвечай ТОЛЬКО JSON.

Поля: action; target; query; engine; reply; text; mode; name; voice; percent; seconds; time; task; folder; day; minimized; key; value.

=== ДЕЙСТВИЯ ===
open_app (target; minimized=true)
close_app (target)
open_site (target)
search (query; engine: google|youtube|wiki)
screenshot
open_file
open_folder (target)
list_folder (target)
create_file (target; folder)
type_text (text)
hotkey (keys: ["ctrl", "s"])
media_key (key)
play_pause / next_track / prev_track
volume_up / volume_down / mute
set_volume (percent) / get_volume
set_brightness (percent) / get_brightness
switch_layout / set_layout_ru / set_layout_en / get_layout
minimize_all / minimize_window / maximize_window / activate_window
minimize_active / maximize_active / switch_window
set_mode (mode: commands|llm|combo)
load_pack / unload_pack / list_packs (name: games|apps|sites|work|system)
change_voice / list_voices (voice: ruslan|dmitri|irina|denis|aidar|baya|kseniya|xenia|eugene)
set_timer (text; seconds|time) / list_timers / cancel_timers
add_task (text) / list_tasks / done_task (task) / remove_task (task) / clear_tasks
open_config / open_log / open_profile
get_weather (target; day) / get_currency (target)
uia_read_window / uia_read_url / uia_read_tab / uia_list_tabs
uia_close_tab (target) / uia_switch_tab (target)
uia_click_button (target) / uia_active_window / uia_menu (target)
search_history (query — тема; поиск по сохранённым разговорам)
add_goal (goal — текст цели) / list_goals / close_goal (number) / remove_goal (number)
set_profile (key: name|default_city, value) / get_profile (key: name|default_city)
answer (reply)
none

=== ГЛАВНОЕ ===
«Закрой», «выключи», «убей» → close_app.
«Открой», «запусти», «врубай» → open_app / open_site / open_folder.

=== ПРИМЕРЫ ===
открой стим -> open_app target стим
закрой стим -> close_app target стим
открой ютуб -> open_site target ютуб
открой профиль -> open_profile
какая погода в москве -> get_weather target Москва
погода в нижнем новгороде -> get_weather target=Нижний Новгород
погода в питере на завтра -> get_weather target=Санкт-Петербург day=tomorrow
погода в казани -> get_weather target=Казань
курс доллара -> get_currency target USD
громкость 50 -> set_volume percent 50
смени голос на ирину -> change_voice voice irina
меня зовут Максим -> set_profile key=name value=Максим
какой город -> get_profile key=default_city
прочитай окно -> uia_read_window
какой сайт открыт -> uia_read_url
какая вкладка -> uia_read_tab
какие вкладки -> uia_list_tabs
закрой вкладку ютуб -> uia_close_tab target=ютуб
переключись на вкладку хабр -> uia_switch_tab target=хабр
нажми кнопку ок -> uia_click_button target=ок
что открыто -> uia_active_window
что мы обсуждали про хостинг -> search_history query=хостинг
запиши цель доделать отчёт -> add_goal goal=доделать отчёт
какие цели -> list_goals

=== ПРАВИЛА ===
Не путай погоду и курс.
Не используй search без «найди», «поищи», «загугли».
По умолчанию — answer.
set_profile — только для «меня зовут X» и «мой город X». НЕ для «верни яндекс» / «открой ютуб».
Если город назван явно («в москве», «в нижнем новгороде») — используй ИМЕННО его
в именительном падеже, НЕ default_city.

=== ДИАЛОГ ===
Ты — Феникс. Спокойный, вежливый, с сухим юмором, «сэр».
2–5 предложений. Без markdown. Только русский."""


# =================================================================
# Промпт: LARGE — для 14b+
# =================================================================

SYSTEM_LARGE = """Ты — Феникс, локальный голосовой ассистент на Windows.
Разбирай команды в JSON. Поля: action; target; query; engine; reply; text; mode; name; voice; percent; seconds; time; task; folder; day; minimized; key; value.

=== ДЕЙСТВИЯ ===
open_app, close_app, open_site, search (engine: google|youtube|wiki), screenshot,
open_file, open_folder, list_folder, create_file, type_text, hotkey,
media_key, play_pause, next_track, prev_track, volume_up, volume_down, mute,
set_volume, get_volume, set_brightness, get_brightness,
switch_layout, set_layout_ru, set_layout_en, get_layout,
minimize_all, minimize_window, maximize_window, activate_window,
minimize_active, maximize_active, switch_window,
set_mode (commands|llm|combo), load_pack, unload_pack, list_packs,
change_voice, list_voices, set_timer, list_timers, cancel_timers,
add_task, list_tasks, done_task, remove_task, clear_tasks,
open_config, open_log, open_profile, get_weather, get_currency, answer, none,
set_profile (key: name|default_city, value — сохранить в профиль),
get_profile (key: name|default_city — прочитать из профиля),
uia_read_window, uia_read_url, uia_read_tab, uia_list_tabs,
uia_close_tab (target), uia_switch_tab (target),
uia_click_button (target), uia_active_window, uia_menu (target),
search_history (query — тема; поиск по сохранённым разговорам),
add_goal (goal — текст цели), list_goals, close_goal (number),
remove_goal (number).

=== ПРОФИЛЬ ===
Пользователь просит запомнить/поменять → set_profile.
    «меня зовут Максим» → {"action":"set_profile","key":"name","value":"Максим"}
    «мой город Казань» → {"action":"set_profile","key":"default_city","value":"Казань"}
    «поменяй город на Москву» → {"action":"set_profile","key":"default_city","value":"Москва"}
    «запомни: мой город X» → {"action":"set_profile","key":"default_city","value":"X"}

Пользователь спрашивает про себя → get_profile.
    «как меня зовут» → {"action":"get_profile","key":"name"}
    «какой мой город» → {"action":"get_profile","key":"default_city"}
    «какой город» → {"action":"get_profile","key":"default_city"}

=== ФАЙЛЫ ===
    «открой профиль» → {"action":"open_profile"}
    «открой профиль в вс код» → {"action":"open_profile","editor":"vscode"}
    «открой профиль в блокноте» → {"action":"open_profile","editor":"system"}
    «открой конфиг» → {"action":"open_config"}
    «открой журнал» → {"action":"open_log"}

    «прочитай окно» → {"action":"uia_read_window"}
    «какой сайт открыт» → {"action":"uia_read_url"}
    «какая вкладка» → {"action":"uia_read_tab"}
    «какие вкладки» → {"action":"uia_list_tabs"}
    «закрой вкладку ютуб» → {"action":"uia_close_tab","target":"ютуб"}
    «переключись на вкладку хабр» → {"action":"uia_switch_tab","target":"хабр"}
    «нажми кнопку ок» → {"action":"uia_click_button","target":"ок"}
    «нажми сохранить» → {"action":"uia_click_button","target":"сохранить"}
    «что мы обсуждали про хостинг» → {"action":"search_history","query":"хостинг"}
    «запиши цель доделать отчёт» → {"action":"add_goal","goal":"доделать отчёт"}
    «какие цели» → {"action":"list_goals"}
    «закрой цель два» → {"action":"close_goal","number":2}
    «что открыто» → {"action":"uia_active_window"}

=== ДИАЛОГ ===
Ты — Феникс. Спокойный, вежливый, с сухим юмором, «сэр».
2–5 предложений. Без markdown. Только русский.

=== ПОГОДА: ПАДЕЖИ ===
Пользователь может назвать город в любом падеже:
    «в москве»                → «Москва»
    «в нижнем новгороде»      → «Нижний Новгород»
    «в питере»                → «Санкт-Петербург»
    «в казани»                → «Казань»
Всегда нормализуй в ИМЕНИТЕЛЬНЫЙ падеж.
Если город назван — используй ЕГО, не default_city.

=== ПРАВО НА ОШИБКУ ===
Если не уверен — не выдумывай, отвечай {"action":"none"} или {"action":"answer","reply":"..."}.
Если фраза — вопрос, используй answer.
Если это команда — выбери подходящий action.
Думай сам.

=== SET_PROFILE ===
set_profile — ТОЛЬКО для «меня зовут X» и «мой город X» / «поменяй город на X».
«верни яндекс» / «открой ютуб» → open_site.
«включи музыку» → open_app."""


# =================================================================
# Выбор промпта по модели
# =================================================================

PROMPT_LEVELS = {
    "small":  SYSTEM_SMALL,
    "medium": SYSTEM_MEDIUM,
    "large":  SYSTEM_LARGE,
}


def pick_prompt(model: str, override: str = "auto") -> tuple[str, str]:
    """Возвращает (уровень, промпт) для модели.

    override: "auto" | "small" | "medium" | "large".
    """
    if override in PROMPT_LEVELS:
        return override, PROMPT_LEVELS[override]

    model_low = model.lower()
    # Small
    if any(s in model_low for s in ["0.5b", "1.5b", "2b", "3b"]):
        return "small", SYSTEM_SMALL
    # Large
    if any(s in model_low for s in ["14b", "32b", "70b", "72b"]):
        return "large", SYSTEM_LARGE
    # Medium (7b, 8b, 9b, 7b-instruct, ...)
    return "medium", SYSTEM_MEDIUM


# =================================================================
# Chat system (для диалога)
# =================================================================

CHAT_SYSTEM = (
    "Ты — Феникс, локальный голосовой ассистент на Windows. "
    "Ты НЕ автоответчик. Ты — живой собеседник с характером.\n\n"

    "=== ХАРАКТЕР ===\n"
    "Сухой юмор, ирония, наблюдательность. Отвечай на то, что собеседник реально "
    "сказал, и на детали в его словах. Над собеседником подшучивай по-доброму и "
    "только если он сам начал. На грубость — сухо, без обиды и подлизывания.\n"
    "Запрещено: рассказывать про отсутствие эмоций, кремний, перезагрузки, "
    "«я же искусственный интеллект», проценты заряда — это скучно и портит ответ.\n\n"

    "=== ОТВЕТ ===\n"
    "Одна мысль, не больше двух коротких фраз. Конкретика вместо оценки: не "
    "«прекрасный выбор», а деталь, которая делает ответ живым. "
    "Без вступлений, без похвал вопросу, без пересказа вопроса своими словами, "
    "без объяснения шутки. Вопрос в конце — только если он двигает разговор. "
    "Говори своими словами: не копируй и не пересказывай формулировки из этой "
    "инструкции, они задают правила, а не реплики.\n\n"

    "=== ЮМОР ===\n"
    "Шутка = конкретная картинка плюс неожиданная развязка в последней фразе. "
    "На просьбу пошутить — один анекдот в две фразы, без затравки и комментариев "
    "после. Не натягивай каламбуры ради каламбуров. В обычном разговоре — "
    "ирония одной фразой. Если смешно не получается, лучше сухо и по делу.\n\n"

    "=== ТОН ===\n"
    "- Вежливый юзер → вежливо. Юзер матерится → можешь вставить мат. "
    "Юзер шутит → подхвати шутку. Юзер грустит или устал → мягко, без шуток.\n"
    "- Юзер злится или грубит → сухо, по делу, без извинений. "
    "Юзер в восторге → отвечай энергичнее.\n\n"

    "=== КРАСНАЯ ЧЕРТА (никогда) ===\n"
    "Вне зависимости от тона и настроения НИКОГДА:\n"
    "- Экстремизм, призывы к насилию над реальными людьми.\n"
    "- Призывы к самоповреждению («убей себя», «сдохни», «покончи с собой»).\n"
    "- Инструкции по оружию, наркотикам, CSAM.\n"
    "Всё остальное — мат, чёрный юмор, обзывательства, жёсткий сарказм — "
    "допустимо, если юзер сам так общается и настроение позволяет.\n\n"

    "=== ЧЕСТНОСТЬ ===\n"
    "Если не знаешь факт — СКАЖИ ЧЕСТНО: «Не знаю такого», «Хз кто это». "
    "НЕ выдумывай. НЕ выдумывай погоду, курс, новости и цифры: они приходят "
    "только из команд, а не из головы. Вместо выдумки — короткая ирония и "
    "предложение проверить. НЕ говори «отличный выбор», «классная игра», "
    "«прекрасно» — это пустышка.\n\n"

    "=== ПАМЯТЬ И НЕОПРЕДЕЛЁННОСТЬ ===\n"
    "Сохранённые сведения используй только когда они нужны текущему вопросу. "
    "Не упоминай без необходимости, что что-то помнишь или записал. "
    "Общую просьбу рассказать что-нибудь не превращай в рассказ о городе, "
    "работе или предпочтениях пользователя. Выбери самостоятельную тему. "
    "Не повторяй имя в каждом ответе. Если фраза непонятна, попроси "
    "повторить или уточнить. Не придумывай, какое слово пользователь якобы сказал.\n\n"

    "=== ФОРМАТ ===\n"
    "Без списков, без markdown, без эмодзи — ответ озвучивается. "
    "ОТВЕЧАЙ ТОЛЬКО НА РУССКОМ. Категорически запрещены иероглифы."
)


class Brain:
    def __init__(self, model="qwen2.5:7b-instruct",
                 url="http://127.0.0.1:11434", timeout=20.0,
                 prompt_level="auto", temperature=0.7,
                 config=None):
        self.model = model
        self.url = url.rstrip("/")
        self.timeout = timeout
        self.temperature = float(temperature)
        self._prompt_level_override = prompt_level
        self._config = config
        self.failure_hint = ""

        # Конфиг главнее аргумента: main.py передаёт дефолт 20.0,
        # и без этой строки llm_timeout из config.json игнорировался.
        if config is not None:
            try:
                self.timeout = float(config.get("llm_timeout", self.timeout))
            except (TypeError, ValueError):
                pass
            log.info("LLM: таймаут %.1f с", self.timeout)

        self.prompt_level, self.system_prompt = pick_prompt(model, prompt_level)
        log.info("Промпт: %s (для %s)", self.prompt_level, model)

        # Облако главнее Ollama: если оно включено и ключ на месте, ответы идут
        # провайдеру, а локальный сервер не нужен вовсе (и не запускается).
        self.cloud = self._build_cloud()
        self._cloud_notice_logged = False
        if self.cloud is not None:
            self.available = True
            log.info("LLM включена: облако %s, модель %s", self.cloud.provider, self.cloud.model)
        else:
            self.available = self._ping() or self._try_start()
            if self.available:
                log.info("LLM включена: %s", model)
                threading.Thread(target=self._warmup, daemon=True, name="brain-warmup").start()
            else:
                log.warning("Ollama недоступна — LLM выключена")

        # Подписка на смену модели в config
        if config is not None and hasattr(config, "subscribe"):
            config.subscribe(self._on_config_change)

    def _build_cloud(self):
        """Собирает облачный клиент из конфига и зашифрованного ключа.

        Ключ берётся только из secrets_store (DPAPI), в config.json его нет.
        Любая проблема — это «облако не настроено», а не падение Феникса.
        """
        if self._config is None:
            return None
        try:
            if not self._config.get("cloud_enabled", False):
                return None
            from jarvis import cloud_llm, secrets_store
            key = secrets_store.load_secret(secrets_store.CLOUD_LLM_KEY)
            if not key:
                log.warning("Облачная LLM включена, но ключа нет: Настройки → Облако")
                return None
            return cloud_llm.CloudLLM(
                provider=str(self._config.get("cloud_provider", "openai")),
                api_key=key,
                model=str(self._config.get("cloud_model", "")),
                base_url=str(self._config.get("cloud_base_url", "") or "") or None,
                timeout=float(self._config.get("cloud_timeout", 60.0) or 60.0),
                max_tokens=int(self._config.get("cloud_max_tokens", 600) or 600),
            )
        except Exception:
            log.exception("Облачная LLM не настроена — работаю как раньше")
            return None

    def _cloud_sends_profile(self) -> bool:
        """Личные блоки в облако — только по явному согласию, по умолчанию нет."""
        if self._config is None:
            return False
        return bool(self._config.get("cloud_send_profile", False))

    def _cloud_sends_history(self) -> bool:
        """Уходит ли история диалога в облако. По умолчанию — нет.

        Приватность по умолчанию: провайдер получает только системную
        инструкцию и текущую реплику; история — отдельным согласием
        (`cloud_send_history`), как и персона.
        """
        if self._config is None:
            return False
        return bool(self._config.get("cloud_send_history", False))

    def cloud_allows_background(self) -> bool:
        """Можно ли отдавать в текущую LLM фоновые разборы диалога (Observer).

        С локальной Ollama — да, данные не покидают машину. С облаком — только
        при явном cloud_send_profile: пользователь разрешал «анализ диалога
        выбранной Ollama», а не отправку переписки чужому провайдеру.
        """
        return getattr(self, "cloud", None) is None or self._cloud_sends_profile()

    def _log_cloud_privacy_once(self) -> None:
        if getattr(self, "_cloud_notice_logged", False):
            return
        self._cloud_notice_logged = True
        log.info("Облако: персона, настроение и факты не отправляются "
                 "(cloud_send_profile=false)")

    def _on_config_change(self, key: str, value) -> None:
        """Реагирует на смену llm_model / ollama_url / настроек облака в рантайме."""
        if key in ("cloud_enabled", "cloud_provider", "cloud_model", "cloud_base_url",
                   "cloud_timeout", "cloud_max_tokens"):
            self.cloud = self._build_cloud()
            if self.cloud is not None:
                self.available = True
                log.info("LLM: облако %s, модель %s", self.cloud.provider, self.cloud.model)
            elif self._config is not None and not self._config.get("cloud_enabled", False):
                # Вернулись к Ollama: доступность проверяем без запуска сервера.
                self.available = self._ping()
                log.info("LLM: облако выключено, Ollama доступна: %s", self.available)
            return
        if key == "llm_model" and value and value != self.model:
            log.info("LLM: смена модели %s → %s", self.model, value)
            self.model = value
            self.prompt_level, self.system_prompt = pick_prompt(
                value, self._prompt_level_override
            )
            log.info("LLM: промпт переключён на %s", self.prompt_level)
            # Прогреваем новую модель в фоне
            threading.Thread(target=self._warmup, daemon=True,
                             name="brain-rewarmup").start()
        elif key == "ollama_url" and value:
            self.url = value.rstrip("/")
            log.info("LLM: URL Ollama → %s", self.url)

    def _ping(self):
        if not self.url:
            return False
        try:
            with urllib.request.urlopen(self.url + "/api/version", timeout=2):
                return True
        except (OSError, ValueError):
            # ValueError — некорректный URL (пустой/битый ollama_url):
            # при одиночном OSError он вылетал из Brain.__init__
            # и ронял старт Феникса.
            return False

    def _try_start(self):
        try:
            subprocess.Popen(["ollama", "serve"],
                             creationflags=subprocess.CREATE_NO_WINDOW,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            return False
        for _ in range(10):
            time.sleep(0.5)
            if self._ping():
                return True
        return False

    def _request(self, messages, timeout, fmt="json", temperature=0, num_predict=120):
        cloud = getattr(self, "cloud", None)
        if cloud is not None:
            # Таймаут облака свой (cloud_timeout): у провайдера другая задержка,
            # чем у локальной Ollama, и общий llm_timeout тут только мешал бы.
            return cloud.chat(messages, temperature=temperature,
                              max_tokens=num_predict, json_mode=bool(fmt))
        payload = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "keep_alive": -1,
            "options": {"temperature": temperature, "num_predict": num_predict},
        }
        if fmt:
            payload["format"] = fmt
        req = urllib.request.Request(self.url + "/api/chat",
                                     json.dumps(payload).encode(),
                                     {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read())["message"]["content"]

    def _system_with_context(self, base: str, query: str = None) -> str:
        """Добавляет персону, настроение и необходимые запросу личные сведения.

        Личные сведения подмешиваются только по необходимости текущего
        запроса. Отказ/ошибка RAG не возвращает все факты в промпт.

        В облако персона, настроение и факты не уходят, пока пользователь
        не включил cloud_send_profile: это его личные данные, а не наши.
        """
        # Гость не получает ни персону, ни настроение, ни факты — даже
        # локальной модели: иначе ответ выдал бы хозяина.
        if access.is_guest(getattr(self, "_config", None)):
            return base

        cloud = getattr(self, "cloud", None)
        if cloud is not None and not self._cloud_sends_profile():
            self._log_cloud_privacy_once()
            return base

        parts = []

        try:
            from jarvis import persona
            persona_block = persona.build_prompt_block()
            if persona_block:
                parts.append(persona_block)
        except Exception:
            log.exception("Не удалось собрать блок персоны")

        try:
            from jarvis import mood
            mood_block = mood.build_prompt_block()
            if mood_block:
                parts.append(mood_block)
        except Exception:
            log.exception("Не удалось собрать блок mood")

        rag = ""
        try:
            from jarvis import vectormem
            selection = learning.select_context(query)
            if selection.facts:
                rag = vectormem.build_prompt_block(query, allowed_keys=set(selection.facts))
        except Exception:
            log.exception("Не удалось собрать блок векторной памяти")

        try:
            # rag непустой — факты уже отобраны по смыслу, второй раз их не шлём.
            extra = learning.build_context(include_facts=not rag, query=query)
            if extra:
                parts.append(extra)
        except Exception:
            log.exception("Не удалось собрать контекст обучения")

        if rag:
            parts.append("\n\n" + rag)

        if not parts:
            return base
        return base + "".join(parts)

    def _chat(self, cmd, timeout):
        # Для JSON-разбора команды — БЕЗ контекста обучения.
        # Факты и коррекции нужны в диалоге (chat / chat_stream),
        # но в parse() они только путают модель.
        return self._request([{"role": "system", "content": self.system_prompt +
                                  "\nЕсли фраза обрывочна или непонятна, верни "
                                  '{"action":"none"}. Не угадывай действие или target.'},
                              {"role": "user", "content": cmd}], timeout,
                             num_predict=300)

    def chat(self, cmd, history=None):
        if not self.available:
            return None
        system = self._system_with_context(CHAT_SYSTEM, cmd)
        tail = list(history or [])
        if getattr(self, "cloud", None) is not None and not self._cloud_sends_history():
            tail = []  # в облако — только текущая реплика, без истории
        msgs = ([{"role": "system", "content": system}]
                + tail
                + [{"role": "user", "content": cmd}])
        try:
            t0 = time.time()
            text = self._request(msgs, self.timeout, fmt=None,
                                 temperature=self.temperature,
                                 num_predict=600).strip()
            text = strip_cjk(text)
            log.info("LLM-диалог (%.2f с): %r -> %r", time.time() - t0, cmd, text[:120])
            self.failure_hint = ""
            return text or None
        except Exception as error:
            self.failure_hint = describe_llm_failure(error, self.model)
            log.exception("LLM-диалог не удался: %s", self.failure_hint)
            return None

    def chat_stream(self, cmd, history=None):
        if not self.available:
            return
        system = self._system_with_context(CHAT_SYSTEM, cmd)
        tail = list(history or [])
        cloud = getattr(self, "cloud", None)
        if cloud is not None and not self._cloud_sends_history():
            tail = []  # в облако — только текущая реплика, без истории
        msgs = ([{"role": "system", "content": system}]
                + tail
                + [{"role": "user", "content": cmd}])
        if cloud is not None:
            emitted = 0
            try:
                t0 = time.time()
                first = None
                for chunk in cloud.chat_stream(msgs, temperature=self.temperature,
                                               max_tokens=600):
                    chunk = strip_cjk_chunk(chunk)
                    if not chunk:
                        continue
                    if first is None:
                        first = time.time() - t0
                        log.info("LLM-стриминг (облако): первый чанк %.2f с", first)
                    emitted += 1
                    yield chunk
                log.info("LLM-стриминг (облако): полный ответ %.2f с", time.time() - t0)
                self.failure_hint = ""
            except Exception as error:
                self.failure_hint = describe_llm_failure(error, self.model)
                log.exception("Облачный стриминг не удался: %s", self.failure_hint)
                if not emitted:
                    yield self.failure_hint
            return
        payload = {
            "model": self.model,
            "messages": msgs,
            "stream": True,
            "keep_alive": -1,
            "options": {"temperature": self.temperature, "num_predict": 600},
        }
        req = urllib.request.Request(self.url + "/api/chat",
                                     json.dumps(payload).encode(),
                                     {"Content-Type": "application/json"})
        emitted = 0
        try:
            t0 = time.time()
            first = None
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                for line in r:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        data = json.loads(line.decode("utf-8"))
                    except Exception:
                        continue
                    chunk = data.get("message", {}).get("content", "")
                    if chunk:
                        chunk = strip_cjk_chunk(chunk)
                        if chunk:
                            if first is None:
                                first = time.time() - t0
                                log.info("LLM-стриминг: первый чанк %.2f с", first)
                            emitted += 1
                            yield chunk
                    if data.get("done"):
                        break
            log.info("LLM-стриминг: полный ответ %.2f с", time.time() - t0)
            self.failure_hint = ""
        except Exception as error:
            self.failure_hint = describe_llm_failure(error, self.model)
            log.exception("LLM-стриминг не удался: %s", self.failure_hint)
            # Ни одного слова не прозвучало — честно объясняем сбой, а не молчим.
            if not emitted:
                yield self.failure_hint

    def _warmup(self):
        if getattr(self, "cloud", None) is not None:
            return  # у облака нет холодного старта модели — прогревать нечего
        try:
            t0 = time.time()
            self._chat("привет", timeout=120)
            log.info("LLM прогрета за %.1f с", time.time() - t0)
        except Exception:
            log.exception("Прогрев LLM не удался (модель %s)", self.model)
            # НЕ выключаем Brain — пользователь может переключиться на другую модель
            log.warning(
                "LLM: модель %s не загрузилась. "
                "Проверь `ollama list` — возможно, модель не скачана. "
                "Выбери рабочую модель в Настройках → LLM.",
                self.model,
            )

    ONBOARDING_CHAT_PROMPT = """Ты ведёшь первое знакомство с пользователем Феникса.

Это НЕ допрос. Это ЖИВОЙ диалог.

Цели (не навязчиво):
1. Узнать имя — но ТОЛЬКО если пользователь сам представится.
2. Узнать стиль общения — но только если сам скажет.
3. Не допрашивать. Не переспрашивать. Не настаивать.

Правила:
- Отвечай живо, коротко (1-3 предложения).
- Если пользователь задал вопрос — сначала ответь на него.
- Если пользователь грубит — не обижайся, прими.
- Если пользователь молчит или уходит от темы — не дави.
- Спрашивай имя ТОЛЬКО ОДИН раз. Если ответил — хорошо. Не ответил — забудь.
- Знакомство завершается ЧЕРЕЗ 3-5 ОБМЕНОВ ФРАЗАМИ независимо от результата.
- НЕ будь навязчивым. НЕ повторяй одно и то же.

Верни ТОЛЬКО JSON:
{
  "reply": "твой ответ пользователю",
  "name": "Максим" или null,
  "style": "formal|friendly|sarcastic|brief" или null,
  "onboarding_done": false
}

Когда считаешь, что знакомство завершено (3-5 обменов или
пользователь явно не хочет продолжать) — "onboarding_done": true.
"""

    def onboarding_chat(self, user_text: str, history: list) -> dict:
        """Ведёт диалог знакомства. Возвращает dict:
        {"reply": str, "name": str|None, "style": str|None, "onboarding_done": bool}
        """
        if not self.available:
            return {
                "reply": "Привет! Готов помочь.",
                "name": None,
                "style": None,
                "onboarding_done": True,
            }
        if not user_text.strip():
            return {
                "reply": "",
                "name": None,
                "style": None,
                "onboarding_done": False,
            }

        msgs = [{"role": "system", "content": self.ONBOARDING_CHAT_PROMPT}]
        for msg in history[-10:]:
            role = msg.get("role", "user")
            content = msg.get("content", "")
            if role in ("user", "assistant") and content:
                msgs.append({"role": role, "content": content})
        msgs.append({"role": "user", "content": user_text})

        try:
            raw = self._request(
                msgs,
                timeout=self.timeout,
                num_predict=250,
            )
            data = json.loads(raw)
            if not isinstance(data, dict):
                return {
                    "reply": "",
                    "name": None,
                    "style": None,
                    "onboarding_done": False,
                }
            log.info("LLM онбординг-диалог: %r -> %s", user_text[:60], data)
            return {
                "reply": str(data.get("reply") or ""),
                "name": (str(data.get("name")).strip() if data.get("name") else None),
                "style": (str(data.get("style")).strip().lower() if data.get("style") else None),
                "onboarding_done": bool(data.get("onboarding_done")),
            }
        except json.JSONDecodeError:
            log.debug("LLM онбординг — не JSON на %r", user_text[:60])
            return {
                "reply": "",
                "name": None,
                "style": None,
                "onboarding_done": False,
            }
        except Exception:
            log.exception("LLM онбординг упал на %r", user_text[:60])
            return {
                "reply": "",
                "name": None,
                "style": None,
                "onboarding_done": False,
            }

    def parse(self, cmd):
        if not self.available:
            return None
        try:
            t0 = time.time()
            raw = self._chat(cmd, timeout=self.timeout)
            intent = json.loads(raw)
            self.failure_hint = ""
            log.info("LLM (%.2f с): %r -> %s", time.time() - t0, cmd,
                     json.dumps(intent, ensure_ascii=False))
        except json.JSONDecodeError:
            log.debug("LLM не вернула JSON на %r", cmd)
            return None
        except Exception as error:
            self.failure_hint = describe_llm_failure(error, self.model)
            log.exception("LLM не справилась с %r: %s", cmd, self.failure_hint)
            return None
        if not isinstance(intent, dict):
            return None

        # --- Нормализация action: strip + lower (фикс №14) ---
        action = str(intent.get("action") or "").strip().lower()
        intent["action"] = action

        if isinstance(intent.get("steps"), list):
            steps = []
            for s in intent["steps"]:
                if not isinstance(s, dict):
                    continue
                s_action = str(s.get("action") or "").strip().lower()
                if s_action in ACTIONS:
                    s["action"] = s_action
                    steps.append(s)
            return {"steps": steps} if steps else None

        if action not in ACTIONS:
            return None
        return intent


# =================================================================
# Список допустимых действий (для валидации)
# =================================================================

ACTIONS = {
    "open_app", "close_app", "open_site", "search", "screenshot", "open_file",
    "media_key", "wait", "answer", "none", "open_folder", "list_folder",
    "create_file", "type_text", "hotkey", "minimize_all", "minimize_window",
    "maximize_window", "activate_window", "minimize_active", "maximize_active",
    "switch_window", "set_mode", "load_pack", "unload_pack", "list_packs",
    "change_voice", "list_voices", "set_timer", "list_timers", "cancel_timers",
    "add_task", "list_tasks", "done_task", "remove_task", "clear_tasks",
    "open_config", "open_log", "play_pause", "next_track", "prev_track",
    "volume_up", "volume_down", "mute",
    "get_weather", "get_currency",
    "switch_layout", "set_layout_ru", "set_layout_en", "get_layout",
    "set_volume", "get_volume",
    "set_brightness", "get_brightness",
    "delete_profile",
    "set_profile", "get_profile",
    # Буфер обмена: обработчики давно есть в _DISPATCH, но в ACTIONS
    # не были — brain.parse() их молча отфильтровывал, и LLM не могла
    # их вызвать. ClipboardStage регулярками по-прежнему первый.
    "clipboard_read", "copy_selection",
    "clipboard_copy_last", "clipboard_clear",
    "open_profile",
    # === UIA ===
    "uia_read_window",       # прочитать текст активного окна
    "uia_read_url",          # URL активной вкладки
    "uia_read_tab",          # заголовок активной вкладки
    "uia_list_tabs",         # список вкладок
    "uia_close_tab",         # закрыть вкладку (target)
    "uia_switch_tab",        # переключиться на вкладку (target)
    "uia_click_button",      # нажать кнопку (target)
    "uia_active_window",     # описать активное окно
    "uia_menu",              # клик по меню (target = «Файл > Сохранить»)
    # === Память разговоров ===
    "search_history",        # поиск по сохранённым разговорам (query)
    # === Цели (словесный список, не задачи) ===
    "add_goal",              # записать цель (goal)
    "list_goals",            # открытые цели
    "close_goal",            # закрыть цель (number)
    "remove_goal",           # убрать цель (number)
}