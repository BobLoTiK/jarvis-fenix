"""Поиск по своей истории разговоров — точный, а не семантический.

Зачем отдельный модуль: векторная память (`vectormem`) ищет «по смыслу» и
работает по фактам. На вопрос «а где мы это обсуждали» нужен другой ответ —
в каком месте диалога это было и что именно было сказано. Это поиск по
факту: точные слова, роль, позиция в истории.

Источник — файлы профилей `profiles/<имя>/dialog.json`. Ничего не
индексируется заранее и никуда не отправляется: чтение локальных файлов.
История ограничена памятью профиля (по умолчанию 500 сообщений), поэтому
ответ честно сообщает, если ничего не найдено в сохранившемся.

Русская морфология: слова запроса лемматизируются нашим
`jarvis.language.morphology` (pymorphy3 уже в зависимостях), сообщения
сравниваются по префиксу — так «драйвер» находит «драйверами», а полный
морфологический разбор каждого сообщения не нужен (скорость важнее).
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, List, Optional, Sequence, Set, Tuple

from jarvis import profile as _profile

log = logging.getLogger("jarvis.history")

# Сколько символов сообщения показывать в ответе (озвучка не любит простыни).
SNIPPET_CHARS = 160

# Минимальная длина слова для префиксного сравнения. Короче — сравниваем
# только точно, иначе «про» начнёт находить «проблему».
MIN_PREFIX = 4

# Слова, которые не несут смысла в поиске: они есть почти в каждом сообщении
# и только размывают оценку.
_STOPWORDS = frozenset(
    """
    и а но или же бы то так вот как что это этот эта эти этих тот та те
    по за из от до для на в во не ни мы вы ты я он она оно они все всё
    еще ещё уже был была было были есть мне меня тебе тебя нам вас их его ее
    мой моя мое мои твой твоя там тут про об обо при над под без через
    пожалуйста
    """.split()
)

_WORD_RE = re.compile(r"[а-яёa-z0-9]+")


@dataclass(frozen=True, slots=True)
class Hit:
    """Найденное сообщение."""

    profile: str
    index: int
    role: str
    text: str
    score: float

    @property
    def is_user(self) -> bool:
        return self.role == "user"


def _normalize(text: str) -> str:
    return (
        str(text or "")
        .lower()
        .replace("ё", "е")
        .replace("«", " ")
        .replace("»", " ")
        .replace("\u00ad", "")
    )


def tokens(text: str) -> List[str]:
    """Значимые слова текста. Односимвольные и служебные отбрасываем."""
    words = _WORD_RE.findall(_normalize(text))
    return [w for w in words if len(w) > 1 and w not in _STOPWORDS]


def _lemma(word: str) -> str:
    """Лемма слова запроса. Без pymorphy3 — префикс как запасной вариант."""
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


def query_terms(text: str) -> List[str]:
    """Термы запроса: значимые слова плюс их леммы (без дублей)."""
    terms: List[str] = []
    seen: Set[str] = set()
    for word in tokens(text):
        for term in (word, _lemma(word)):
            if term and term not in seen:
                seen.add(term)
                terms.append(term)
    return terms


def _matches(term: str, word: str) -> bool:
    """Совпадение терма со словом: точно или по префиксу (для словоформ)."""
    if term == word:
        return True
    if len(term) < MIN_PREFIX or len(word) < MIN_PREFIX:
        return False
    return word.startswith(term) or term.startswith(word)


def _dialog_files(profiles: Optional[Sequence[str]] = None) -> List[Tuple[str, Path]]:
    """Файлы историй: сначала текущий профиль, потом остальные.

    Профили читаем через каталог, а не через приватные помощники `profile`:
    имя каталога и есть метка профиля.
    """
    base = _profile.PROFILES_DIR
    try:
        current_label = _profile.current()
    except Exception:
        current_label = ""

    found: List[Tuple[str, Path]] = []
    try:
        for path in base.glob("*/dialog.json"):
            found.append((path.parent.name, path))
    except OSError:
        log.debug("Каталог профилей недоступен: %s", base, exc_info=True)
        return []

    if profiles is not None:
        allowed = {_normalize(p) for p in profiles}
        found = [(label, path) for label, path in found if _normalize(label) in allowed]

    def sort_key(item: Tuple[str, Path]) -> Tuple[int, str]:
        label, _path = item
        return (0 if label == current_label else 1, label)

    return sorted(found, key=sort_key)


def _read_messages(path: Path) -> List[dict]:
    """Читает список сообщений. Битый файл — пустой список, без исключения."""
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError:
        return []
    if not raw.strip():
        return []
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, ValueError):
        log.warning("История %s не разобралась как JSON — пропускаю", path)
        return []
    if not isinstance(data, list):
        return []
    return [m for m in data if isinstance(m, dict)]


def _score(terms: List[str], message: dict, normalized_query: str) -> float:
    """Оценка: сколько термов запроса нашлось + совпадение фразы целиком."""
    content = _normalize(str(message.get("content") or ""))
    if not content:
        return 0.0
    words = tokens(content)
    if not words:
        return 0.0

    matched = 0
    for term in terms:
        if any(_matches(term, word) for word in words):
            matched += 1
    if not matched:
        return 0.0

    score = float(matched * 2)
    # Совпадение всей фразы — сильный сигнал, но не единственный.
    if len(terms) > 1 and normalized_query in content:
        score += 3.0
    # Вопрос пользователя важнее ответа ассистента: ищем «что я говорил».
    if message.get("role") == "user":
        score += 1.0
    return score


def search(
    query: str,
    *,
    limit: int = 5,
    profiles: Optional[Sequence[str]] = None,
    min_score: float = 1.0,
) -> List[Hit]:
    """Ищет сообщения по словам запроса. Свежие — выше при равной оценке."""
    terms = query_terms(query)
    if not terms:
        return []
    normalized_query = _normalize(" ".join(terms))

    hits: List[Hit] = []
    for label, path in _dialog_files(profiles):
        messages = _read_messages(path)
        total = len(messages)
        for index, message in enumerate(messages):
            score = _score(terms, message, normalized_query)
            if score < min_score:
                continue
            role = str(message.get("role") or "user")
            text = str(message.get("content") or "")
            # Позиция учитывается при равной оценке: свежее — важнее.
            freshness = (index / total) if total else 0.0
            hits.append(
                Hit(
                    profile=label,
                    index=index,
                    role=role,
                    text=text,
                    score=score + freshness,
                )
            )

    hits.sort(key=lambda h: (h.score, h.index), reverse=True)

    # Одинаковый текст — одно попадание: в истории часто повторяется одна и
    # та же реплика (ошибка LLM, приветствие), и пять её копий в ответе
    # выглядят как разные места.
    unique: List[Hit] = []
    seen_texts: Set[str] = set()
    for hit in hits:
        key = _normalize(hit.text)[:200]
        if key in seen_texts:
            continue
        seen_texts.add(key)
        unique.append(hit)

    if limit and limit > 0:
        return unique[:limit]
    return unique


def snippet(text: str, *, limit: int = SNIPPET_CHARS) -> str:
    """Короткая выжимка для озвучки: без переносов, с многоточием."""
    flat = " ".join(str(text or "").split())
    if len(flat) <= limit:
        return flat
    cut = flat[:limit].rsplit(" ", 1)[0] or flat[:limit]
    return cut.rstrip(",.;:—- ") + "…"


def _speak_role(role: str) -> str:
    return "Ты говорил" if role == "user" else "Я отвечал"


def _places_head(count: int) -> str:
    """«Нашёл одно место / 2 места / 5 мест» — без «Нашёл 2 мест»."""
    if count == 1:
        return "Нашёл одно место"
    word = "мест"
    try:
        from jarvis.language.morphology import noun_form

        word = noun_form("место", count, "accs")
    except Exception:
        log.debug("Падеж для «место» не посчитался", exc_info=True)
    return f"Нашёл {count} {word}"


def format_answer(query: str, hits: Iterable[Hit], *, shown: int = 2) -> str:
    """Ответ для озвучки: коротко, по-русски, без списков с разметкой."""
    items = list(hits)
    if not items:
        return f"В истории разговоров не нашёл ничего про «{snippet(query, limit=60)}»."

    limit = max(1, shown)
    parts = []
    for hit in items[:limit]:
        parts.append(f"{_speak_role(hit.role)}: «{snippet(hit.text)}»")

    head = _places_head(len(items))
    tail = "" if len(items) <= limit else f" Показал первые {limit} из {len(items)}."
    return f"{head}. " + ". ".join(parts) + "." + tail


def count_lines(query: str) -> int:
    """Сколько найдено — для тестов и диагностики."""
    return len(search(query, limit=0))


__all__ = [
    "Hit",
    "MIN_PREFIX",
    "SNIPPET_CHARS",
    "count_lines",
    "format_answer",
    "query_terms",
    "search",
    "snippet",
    "tokens",
]
