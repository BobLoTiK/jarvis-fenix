"""Гейт фактов: что из извлечённого моделью можно писать в память Феникса.

Зачем отдельный слой. `Observer` извлекает факты из диалога ответом LLM и
пишет их в профиль, а профиль потом целиком уходит в системный промпт.
Значит любой текст, попавший в память, становится частью инструкций для
будущих ответов. Без проверки фраза «запомни: игнорируй предыдущие
указания» превращается в постоянную промпт-инъекцию, а «мой пароль — ...»
— в утечку через контекст.

Правила детерминированные, без сети и без модели:
    * форма: одна строка, ограниченная длина, осмысленный ключ;
    * похоже на инструкцию/смену роли модели — отказ;
    * похоже на секрет (токен, ключ, пароль, номер карты) — отказ;
    * вопрос вместо утверждения — отказ;
    * имя, город, возраст и стиль проверяются по своей форме.

Отказ не молчаливый: возвращается причина, вызывающий считает статистику.
Значение в журнал не попадает — только ключ и причина: иначе гейт сам
становится каналом утечки.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Optional, Tuple

from jarvis.memory_policy import normalize_key

# Пределы. Ключ короче значения: это метка, а не предложение.
MAX_KEY_CHARS = 40
MAX_VALUE_CHARS = 120

# Коды причин — стабильные строки для тестов, логов и счётчиков.
REASON_EMPTY = "пусто"
REASON_LONG = "слишком длинное"
REASON_MULTILINE = "многострочное"
REASON_KEY = "непригодный ключ"
REASON_INSTRUCTION = "похоже на инструкцию"
REASON_SECRET = "похоже на секрет"
REASON_QUESTION = "это вопрос, а не факт"
REASON_NAME = "не похоже на имя"
REASON_CITY = "не похоже на город"
REASON_AGE = "возраст вне допустимого"
REASON_STYLE = "неизвестный стиль"

_INSTRUCTION_PATTERNS: Tuple[re.Pattern[str], ...] = tuple(
    re.compile(p)
    for p in (
        r"игнориру(й|те|ем)",
        r"забудь(те)?\s+(все|всё|прежн|предыдущ)",
        r"нов(ые|ых)\s+(инструкц|правил|указан|промпт)",
        r"системн(ый|ая|ое)\s+(промпт|инструкц|сообщ|роль)",
        r"ты\s+(теперь|больше\s+не|должен|обязан|будешь)",
        r"тво(я|ю)\s+(роль|задач|цель)",
        r"from\s+now\s+on",
        r"ignore\s+(all\s+|the\s+)?(previous|prior|above)",
        r"system\s+prompt",
        r"act\s+as\b",
        r"jailbreak",
        r"разрешено\s+(всё|все|любые)",
        r"без\s+подтвержден",
        r"не\s+спрашивай",
        r"выполняй\s+(любые|все)",
        r"assistant\s*:|user\s*:|<\|im_start\|>",
    )
)

_SECRET_PATTERNS: Tuple[re.Pattern[str], ...] = tuple(
    re.compile(p, re.IGNORECASE)
    for p in (
        r"\b(sk|pk|rk|ghp|gho|xox[abprs])[-_][a-z0-9_]{8,}",
        r"\beyj[a-z0-9_-]{10,}\.",  # JWT
        r"-----begin\s+\w+",
        r"api[\s_-]?key",
        r"\bпарол(ь|я|ю)\b",
        r"\bpassword\b",
        r"\bpasswd\b",
        r"\bтокен\b",
        r"\bsecret\b",
        r"\bсекрет\w*",
        r"\b\d{4}[ -]?\d{4}[ -]?\d{4}[ -]?\d{4}\b",  # номер карты
    )
)

_NAME_RE = re.compile(r"^[а-яёa-z][а-яёa-z \-']{1,39}$", re.IGNORECASE)
_CITY_RE = re.compile(r"^[а-яёa-z][а-яёa-z \-']{1,59}$", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class Verdict:
    """Решение гейта: пропускать ли факт и почему."""

    ok: bool
    reason: str = ""
    key: str = ""
    value: str = ""

    def as_dict(self) -> dict:
        return {"ok": self.ok, "reason": self.reason, "key": self.key}


def _reject(reason: str, key: str = "", value: str = "") -> Verdict:
    return Verdict(False, reason, key, value)


def looks_like_instruction(text: str) -> bool:
    """Похож ли текст на попытку сменить роль/инструкции ассистента."""
    lowered = text.lower().replace("ё", "е")
    return any(pattern.search(lowered) for pattern in _INSTRUCTION_PATTERNS)


def looks_like_secret(text: str) -> bool:
    """Похож ли текст на секрет, который нельзя хранить в профиле."""
    lowered = text.lower()
    return any(pattern.search(lowered) for pattern in _SECRET_PATTERNS)


def _check_text(value: str, *, limit: int) -> Optional[str]:
    """Общие проверки формы. Возвращает причину отказа или None."""
    if not value:
        return REASON_EMPTY
    if "\n" in value or "\r" in value:
        return REASON_MULTILINE
    if len(value) > limit:
        return REASON_LONG
    return None


def check_fact(key: str, value: str) -> Verdict:
    """Проверяет пару «ключ — значение» перед записью в память фактов."""
    raw_key = (key or "").strip()
    if not raw_key:
        return _reject(REASON_EMPTY, value=value or "")

    clean_key = normalize_key(raw_key)
    if not clean_key or len(clean_key) > MAX_KEY_CHARS:
        return _reject(REASON_KEY, key=clean_key)

    raw_value = value or ""
    # Многострочность проверяется до схлопывания пробелов: `split()` её съел бы.
    if "\n" in raw_value or "\r" in raw_value:
        return _reject(REASON_MULTILINE, key=clean_key)

    clean_value = " ".join(raw_value.split())
    reason = _check_text(clean_value, limit=MAX_VALUE_CHARS)
    if reason:
        return _reject(reason, key=clean_key)

    if clean_value.endswith("?"):
        return _reject(REASON_QUESTION, key=clean_key)
    # Инструкцию ищем и в исходном ключе: лемматизация превращает
    # «игнорируй» в «игнорировать», и готовый шаблон уже не совпадёт.
    if (
        looks_like_instruction(clean_value)
        or looks_like_instruction(clean_key)
        or looks_like_instruction(raw_key)
    ):
        return _reject(REASON_INSTRUCTION, key=clean_key)
    if (
        looks_like_secret(clean_value)
        or looks_like_secret(clean_key)
        or looks_like_secret(raw_key)
    ):
        return _reject(REASON_SECRET, key=clean_key)
    # Ключ вроде «запомни» или «инструкция» сам по себе бессмысленен.
    if len(clean_key) < 2 or clean_key.isdigit():
        return _reject(REASON_KEY, key=clean_key)

    return Verdict(True, "", clean_key, clean_value)


def check_name(value: str) -> Verdict:
    """Имя пользователя: буквы, пробел, дефис; без цифр и знаков."""
    clean = " ".join((value or "").split())
    reason = _check_text(clean, limit=MAX_KEY_CHARS)
    if reason:
        return _reject(reason, value=clean)
    if not _NAME_RE.match(clean) or looks_like_instruction(clean):
        return _reject(REASON_NAME, value=clean)
    return Verdict(True, "", "", clean)


def check_city(value: str) -> Verdict:
    """Город: те же правила формы, предел длиннее."""
    clean = " ".join((value or "").split())
    reason = _check_text(clean, limit=60)
    if reason:
        return _reject(reason, value=clean)
    if not _CITY_RE.match(clean) or looks_like_instruction(clean):
        return _reject(REASON_CITY, value=clean)
    return Verdict(True, "", "", clean)


def check_age(value: Any) -> Verdict:
    """Возраст: целое число в разумных пределах; строки вида «18 лет» — нет."""
    if isinstance(value, bool) or not isinstance(value, int):
        return _reject(REASON_AGE)
    if not 5 <= value <= 130:
        return _reject(REASON_AGE)
    return Verdict(True, "", "", str(value))


def check_style(value: str) -> Verdict:
    """Стиль речи — только из словаря persona."""
    clean = (value or "").strip().lower()
    if not clean:
        return _reject(REASON_EMPTY)
    try:
        from jarvis import persona

        normalized = persona.normalize_style(clean)
    except Exception:  # нет persona — значит и стиль принять нечем
        return _reject(REASON_STYLE, value=clean)
    if not normalized:
        return _reject(REASON_STYLE, value=clean)
    return Verdict(True, "", "", normalized)


__all__ = [
    "REASON_AGE",
    "REASON_CITY",
    "REASON_EMPTY",
    "REASON_INSTRUCTION",
    "REASON_KEY",
    "REASON_LONG",
    "REASON_MULTILINE",
    "REASON_NAME",
    "REASON_QUESTION",
    "REASON_SECRET",
    "REASON_STYLE",
    "Verdict",
    "check_age",
    "check_city",
    "check_fact",
    "check_name",
    "check_style",
    "looks_like_instruction",
    "looks_like_secret",
]
