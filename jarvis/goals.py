"""Цели пользователя: короткий список того, что он решил сделать.

Цель — не факт: факт («я живу в Казани») остаётся знанием о человеке, а
цель («доделать отчёт») — незавершённое действие, у которого бывает
закрытие. Поэтому цели живут отдельным ключом профиля `goals`, а не в
`facts`, чтобы «память фактов» не превращалась в список дел.

Список короткий и словесный: голосом удобно продиктовать три-пять пунктов,
а не вести проектное планирование. Закрытая цель не удаляется сразу — у неё
появляется отметка времени, и «какие цели» может честно сказать, сколько
закрыто, не показывая их в открытом списке.
"""

import logging
import re
import time

log = logging.getLogger("jarvis.goals")

MAX_GOALS = 30
"""Больше не храним: голосовой список из тридцати пунктов уже не список."""

MAX_TEXT = 200
"""Длина одной цели. Длиннее — уже не «пункт», а заметка."""

_ORDER_WORDS = {
    "перв": 1,
    "втор": 2,
    "трет": 3,
    "четверт": 4,
    "пят": 5,
    "шест": 6,
    "седьм": 7,
    "восьм": 8,
    "девят": 9,
    "десят": 10,
}


def _norm(text: str) -> str:
    """Сравнительный вид цели: регистр, ё и лишняя пунктуация не важны."""
    text = (text or "").strip().lower().replace("ё", "е")
    text = re.sub(r"[\s,;:—–-]+", " ", text)
    return text.strip(" .!?…")


def _clean(text: str) -> str:
    """Вид для хранения: без мусорной пунктуации по краям, длина ограничена."""
    return (text or "").strip().strip(" ").strip(" .,!?…—–-")[:MAX_TEXT]


def _as_float(value) -> float:
    try:
        return float(value or 0.0)
    except (TypeError, ValueError):
        return 0.0


def all_goals() -> list[dict]:
    """Все цели из профиля, включая закрытые. Битые записи отбрасываются."""
    from jarvis import profile

    raw = profile.get("goals")
    if not isinstance(raw, list):
        return []
    goals = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        text = _clean(str(item.get("text") or ""))
        if not text:
            continue
        goals.append({
            "text": text,
            "created": _as_float(item.get("created")),
            "closed": _as_float(item.get("closed")),
        })
    return goals[:MAX_GOALS]


def open_goals(goals: list[dict] | None = None) -> list[dict]:
    """Только незакрытые цели, в порядке добавления."""
    items = all_goals() if goals is None else goals
    return [goal for goal in items if not goal["closed"]]


def _save(goals: list[dict]) -> bool:
    """Атомарная запись через профиль. False — не подтверждаем успех."""
    from jarvis import profile

    return profile.mutate("goals", lambda _old: goals)


def add(text: str) -> tuple[dict | None, str]:
    """Добавляет цель. Возвращает (цель, причина), причина — для ответа.

    Причины: `added`, `empty`, `duplicate`, `limit`, `error`.
    """
    clean = _clean(text)
    if not clean:
        return None, "empty"
    goals = all_goals()
    if any(not goal["closed"] and _norm(goal["text"]) == _norm(clean) for goal in goals):
        # Не плодим одинаковые открытые цели: «цель доделать отчёт» дважды —
        # это одна цель, а не две.
        existing = next(
            goal for goal in goals
            if not goal["closed"] and _norm(goal["text"]) == _norm(clean)
        )
        return existing, "duplicate"
    if len(open_goals(goals)) >= MAX_GOALS:
        return None, "limit"
    goal = {"text": clean, "created": time.time(), "closed": 0.0}
    goals.append(goal)
    if not _save(goals):
        return None, "error"
    return goal, "added"


def close(number: int) -> tuple[dict | None, str]:
    """Закрывает цель по номеру в открытом списке.

    Причины: `closed`, `missing`, `error`. `missing` — нет такой открытой
    цели, и это не ошибка записи: голос должен честно сказать «не нашла».
    """
    goals = all_goals()
    opened = open_goals(goals)
    if not 1 <= number <= len(opened):
        return None, "missing"
    target = opened[number - 1]
    for goal in goals:
        if goal is target:
            goal["closed"] = time.time()
    if not _save(goals):
        return None, "error"
    return target, "closed"


def remove(number: int) -> tuple[dict | None, str]:
    """Удаляет цель по номеру в открытом списке, не закрывая её.

    Причины: `removed`, `missing`, `error`.
    """
    goals = all_goals()
    opened = open_goals(goals)
    if not 1 <= number <= len(opened):
        return None, "missing"
    target = opened[number - 1]
    rest = [goal for goal in goals if goal is not target]
    if not _save(rest):
        return None, "error"
    return target, "removed"


def parse_number(token: str, total: int = 0) -> int | None:
    """Номер цели из «2», «вторую», «последнюю». None — не разобрали."""
    token = _norm(token)
    if not token:
        return None
    if token.isdigit():
        return int(token)
    if token.startswith(("последн", "крайн")):
        return total or None
    for stem, value in _ORDER_WORDS.items():
        if token.startswith(stem):
            return value
    return None


def format_list(goals: list[dict] | None = None, limit: int = 10) -> str:
    """Ответ на «какие цели»: открытые с номерами и счёт закрытых."""
    items = all_goals() if goals is None else goals
    opened = open_goals(items)
    closed = len(items) - len(opened)
    if not opened:
        if closed:
            return f"Открытых целей нет. Закрыто: {closed}."
        return "Открытых целей нет. Скажи: «цель — доделать отчёт»."
    shown = opened[:limit]
    parts = "; ".join(f"{i}) {goal['text']}" for i, goal in enumerate(shown, 1))
    tail = ""
    if len(opened) > len(shown):
        tail = f" … и ещё {len(opened) - len(shown)}."
    suffix = f" Закрыто: {closed}." if closed else ""
    return f"Цели: {parts}.{tail}{suffix}"


def format_short(goals: list[dict] | None = None) -> str:
    """Хвост для сводки: «цели: 2 из 3 открыты»."""
    items = all_goals() if goals is None else goals
    opened = open_goals(items)
    if not items:
        return "Целей нет."
    return f"Цели: открыто {len(opened)} из {len(items)}."
