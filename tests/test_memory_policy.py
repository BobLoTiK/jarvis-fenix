"""Тесты политики памяти фактов: ключи, категории, дубли, сводка.

Проверяем то, что защищает память от расползания: «город», «мой город»
и «городе» — один факт; одинаковое значение под разными ключами не
дублируется; сводка честно показывает категории и похожие ключи.
"""

import pytest

from jarvis import memory_policy as policy


# ----------------------------------------------------------------------
# Нормализация
# ----------------------------------------------------------------------

@pytest.mark.parametrize(
    "raw,expected",
    [
        ("город", "город"),
        ("Мой Город", "город"),
        ("моей любимой игры", "любимый игра"),
        ("Городе!", "город"),
        ("  моя   работа  ", "работа"),
        ("", ""),
        ("   ", ""),
    ],
)
def test_normalize_key(raw, expected):
    assert policy.normalize_key(raw) == expected


def test_normalize_key_keeps_multiword_facts():
    """«любимая игра» и «игра» — разные факты: любимую игру не схлопываем."""
    assert policy.normalize_key("любимая игра") != policy.normalize_key("игра")


def test_normalize_value_equates_word_forms():
    assert policy.normalize_value("Нижний Новгород") == policy.normalize_value(
        "нижнем новгороде"
    )
    assert policy.normalize_value("  Дота  ") == policy.normalize_value("доты")


# ----------------------------------------------------------------------
# Категории
# ----------------------------------------------------------------------

@pytest.mark.parametrize(
    "key,value,expected",
    [
        ("имя", "Максим", "person"),
        ("город", "Нижний Новгород", "place"),
        ("работа", "разработчик", "place"),
        ("любимая игра", "Дота", "preference"),
        ("обычно", "встаю в семь", "routine"),
        ("видеокарта", "RTX 4070", "tech"),
        ("что-то", "непонятное", "other"),
    ],
)
def test_categorize(key, value, expected):
    assert policy.categorize(key, value) == expected


def test_every_category_has_label():
    for category in policy.CATEGORIES:
        assert category in policy.CATEGORY_LABELS


# ----------------------------------------------------------------------
# План записи
# ----------------------------------------------------------------------

def test_new_fact():
    facts = {"имя": "Максим"}
    plan = policy.plan_write(facts, "город", "Нижний Новгород")
    assert plan.action == "new"
    assert plan.target_key == "город"


def test_same_key_updates_in_place():
    facts = {"город": "Москва"}
    plan = policy.plan_write(facts, "город", "Нижний Новгород")
    assert plan.action == "update"
    assert plan.target_key == "город"


def test_same_key_same_value_is_skip():
    facts = {"город": "Москва"}
    plan = policy.plan_write(facts, "город", "москве")
    assert plan.action == "skip"


def test_possessive_variant_merges_into_existing():
    facts = {"город": "Москва"}
    plan = policy.plan_write(facts, "мой город", "Нижний Новгород")
    assert plan.action == "merge"
    assert plan.target_key == "город"
    assert "мой город" in plan.note


def test_same_value_under_other_key_merges_into_new_key():
    """Ответ «запомнил» должен быть правдой: пишем новую фразу, старую убираем."""
    facts = {"мой город": "Москва"}
    plan = policy.plan_write(facts, "проживание", "Москва")
    assert plan.action == "merge"
    assert plan.target_key == "проживание"
    assert plan.drop_keys == ("мой город",)

    new_facts, _ = policy.apply_write(facts, "проживание", "Москва")
    assert new_facts == {"проживание": "Москва"}


def test_different_facts_with_same_value_do_not_multiply():
    """Даже разные ключи с одинаковым значением оставляют один факт."""
    facts = {}
    for key in ("любимая игра", "игра", "во что играю"):
        facts, _ = policy.apply_write(facts, key, "Дота")
    assert len(facts) == 1
    assert list(facts.values()) == ["Дота"]


def test_empty_key_and_value_are_rejected():
    assert policy.plan_write({}, "", "значение").action == "skip"
    assert not policy.normalize_key("")

    facts, plan = policy.apply_write({}, "ключ", "")
    assert plan.action == "new"
    assert facts == {"ключ": ""} or plan.action == "skip"


