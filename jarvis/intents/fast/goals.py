"""Голосовые команды целей: добавить, показать, закрыть, убрать.

Обработчик стоит выше `tasks_fast`: «добавь цель доделать отчёт» — это
цель, а не задача списка, хотя по глаголу похоже на «добавь …». Глаголы
«закрой»/«удали» принадлежат задачам, поэтому цели перехватывают их только
тогда, когда в фразе действительно есть слово «цель».
"""

import re

from jarvis import goals

_GOAL_WORD = re.compile(r"\bцел(?:ь|и|ью)\b")

_CLOSE_VERBS = re.compile(
    r"^(?:закрой|закрыть|отметь|пометь|выполнил|выполнила|сделал|сделала|готово)\s+(.+)$"
)
_REMOVE_VERBS = re.compile(r"^(?:удали|убери|сними)\s+(.+)$")
_ADD_VERBS = re.compile(
    r"^(?:(?:добавь|запиши|поставь|внеси|новая|новую|моя)\s+)?цел(?:ь|и|ью)"
    r"\s*(?:[:\-—–]\s*)?(.*)$"
)


def _payload(match) -> str:
    return (match.group(1) or "").strip(" .,!?:;—–-")


def _slot(token: str) -> str:
    """«цель 2» и «последнюю цель» → то, что относится к номеру/тексту."""
    token = token.strip(" ,.!?:;—–-")
    token = re.sub(r"^цел(?:ь|и|ью)\b\s*", "", token)
    token = re.sub(r"\s+цел(?:ь|и|ью)$", "", token)
    return token.strip(" ,.!?:;—–-")


def goals_fast(handler, cmd: str) -> str | None:
    if re.search(r"(какие|мои)\s+цел", cmd) \
            or re.search(r"список\s+цел", cmd) \
            or re.search(r"что\s+у\s+меня\s+в\s+целях", cmd) \
            or cmd == "цели":
        return goals.format_list()

    # «цель 2 выполнена» — форма с глаголом в конце.
    m = re.match(r"^цел(?:ь|и)\s+(.+?)\s+(?:выполнена|выполнено|закрыта|сделана|готова)$", cmd)
    if m:
        return _close(_payload(m))

    m = _CLOSE_VERBS.match(cmd)
    if m:
        raw = m.group(1)
        if _GOAL_WORD.search(raw):
            return _close(_slot(raw))

    m = _REMOVE_VERBS.match(cmd)
    if m:
        raw = m.group(1)
        if _GOAL_WORD.search(raw):
            return _remove(_slot(raw))

    m = _ADD_VERBS.match(cmd)
    if m:
        text = _payload(m)
        if text:
            return _add(text)
        return "Какую цель записать? Скажи: «цель — доделать отчёт»."

    if re.match(r"^(?:добавь|запиши|поставь|внеси|новая|новую)\s+цел(?:ь|и|ью)$", cmd):
        return "Какую цель записать? Скажи: «цель — доделать отчёт»."

    return None


def _add(text: str) -> str:
    goal, reason = goals.add(text)
    if reason == "added":
        number = len(goals.open_goals())
        return f"Записал цель {number}: {goal['text']}."
    if reason == "duplicate":
        return f"Эта цель уже есть: {goal['text']}."
    if reason == "limit":
        return (f"Целей уже {goals.MAX_GOALS} — больше не храню. "
                "Закрой или убери что-нибудь.")
    if reason == "error":
        return "Не удалось сохранить цель. Изменение не подтверждено."
    return "Не расслышал цель. Повтори, пожалуйста."


def _close(token: str) -> str:
    total = len(goals.open_goals())
    number = goals.parse_number(token, total)
    if number is None:
        return _close_by_text(token)
    goal, reason = goals.close(number)
    if reason == "closed":
        left = len(goals.open_goals())
        tail = f" Осталось открытых: {left}." if left else " Открытых целей не осталось."
        return f"Цель {number} закрыта: {goal['text']}.{tail}"
    if reason == "error":
        return "Не удалось сохранить изменения целей. Закрытие не подтверждено."
    return f"Цели {number} в открытом списке нет. Открытых: {total}."


def _close_by_text(text: str) -> str:
    wanted = text.strip(" ,.:!?")
    if not wanted:
        return "Какую цель закрыть? Скажи номер: «закрой цель 2»."
    for number, goal in enumerate(goals.open_goals(), 1):
        if goal["text"].lower().startswith(wanted.lower()):
            closed, reason = goals.close(number)
            if reason == "closed":
                return f"Цель {number} закрыта: {closed['text']}."
            return "Не удалось сохранить изменения целей. Закрытие не подтверждено."
    return f"Цель «{wanted}» не нашла."


def _remove(token: str) -> str:
    total = len(goals.open_goals())
    number = goals.parse_number(token, total)
    if number is None:
        return "Какую цель убрать? Скажи номер: «удали цель 2»."
    goal, reason = goals.remove(number)
    if reason == "removed":
        left = len(goals.open_goals())
        return f"Убрал цель: {goal['text']}. Осталось открытых: {left}."
    if reason == "error":
        return "Не удалось сохранить изменения целей. Удаление не подтверждено."
    return f"Цели {number} в открытом списке нет. Открытых: {total}."
