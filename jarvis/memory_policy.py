"""Политика памяти фактов: категории, нормализация ключей, дубли.

Идея — из практики DSH/memoir: у записи есть категория, нормализованный
ключ и проверка дублей **до** записи. Здесь только чистая логика: файлов
и профилей модуль не касается, поэтому его легко проверять.

Что решает: главная болезнь нашей памяти фактов — расползание ключей.
`learning.add_fact` писал как пришло, и «город», «мой город», «город
проживания» становились тремя разными фактами с разными значениями.
Теперь ключ лемматизируется и сравнивается с уже сохранёнными: синоним
пишется в существующий ключ, а точный дубль значения не пишется вовсе.

Чего модуль НЕ делает: не решает, какие факты показать в промпте. Отбор
по запросу остаётся в `memory_context.select_memory` — «на всякий случай
отправить всё личное» противоречит правилу памяти проекта.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

log = logging.getLogger("jarvis.memory")

# Категории факта. Строки — то, что видит пользователь в сводке.
CATEGORIES = ("person", "place", "preference", "routine", "tech", "other")

CATEGORY_LABELS = {
    "person": "о тебе и близких",
    "place": "места",
    "preference": "предпочтения",
    "routine": "привычки",
    "tech": "техника",
    "other": "прочее",
}

# Подсказки категорий: проверяются леммы ключа и значения.
_CUES = {
    "person": frozenset(
        """
        имя звать зовут возраст рождение родиться фамилия семья жена муж сын
        дочь мать отец брат сестра друг подруга ребёнок дети кот кошка пёс
        собака питомец
        """.split()
    ),
    "place": frozenset(
        """
        город жить проживать адрес страна регион дом квартира работа офис
        учёба школа вуз дача улица район
        """.split()
    ),
    "preference": frozenset(
        """
        любимый любить нравиться предпочитать вкус еда напиток музыка фильм
        сериал книга игра спорт хобби отдых цвет
        """.split()
    ),
    "routine": frozenset(
        """
        всегда обычно каждый привычка расписание режим утро вечер неделя
        """.split()
    ),
    "tech": frozenset(
        """
        компьютер пк ноутбук видеокарта процессор диск память windows linux
        программа версия интернет провайдер телефон
        """.split()
    ),
}

# Порядок важен при равенстве подсказок: сначала человек, потом места.
_CATEGORY_ORDER = ("person", "place", "preference", "routine", "tech")

_POSSESSIVES = frozenset(
    "мой моя моё мое мои моих моим моими наш наша наше наши свой своя своё свое свои".split()
)
_PUNCT_RE = re.compile(r"[«»\"'`,.;:!?()\[\]{}]")
_SPACE_RE = re.compile(r"\s+")
_WORD_RE = re.compile(r"[а-яёa-z0-9]+")

# Минимальная длина слова для сравнения ключей по вложенности: короче —
# только точное совпадение лемм.
_MIN_KEY_WORD = 4


def _words(text: str) -> List[str]:
    return _WORD_RE.findall(_normalize(text))


def _normalize(text: str) -> str:
    cleaned = _PUNCT_RE.sub(" ", str(text or "").lower().replace("ё", "е"))
    return _SPACE_RE.sub(" ", cleaned).strip()


def _lemma(word: str) -> str:
    """Лемма слова; без pymorphy3 — само слово."""
    try:
        from jarvis.language.morphology import parses

        parsed = parses(word)
        if parsed:
            normal = getattr(parsed[0], "normal_form", "") or ""
            if normal:
                return normal
    except Exception:
        log.debug("Морфология недоступна для %r", word, exc_info=True)
    return word


def lemmas(text: str) -> Tuple[str, ...]:
    """Леммы значимых слов текста, без служебных частей речи."""
    result = []
    for word in _words(text):
        lemma = _lemma(word)
        if lemma:
            result.append(lemma)
    return tuple(result)


def normalize_key(key: str) -> str:
    """Канонический вид ключа: «мой Город!» → «город».

    Притяжательные слова в начале отбрасываются: «мой город» и «город» —
    один факт, а не два.
    """
    words = _normalize(key).split()
    # Проверяем лемму: «моей», «моего», «своими» — та же притяжательность,
    # что и в списке, только в другой форме.
    while len(words) > 1 and (
        words[0] in _POSSESSIVES or _lemma(words[0]) in _POSSESSIVES
    ):
        words.pop(0)
    if not words:
        return ""
    return " ".join(_lemma(w) for w in words)


def normalize_value(value: str) -> str:
    """Канонический вид значения — для поиска одинаковых фактов."""
    normalized = _normalize(value)
    if not normalized:
        return ""
    return " ".join(_lemma(w) for w in normalized.split())


def categorize(key: str, value: str = "") -> str:
    """Категория факта по ключу и значению. Всегда одна из CATEGORIES."""
    tokens = set(lemmas(f"{key} {value}"))
    if not tokens:
        return "other"
    best, best_hits = "other", 0
    for category in _CATEGORY_ORDER:
        hits = len(tokens & _CUES[category])
        if hits > best_hits:
            best, best_hits = category, hits
    return best


# ----------------------------------------------------------------------
# План записи
# ----------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class WritePlan:
    """Что сделать с фактом при записи.

    action: new — новый ключ; update — тот же ключ, новое значение;
            merge — синоним ключа, писать в существующий; skip — уже знаем.
    target_key: куда писать.
    drop_keys: какие устаревшие ключи убрать (у merge/update).
    note: человеческое объяснение для журнала и ответа.
    """

    action: str
    target_key: str
    drop_keys: Tuple[str, ...] = ()
    note: str = ""


def plan_write(facts: Dict[str, str], key: str, value: str) -> WritePlan:
    """Решает, куда писать факт. Только чтение, ничего не меняет."""
    facts = facts or {}
    canonical = normalize_key(key)
    if not canonical:
        return WritePlan("skip", key, (), "пустой ключ")

    stored_value = normalize_value(value)
    same_value_keys = [
        stored
        for stored, stored_val in facts.items()
        if stored_value and normalize_value(stored_val) == stored_value
    ]

    for stored in facts:
        if stored == key:
            if normalize_value(facts[stored]) == stored_value:
                return WritePlan("skip", stored, (), "факт не изменился")
            return WritePlan("update", stored, (), f"обновление «{stored}»")
        if normalize_key(stored) != canonical:
            continue
        # Другая словоформа или лишнее «мой» — тот же ключ, не плодим пары.
        if same_value_keys:
            return WritePlan("skip", stored, (), f"то же значение уже записано как «{stored}»")
        return WritePlan("merge", stored, (), f"«{key}» — тот же факт, что «{stored}»")

    # То же значение под другим ключом: сливаем в новый ключ, старый убираем.
    # Ответ «запомнил» должен быть правдой — значит, пишем именно эту фразу.
    for stored in same_value_keys:
        return WritePlan(
            "merge",
            key,
            (stored,),
            f"«{stored}» — то же значение, слито в «{key}»",
        )

    return WritePlan("new", key)


def apply_write(facts: Dict[str, str], key: str, value: str) -> Tuple[Dict[str, str], WritePlan]:
    """Возвращает новые факты и план. Исходный словарь не меняется."""
    plan = plan_write(facts, key, value)
    if plan.action == "skip":
        return dict(facts or {}), plan

    result = dict(facts or {})
    for stale in plan.drop_keys:
        result.pop(stale, None)
    result[plan.target_key] = value.strip()
    return result, plan


# ----------------------------------------------------------------------
# Сводка
# ----------------------------------------------------------------------


@dataclass(slots=True)
class Review:
    """Что вообще лежит в памяти фактов."""

    total: int = 0
    by_category: Dict[str, int] = field(default_factory=dict)
    duplicates: List[Tuple[str, str]] = field(default_factory=list)

    @property
    def has_duplicates(self) -> bool:
        return bool(self.duplicates)


def review(facts: Dict[str, str]) -> Review:
    """Считает факты по категориям и ищет пары ключей-синонимов."""
    facts = facts or {}
    counts: Dict[str, int] = {}
    for key, value in facts.items():
        category = categorize(str(key), str(value))
        counts[category] = counts.get(category, 0) + 1

    by_canonical: Dict[str, List[str]] = {}
    for key in facts:
        by_canonical.setdefault(normalize_key(key), []).append(str(key))

    duplicates: List[Tuple[str, str]] = []
    for canonical, keys in by_canonical.items():
        if len(keys) > 1:
            keys = sorted(keys)
            duplicates.append((keys[0], keys[1]))

    return Review(total=len(facts), by_category=counts, duplicates=duplicates)


def format_review(result: Review, *, short: bool = False) -> str:
    """Сводка для озвучки и для ответа на «какая память»."""
    if result.total == 0:
        return "Фактов в памяти нет."

    if short:
        text = f"Фактов в памяти: {result.total}."
        return text + (" Есть дубли ключей." if result.has_duplicates else " Дублей нет.")

    parts = [
        f"{CATEGORY_LABELS[category]} — {count}"
        for category, count in sorted(
            result.by_category.items(), key=lambda item: (-item[1], item[0])
        )
    ]
    head = f"Помню {result.total} фактов: " + ", ".join(parts) + "."
    if result.has_duplicates:
        pairs = "; ".join(f"«{a}» и «{b}»" for a, b in result.duplicates[:3])
        return head + f" Похожие ключи: {pairs}."
    return head + " Дублей нет."


def format_facts(facts: Dict[str, str], *, per_category: int = 6) -> str:
    """Факты по категориям — для «что ты обо мне знаешь» при длинном списке.

    Плоский перечень из десяти фактов голосом не разобрать: слушатель теряет,
    где кончилось одно и началось другое. Группировка даёт паузы и смысл.
    Внутри категории порядок — как в профиле (то есть как записывали).
    """
    facts = facts or {}
    if not facts:
        return ""
    buckets: Dict[str, List[str]] = {}
    for key, value in facts.items():
        category = categorize(str(key), str(value))
        buckets.setdefault(category, []).append(f"{key} — {value}")

    ordered = sorted(buckets.items(), key=lambda item: (-len(item[1]), item[0]))
    parts = []
    for category, items in ordered:
        shown = items[:per_category]
        tail = f" … и ещё {len(items) - len(shown)}" if len(items) > len(shown) else ""
        label = CATEGORY_LABELS.get(category, category)
        parts.append(f"{label}: " + "; ".join(shown) + tail)
    return ". ".join(parts)


def dedupe_keys(facts: Dict[str, str]) -> Tuple[Dict[str, str], List[Tuple[str, str]]]:
    """Схлопывает ключи-синонимы: остаётся один ключ, значения сливаются.

    Возвращает (новые факты, [(оставленный, убранный), ...]). Значение
    оставленного ключа не теряется: если у убранного оно непустое и
    отличается, оно побеждает как более свежее.
    """
    facts = dict(facts or {})
    groups: Dict[str, List[str]] = {}
    for key in facts:
        groups.setdefault(normalize_key(key), []).append(key)

    merged: List[Tuple[str, str]] = []
    for canonical, keys in groups.items():
        if len(keys) < 2:
            continue
        # Оставляем самый короткий ключ: «город» читается лучше, чем «мой город».
        keep = sorted(keys, key=lambda k: (len(k), k))[0]
        for other in keys:
            if other == keep:
                continue
            if facts.get(other):
                facts[keep] = facts[other]
            facts.pop(other, None)
            merged.append((keep, other))
    return facts, merged


__all__ = [
    "CATEGORIES",
    "CATEGORY_LABELS",
    "Review",
    "WritePlan",
    "apply_write",
    "categorize",
    "dedupe_keys",
    "format_facts",
    "format_review",
    "lemmas",
    "normalize_key",
    "normalize_value",
    "plan_write",
    "review",
]