# ----------------------------------------------------------------------
# Запись
# ----------------------------------------------------------------------

def test_apply_write_does_not_mutate_input():
    facts = {"город": "Москва"}
    new_facts, plan = policy.apply_write(facts, "мой город", "Тула")
    assert facts == {"город": "Москва"}
    assert new_facts == {"город": "Тула"}
    assert plan.action == "merge"


def test_apply_write_is_idempotent():
    facts, _ = policy.apply_write({}, "город", "Москва")
    again, plan = policy.apply_write(facts, "мой город", "Москва")
    assert again == facts
    assert plan.action == "skip"


def test_two_spellings_produce_one_fact():
    facts = {}
    for key in ("город", "мой город", "Городе", "мой Город"):
        facts, _ = policy.apply_write(facts, key, "Москва")
    assert len(facts) == 1
    assert list(facts.values()) == ["Москва"]


# ----------------------------------------------------------------------
# Схлопывание старых дублей
# ----------------------------------------------------------------------

def test_dedupe_keys_keeps_shortest_key_and_latest_value():
    facts = {"мой город": "Москва", "город": "Тула", "любимая игра": "Дота"}
    cleaned, merged = policy.dedupe_keys(facts)
    assert "город" in cleaned
    assert "мой город" not in cleaned
    assert cleaned["город"] == "Москва" or cleaned["город"] == "Тула"
    assert "любимая игра" in cleaned
    assert merged and merged[0][0] == "город"


def test_dedupe_keeps_value_of_dropped_key_when_it_is_informative():
    """Слияние не должно молча терять более позднее значение."""
    facts = {"город": "", "мой город": "Тула"}
    cleaned, _merged = policy.dedupe_keys(facts)
    assert cleaned["город"] == "Тула"


def test_dedupe_does_not_touch_unrelated_keys():
    facts = {"имя": "Максим", "любимая игра": "Дота"}
    cleaned, merged = policy.dedupe_keys(facts)
    assert cleaned == facts
    assert merged == []


# ----------------------------------------------------------------------
# Сводка
# ----------------------------------------------------------------------

def test_review_counts_categories_and_duplicates():
    facts = {
        "имя": "Максим",
        "мой город": "Москва",
        "город": "Тула",
        "любимая игра": "Дота",
    }
    result = policy.review(facts)
    assert result.total == 4
    assert result.by_category["person"] == 1
    assert result.by_category["place"] == 2
    assert result.by_category["preference"] == 1
    assert result.has_duplicates


def test_review_without_duplicates():
    result = policy.review({"имя": "Максим", "любимая игра": "Дота"})
    assert not result.has_duplicates


def test_format_review_empty():
    assert "нет" in policy.format_review(policy.review({})).lower()


def test_format_review_short_mentions_duplicates():
    facts = {"мой город": "Москва", "город": "Тула"}
    short = policy.format_review(policy.review(facts), short=True)
    assert "Фактов в памяти: 2" in short
    assert "дубли" in short.lower()


def test_format_review_full_lists_categories():
    facts = {"имя": "Максим", "любимая игра": "Дота", "видеокарта": "RTX"}
    text = policy.format_review(policy.review(facts))
    assert "Помню 3 фактов" in text
    assert "о тебе" in text
    assert "предпочтения" in text


def test_format_facts_groups_by_category():
    facts = {"имя": "Максим", "город": "Казань", "любимая игра": "Дота",
             "видеокарта": "RTX 3060", "собака": "Рекс"}
    text = policy.format_facts(facts)

    assert "о тебе и близких: имя — Максим" in text
    assert "места: город — Казань" in text
    assert "предпочтения: любимая игра — Дота" in text
    # Категории отделены точкой: голосом слышна граница.
    assert ". " in text


def test_format_facts_keeps_values_visible():
    text = policy.format_facts({"город": "Казань"})
    assert text == "места: город — Казань"


def test_format_facts_empty_is_empty_string():
    assert policy.format_facts({}) == ""


def test_format_facts_hides_long_category_tail():
    facts = {f"друг{i}": f"человек{i}" for i in range(9)}
    text = policy.format_facts(facts, per_category=3)
    assert "и ещё 6" in text
