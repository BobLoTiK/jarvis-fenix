"""Taint-метки данных и политика стоков для Феникса.

Идея и набор понятий адаптированы из open-jarvis/OpenJarvis,
`security/taint.py` (Apache-2.0): метки на данных, таблица «какому стоку
какие метки нести нельзя», обязательная причина при снятии метки. Отличие:
наши метки нужны не абстрактной песочнице, а конкретным стокам Феникса —
поиску в браузере, вводу текста, облачному запросу, — и подключаются в
двух точках исполнения (`intents/execute.py`, `cloud_llm.py`).

Правила:
    * метка — свойство текста, а не «настроение» вызывающего кода;
    * запрет задаётся таблицей `SINK_POLICY`, а не разбросанными if;
    * снятие метки (`declassify`) требует причины и попадает в журнал;
    * ошибка проверки — отказ, а не проход: лучше не выполнить действие,
      чем отправить секрет наружу;
    * в события шины не уходит сам текст — только сток, метки и решение.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, FrozenSet, Iterable, Mapping, Tuple

from jarvis import eventbus

log = logging.getLogger("jarvis.taint")


class Label(str, Enum):
    """Метки данных. Значение — то, что попадает в журнал и события."""

    SECRET = "secret"           # ключи, токены, пароли
    PII = "pii"                 # телефон, почта, номер карты
    EXTERNAL = "external"       # пришло из сети/чужой программы
    USER_PRIVATE = "user_private"  # профиль и личные факты (ставится вручную)


# Узкие шаблоны секретов: только то, что действительно похоже на ключ.
# Слова «пароль»/«token» сами по себе не метка — они есть в промптах и в
# обычной речи, а красный флаг на каждом таком слове ломал бы ответы.
_SECRET_PATTERNS: Tuple[re.Pattern[str], ...] = tuple(
    re.compile(p, re.IGNORECASE)
    for p in (
        r"\b(?:sk|pk|rk|ghp|gho|ghs|xox[abprs]|akia)[-_][a-z0-9_\-]{8,}",
        r"\beyj[a-z0-9_\-]{8,}\.[a-z0-9_\-]{8,}\.",
        r"-----begin [a-z ]+-----",
        r"(?:password|passwd|пароль)\s*[:=]\s*\S{3,}",
    )
)

_PII_PATTERNS: Tuple[re.Pattern[str], ...] = tuple(
    re.compile(p, re.IGNORECASE)
    for p in (
        r"\b\d{4}[ -]?\d{4}[ -]?\d{4}[ -]?\d{4}\b",          # карта
        r"(?<!\d)(?:\+7|8|7)[\s\-()]?\d{3}[\s\-()]?\d{3}[\s\-]?\d{2}[\s\-]?\d{2}(?!\d)",  # телефон
        r"\b[\w.+-]+@[\w-]+\.[a-zа-я]{2,}\b",                  # почта
    )
)

_EXTERNAL_PATTERNS: Tuple[re.Pattern[str], ...] = tuple(
    re.compile(p, re.IGNORECASE) for p in (r"https?://[^\s]+", r"\bwww\.[^\s]+")
)

# Стоки: действие → метки, которые ему нельзя нести. Таблица читается
# глазами и меняется в одном месте. Действия вне таблицы стоками не считаются.
SINK_POLICY: Dict[str, FrozenSet[Label]] = {
    # Поиск уходит в браузер: ключ в строке запроса — утечка наружу.
    "search": frozenset({Label.SECRET}),
    "open_site": frozenset({Label.SECRET}),
    # Ввод текста в чужие окна: секрет попадёт в чужое приложение.
    "type_text": frozenset({Label.SECRET}),
    # Имя файла и буфер обмена видны другим программам.
    "create_file": frozenset({Label.SECRET}),
    "clipboard_copy_last": frozenset({Label.SECRET}),
}

MESSAGE_SECRET = (
    "Не выполняю: в команде похоже на секрет — ключ, токен или пароль. "
    "Скажи ещё раз без него."
)
MESSAGE_GUARD_FAILED = (
    "Не выполняю: проверка безопасности не сработала. "
    "Повтори позже, если команда нужна."
)


@dataclass(frozen=True, slots=True)
class TaintSet:
    """Набор меток. Неизменяемый: объединение возвращает новый набор."""

    labels: FrozenSet[Label] = field(default_factory=frozenset)

    def __bool__(self) -> bool:
        return bool(self.labels)

    def __contains__(self, label: Label) -> bool:
        return label in self.labels

    def __or__(self, other: "TaintSet") -> "TaintSet":
        return TaintSet(self.labels | other.labels)

    def union(self, other: "TaintSet") -> "TaintSet":
        return self | other

    def names(self) -> Tuple[str, ...]:
        return tuple(sorted(label.value for label in self.labels))

    @classmethod
    def of(cls, *labels: Label) -> "TaintSet":
        return cls(frozenset(labels))


EMPTY = TaintSet()

MASK = "[скрыто]"


def mask_secrets(text: str) -> Tuple[TaintSet, str]:
    """Маскирует секреты и возвращает метки — для `boundary.SecretScanner`."""
    if not text:
        return EMPTY, text or ""
    masked = text
    hit = False
    for pattern in _SECRET_PATTERNS:
        masked, count = pattern.subn(MASK, masked)
        if count:
            hit = True
    labels = TaintSet(frozenset({Label.SECRET})) if hit else EMPTY
    return labels, masked



def detect(text: str) -> TaintSet:
    """Метки по тексту. Пустая строка — пустой набор, без исключений."""
    if not text:
        return EMPTY
    found = set()
    for pattern in _SECRET_PATTERNS:
        if pattern.search(text):
            found.add(Label.SECRET)
            break
    for pattern in _PII_PATTERNS:
        if pattern.search(text):
            found.add(Label.PII)
            break
    for pattern in _EXTERNAL_PATTERNS:
        if pattern.search(text):
            found.add(Label.EXTERNAL)
            break
    return TaintSet(frozenset(found))


@dataclass(frozen=True, slots=True)
class Decision:
    """Решение о стоке: можно ли отправлять данные и что сказать вслух."""

    allow: bool
    reason: str = ""
    message: str = ""


def check_sink(action: str, text: str) -> Decision:
    """Проверяет текст против политики конкретного стока.

    Действие не из таблицы — не сток, пропускаем. Действие из таблицы с
    запрещённой меткой — отказ с человеческим объяснением.
    """
    forbidden = SINK_POLICY.get(action)
    if forbidden is None:
        return Decision(True)
    labels = detect(text)
    hit = labels.labels & forbidden
    if not hit:
        return Decision(True)
    return Decision(False, "secret_in_sink", MESSAGE_SECRET)


def guard_action(action: str, values: Mapping[str, str]) -> Decision:
    """Проверка аргументов действия перед исполнением.

    Любая ошибка самой проверки — отказ (fail-closed) и событие в шину:
    молчаливого прохода при сломанном гейте быть не должно.
    """
    text = " ".join(str(value) for value in values.values() if value)
    try:
        decision = check_sink(action, text)
    except Exception:
        log.exception("Taint: проверка стока %r сломалась", action)
        publish_alert(destination=f"action:{action}", action="block", labels=())
        return Decision(False, "guard_error", MESSAGE_GUARD_FAILED)
    if not decision.allow:
        publish_alert(
            destination=f"action:{action}",
            action="block",
            labels=detect(text).names(),
        )
    return decision


def declassify(labels: TaintSet, reason: str) -> TaintSet:
    """Снимает метки с обязательной причиной.

    Нужен для осознанных исключений (например, пользователь сам просит
    отправить свой номер). Причина не может быть пустой: снятие метки без
    объяснения — это и есть обход защиты.
    """
    if not (reason or "").strip():
        raise ValueError("declassify требует причину")
    log.info("Taint: метки сняты %s — причина: %s", labels.names(), reason.strip())
    return EMPTY


def publish_alert(*, destination: str, action: str, labels: Iterable[str]) -> None:
    """Событие безопасности. Текст не передаётся — только сток и метки."""
    eventbus.publish(
        eventbus.EventType.SECURITY_ALERT,
        {
            "destination": destination,
            "action": action,
            "labels": tuple(labels),
        },
    )


__all__ = [
    "EMPTY",
    "MASK",
    "Decision",
    "Label",
    "MESSAGE_GUARD_FAILED",
    "MESSAGE_SECRET",
    "SINK_POLICY",
    "TaintSet",
    "check_sink",
    "declassify",
    "detect",
    "guard_action",
    "mask_secrets",
    "publish_alert",
]
