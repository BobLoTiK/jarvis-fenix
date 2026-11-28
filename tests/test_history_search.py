"""Тесты поиска по своей истории разговоров.

Проверяем точный поиск (слова, ё/е, роль, свежесть), честное «не нашёл>
и голосовую команду поверх него.
"""

import json

import pytest

from jarvis import history_search, profile
from jarvis.intents.fast.history import history_fast


@pytest.fixture()
def dialogs(tmp_path, monkeypatch):
    """Два профиля с историями; текущий — `main`."""
    monkeypatch.setattr(profile, "PROFILES_DIR", tmp_path)
    monkeypatch.setattr(profile, "_current", "main")

    main_dir = tmp_path / "main"
    main_dir.mkdir()
    (main_dir / "dialog.json").write_text(
        json.dumps(
            [
                {"role": "user", "content": "Поставь напоминание про отпуск в июле"},
                {"role": "assistant", "content": "Готово, напомню про отпуск"},
                {"role": "user", "content": "Расскажи про ёжика"},
                {"role": "assistant", "content": "Ёжик — это животное"},
                {"role": "user", "content": "Что там с драйверами видеокарты?"},
                {"role": "assistant", "content": "Драйверы обновлены вчера"},
            ],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    work_dir = tmp_path / "work"
    work_dir.mkdir()
    (work_dir / "dialog.json").write_text(
        json.dumps(
            [{"role": "user", "content": "Оплати хостинг до пятницы"}],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return tmp_path


# ----------------------------------------------------------------------
# Поиск
# ----------------------------------------------------------------------

def test_finds_message_by_word(dialogs):
    hits = history_search.search("отпуск")
    assert hits, "ничего не найдено по слову из истории"
    assert all("отпуск" in h.text for h in hits)


def test_user_messages_rank_above_assistant(dialogs):
    """На вопрос «что я говорил» первым должен идти мой вопрос, а не ответ."""
    hits = history_search.search("драйвер")
    assert len(hits) >= 2
    assert hits[0].role == "user"


def test_yo_and_e_are_equivalent(dialogs):
    hits = history_search.search("ежик")
    assert hits, "ё/е не схлопнулись — поиск не нашёл «ёжика»"


def test_stopwords_do_not_create_noise(dialogs):
    """Служебные слова запроса не дают ложных попаданий во всех сообщениях."""
    hits = history_search.search("что мы обсуждали про хостинг")
    assert hits, "смысловое слово потерялось"
    assert any("хостинг" in h.text for h in hits)
    assert all("хостинг" in h.text for h in hits), "служебные слова дали ложные хиты"


def test_empty_query_returns_nothing(dialogs):
    assert history_search.search("") == []
    assert history_search.search("что про это") == []


def test_unknown_topic_gives_honest_answer(dialogs):
    hits = history_search.search("квантовый реактор")
    assert hits == []
    answer = history_search.format_answer("квантовый реактор", hits)
    assert "не нашёл" in answer
    assert "квантовый реактор" in answer


def test_profiles_filter(dialogs):
    only_work = history_search.search("хостинг", profiles=["work"])
    assert len(only_work) == 1
    assert only_work[0].profile == "work"

    only_main = history_search.search("хостинг", profiles=["main"])
    assert only_main == []


def test_limit_respected(dialogs):
    hits = history_search.search("отпуск", limit=1)
    assert len(hits) == 1


def test_broken_json_does_not_crash(dialogs, tmp_path):
    broken = tmp_path / "broken"
    broken.mkdir()
    (broken / "dialog.json").write_text("{это не json", encoding="utf-8")
    hits = history_search.search("отпуск")
    assert hits, "битый профиль сломал поиск по остальным"


def test_missing_profiles_dir_is_safe(tmp_path, monkeypatch):
    monkeypatch.setattr(profile, "PROFILES_DIR", tmp_path / "нет-такого")
    monkeypatch.setattr(profile, "_current", "main")
    assert history_search.search("что угодно") == []


def test_identical_messages_counted_once(tmp_path, monkeypatch):
    """Повторяющаяся реплика — одно место, а не пять одинаковых попаданий."""
    monkeypatch.setattr(profile, "PROFILES_DIR", tmp_path)
    monkeypatch.setattr(profile, "_current", "main")
    folder = tmp_path / "main"
    folder.mkdir()
    repeated = {"role": "assistant", "content": "LLM недоступна: Ollama не запущена."}
    data = [repeated, {"role": "user", "content": "включи ollama"}, dict(repeated)]
    (folder / "dialog.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    hits = history_search.search("ollama")
    texts = [h.text for h in hits]
    assert len(texts) == len(set(texts)), "дубликаты не схлопнулись"
    assert len(hits) == 2


# ----------------------------------------------------------------------
# Оформление ответа
# ----------------------------------------------------------------------

def test_snippet_truncates_with_ellipsis():
    long_text = "слово " * 100
    out = history_search.snippet(long_text, limit=40)
    assert len(out) <= 41
    assert out.endswith("…")
    assert "\n" not in out


def test_format_answer_speaks_roles(dialogs):
    hits = history_search.search("отпуск")
    answer = history_search.format_answer("отпуск", hits)
    assert answer.startswith("Нашёл")
    assert "Ты говорил" in answer or "Я отвечал" in answer
    assert "«" in answer and "»" in answer


def test_plural_forms_are_grammatical():
    """«Нашёл 2 мест» — не по-русски; падеж берём из нашего морфолога."""
    from jarvis.history_search import Hit, format_answer

    def hit(text, role="user"):
        return Hit(profile="p", index=1, role=role, text=text, score=2.0)

    one = format_answer("x", [hit("одно")])
    two = format_answer("x", [hit("раз"), hit("два")])
    five = format_answer("x", [hit(str(i)) for i in range(5)])

    assert one.startswith("Нашёл одно место")
    assert "места" in two.split(".")[0]
    assert "мест" in five.split(".")[0]
    assert "Показал первые 2 из 5" in five


def test_format_answer_says_when_more_exists(dialogs):
    hits = history_search.search("отпуск")
    assert len(hits) >= 2
    answer = history_search.format_answer("отпуск", hits, shown=1)
    assert "Показал первые 1 из 2" in answer


# ----------------------------------------------------------------------
# Голосовая команда
# ----------------------------------------------------------------------

class FakeHandler:
    """Обработчик-заглушка: команде поиска от handler ничего не нужно."""

    config = {}
    dialog = []


@pytest.mark.parametrize(
    "phrase",
    [
        "найди в истории про отпуск",
        "поищи в истории отпуск",
        "что мы обсуждали про отпуск",
        "что я говорил про отпуск",
        "вспомни про отпуск",
        "найди отпуск в истории",
    ],
)
def test_history_command_variants(dialogs, phrase):
    answer = history_fast(FakeHandler(), phrase)
    assert answer, f"фраза не распознана: {phrase}"
    assert "Нашёл" in answer or "не нашёл" in answer
    # Тема должна быть именно про отпуск, а не про весь диалог.
    if "Нашёл" in answer:
        assert "отпуск" in answer


def test_history_command_finds_nothing_honestly(dialogs):
    answer = history_fast(FakeHandler(), "найди в истории про фотосинтез")
    assert "не нашёл" in answer


def test_history_command_asks_topic_when_empty(dialogs):
    answer = history_fast(FakeHandler(), "найди в истории что-нибудь")
    assert answer == "О чём искать в истории?"


def test_unrelated_command_is_not_hijacked(dialogs):
    """Обычные команды не должны перехватываться поиском по истории."""
    assert history_fast(FakeHandler(), "открой хром") is None
    assert history_fast(FakeHandler(), "какая память") is None
    assert history_fast(FakeHandler(), "поставь таймер на 5 минут") is None
    assert history_fast(FakeHandler(), "как дела") is None


# ----------------------------------------------------------------------
# Действие для LLM-пути
# ----------------------------------------------------------------------

def test_action_is_dispatched_and_known_to_brain():
    """Действие обязано быть и в диспетчере, и в списке допустимых для LLM."""
    from jarvis import brain
    from jarvis.intents.execute import _DISPATCH

    assert "search_history" in _DISPATCH
    assert "search_history" in brain.ACTIONS
    for prompt in (brain.SYSTEM_SMALL, brain.SYSTEM_MEDIUM, brain.SYSTEM_LARGE):
        assert "search_history" in prompt, "модель не узнает о действии"


def test_action_answers_from_history(dialogs):
    from jarvis.intents.execute import _do_search_history

    answer = _do_search_history(FakeHandler(), {}, None, "драйвер")
    assert "Нашёл" in answer
    assert "драйвер" in answer.lower()


def test_action_asks_topic_when_empty(dialogs):
    from jarvis.intents.execute import _do_search_history

    assert _do_search_history(FakeHandler(), {}, None, "") == "О чём искать в истории?"


def test_action_survives_broken_search(dialogs, monkeypatch):
    """Падение поиска — честное сообщение, а не исключение наружу."""
    from jarvis.intents import execute

    def broken(*_args, **_kwargs):
        raise OSError("диск недоступен")

    monkeypatch.setattr(history_search, "search", broken)
    answer = execute._do_search_history(FakeHandler(), {}, None, "что угодно")
    assert "историю" in answer
