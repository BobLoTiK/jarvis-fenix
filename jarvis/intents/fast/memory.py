"""Управление памятью диалога.

«короткая память» → memory_max = 40, llm_context_messages = 10
«обычная память»  → 100 / 20
«долгая память»   → 200 / 40
"""

import logging
import re

log = logging.getLogger("jarvis.intents")


def memory_fast(handler, cmd: str) -> str | None:
    if re.search(r"(коротк|быстр)\w*\s+память", cmd):
        handler.config.update({
            "memory_max": 40,
            "llm_context_messages": 10,
        })
        return "Память: короткая. 40 сообщений, контекст LLM — 10."

    if re.search(r"(обычн|стандартн|нормальн)\w*\s+память", cmd):
        handler.config.update({
            "memory_max": 100,
            "llm_context_messages": 20,
        })
        return "Память: обычная. 100 сообщений, контекст LLM — 20."

    if re.search(r"(долг|глубок)\w*\s+память", cmd):
        handler.config.update({
            "memory_max": 200,
            "llm_context_messages": 40,
        })
        return "Память: долгая. 200 сообщений, контекст LLM — 40."

    # «почисти память фактов» — схлопнуть старые ключи-синонимы.
    # Проверяется ДО сводки: иначе фраза попадёт в ветку «покажи факты».
    if re.search(r"(почист|привед)\w*\s+(в\s+порядок\s+)?память\s+факт", cmd):
        from jarvis import learning
        merged = learning.cleanup_facts()
        if merged:
            pairs = "; ".join(f"«{dropped}» → «{kept}»" for kept, dropped in merged[:3])
            return f"Почистил память фактов: объединил {len(merged)}. {pairs}."
        return "В памяти фактов дублей нет — чистить нечего."

    # «память фактов» / «покажи факты» — сводка по категориям.
    if re.search(r"(память\s+факт|покажи\s+факт|список\s+факт|факты\s+в\s+памят)", cmd):
        from jarvis import learning, memory_policy
        return memory_policy.format_review(memory_policy.review(learning.all_facts()))

    if (re.search(r"(какая|текущ)\w*\s+память", cmd)
            or cmd in {"какая память", "текущая память"}):
        mm = handler.config.get("memory_max", 100)
        lc = handler.config.get("llm_context_messages", 20)
        return (f"Память: {mm} сообщений, контекст LLM — {lc}."
                + _rag_status() + _facts_status() + _goals_status())

    return None


def _goals_status() -> str:
    """Хвост к ответу «какая память»: сколько целей открыто.

    Цели — не факты, но тоже память о том, что человек решил сделать, и
    искать их в ответе «какая память» законно. Молчим, если целей нет:
    пустая строка лучше, чем «Цели: 0».
    """
    try:
        from jarvis import goals
        if not goals.all_goals():
            return ""
        return " " + goals.format_short()
    except Exception:
        log.exception("Не удалось посчитать цели")
        return ""


def _facts_status() -> str:
    """Хвост к ответу «какая память»: сколько фактов помню и есть ли дубли."""
    try:
        from jarvis import learning, memory_policy
        review = memory_policy.review(learning.all_facts())
    except Exception:
        log.exception("Не удалось посчитать факты памяти")
        return ""
    return " " + memory_policy.format_review(review, short=True)


def _rag_status() -> str:
    """Хвост к ответу «какая память»: состояние векторной памяти фактов."""
    try:
        from jarvis import vectormem
        st = vectormem.status()
    except Exception:
        log.exception("Не удалось получить статус векторной памяти")
        return ""
    if not st["enabled"]:
        return " Векторная память выключена."
    return (f" Векторная память: {st['items']} фактов в индексе, "
            f"модель {st['model']}.")