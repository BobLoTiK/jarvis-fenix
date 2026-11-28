"""Тесты стража повторяющихся шагов и его врезки в составные команды.

Контракты:
    * одинаковые шаги подряд — предупреждение, потом блокировка;
    * два повтора подряд не считаются циклом (нормальная речь);
    * пинг-понг A-B-A-B ловится;
    * выключенный страж не мешает;
    * составная команда честно говорит, сколько повторов пропущено.
"""

import pytest

from jarvis.intents.context import Ctx
from jarvis.intents.stages.compound import CompoundStage
from jarvis.loopguard import LoopGuard, LoopGuardConfig


# ----------------------------------------------------------------------
# Сам страж
# ----------------------------------------------------------------------

def test_first_steps_pass_untouched():
    guard = LoopGuard()
    for _ in range(3):
        assert guard.check("открой хром").blocked is False


def test_repeat_above_limit_warns_then_blocks():
    guard = LoopGuard(LoopGuardConfig(max_identical=2))
    verdicts = [guard.check("открой хром") for _ in range(4)]
    assert verdicts[0].warned is False
    assert verdicts[1].warned is False
    assert verdicts[2].warned is True, "третий повтор должен предупредить"
    assert verdicts[3].blocked is True, "четвёртый повтор должен блокироваться"


def test_identical_reason_reported():
    guard = LoopGuard(LoopGuardConfig(max_identical=1))
    guard.check("а")
    guard.check("а")  # предупреждение
    verdict = guard.check("а")
    assert verdict.blocked and verdict.reason == "identical"


def test_ping_pong_detected():
    guard = LoopGuard()
    sequence = ["а", "б", "а", "б", "а", "б"]
    verdicts = [guard.check(x) for x in sequence]
    assert any(v.blocked or v.warned for v in verdicts), "пинг-понг не замечен"


def test_different_commands_are_not_loops():
    """Четыре разные команды подряд — не цикл."""
    guard = LoopGuard()
    for key in ("открой хром", "закрой хром", "включи музыку", "скриншот"):
        verdict = guard.check(key)
        assert not verdict.blocked and not verdict.warned


def test_empty_key_ignored():
    guard = LoopGuard()
    verdict = guard.check("")
    assert verdict.blocked is False and verdict.warned is False


def test_disabled_guard_never_blocks():
    guard = LoopGuard(LoopGuardConfig(enabled=False))
    for _ in range(10):
        assert guard.check("одно и то же").blocked is False


def test_reset_clears_state():
    guard = LoopGuard(LoopGuardConfig(max_identical=0))
    guard.check("а")
    assert guard.check("а").blocked, "при лимите 0 второй повтор блокируется"
    guard.reset()
    verdict = guard.check("а")
    assert verdict.warned, "после сброса предупреждение должно быть снова"


# ----------------------------------------------------------------------
# Врезка в составную команду
# ----------------------------------------------------------------------

class FakeHandler:
    """Handler-заглушка: считает, какие части реально дошли до выполнения."""

    def __init__(self):
        self.calls = []
        self._pending_question = None
        self._pending_password = None
        self._raw_cmd = ""

    def _handle_single(self, cmd):
        self.calls.append(cmd)
        return f"готово: {cmd}"


@pytest.fixture()
def stage():
    return CompoundStage()


def _ctx(handler, raw):
    handler._raw_cmd = raw
    return Ctx(cmd=raw, original_cmd=raw, handler=handler)


def test_three_identical_parts_third_skipped(stage):
    handler = FakeHandler()
    raw = "открой хром и открой хром и открой хром"
    reply = stage.handle(_ctx(handler, raw))

    assert reply is not None
    assert "Повторы пропущены: 1" in reply
    # Третья одинаковая часть не дошла до выполнения.
    assert len(handler.calls) == 2


def test_two_identical_parts_both_run(stage):
    """Два повтора — нормальная речь, ничего не пропускаем."""
    handler = FakeHandler()
    raw = "открой хром и открой хром"
    reply = stage.handle(_ctx(handler, raw))

    assert reply is not None
    assert "Повторы пропущены" not in reply
    assert len(handler.calls) == 2


def test_distinct_parts_all_run(stage):
    handler = FakeHandler()
    raw = "открой хром и закрой хром и включи музыку"
    reply = stage.handle(_ctx(handler, raw))

    assert reply is not None
    assert len(handler.calls) == 3


def test_non_compound_phrase_untouched(stage):
    """Обычная фраза не считается составной и страж не вмешивается."""
    handler = FakeHandler()
    reply = stage.handle(_ctx(handler, "как дела"))
    assert reply is None
    assert handler.calls == []
