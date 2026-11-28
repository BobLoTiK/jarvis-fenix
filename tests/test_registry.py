"""Тесты типизированных реестров: изоляция, приоритеты, запрет дубликатов."""

import pytest

from jarvis.registry import CheckRegistry, FastHandlerRegistry, RegistryBase


def test_register_and_get():
    class Demo(RegistryBase[str]):
        pass

    Demo.register_value("a", "первый")
    assert Demo.get("a") == "первый"
    assert Demo.contains("a") is True
    assert Demo.contains("b") is False
    assert Demo.keys() == ("a",)
    assert Demo.size() == 1


def test_duplicate_key_is_an_error():
    """Тихая замена запрещена: иначе второй компонент незаметно перекроет первый."""

    class Demo(RegistryBase[str]):
        pass

    Demo.register_value("a", "первый")
    with pytest.raises(ValueError) as err:
        Demo.register_value("a", "второй")
    assert "уже зарегистрирован" in str(err.value)
    assert Demo.get("a") == "первый"


def test_missing_key_message_is_explicit():
    class Demo(RegistryBase[str]):
        pass

    with pytest.raises(KeyError) as err:
        Demo.get("нет-такого")
    assert "нет записи" in str(err.value)


def test_decorator_registers_and_returns_value():
    class Demo(RegistryBase):
        pass

    @Demo.register("f", priority=5)
    def handler():
        return 42

    assert handler() == 42
    assert Demo.get("f") is handler


def test_priority_order_and_ties_keep_registration_order():
    """Порядок применения: приоритет, при равном — регистрация."""

    class Demo(RegistryBase[str]):
        pass

    Demo.register_value("late", "late", priority=50)
    Demo.register_value("first", "first", priority=10)
    Demo.register_value("also50", "also50", priority=50)
    Demo.register_value("last", "last", priority=100)

    assert Demo.keys() == ("first", "late", "also50", "last")


def test_subclass_storage_is_isolated():
    """Регистрации одного реестра не протекают в другой."""

    class One(RegistryBase[str]):
        pass

    class Two(RegistryBase[str]):
        pass

    One.register_value("x", "один")
    assert One.contains("x")
    assert not Two.contains("x")
    assert Two.keys() == ()


def test_clear_only_affects_own_registry():
    class One(RegistryBase[str]):
        pass

    class Two(RegistryBase[str]):
        pass

    One.register_value("x", "1")
    Two.register_value("y", "2")
    One.clear()
    assert One.keys() == ()
    assert Two.keys() == ("y",)


def test_empty_key_rejected():
    class Demo(RegistryBase[str]):
        pass

    with pytest.raises(ValueError):
        Demo.register_value("", "пусто")


def test_project_registries_are_independent():
    """Боевые реестры проекта не делят хранилище.

    Важно: тест ничего не регистрирует и не чистит в боевых реестрах.
    `clear()` на них стирал бы настоящие записи (`CheckRegistry` — все
    проверки doctor), и другие тесты падали бы в зависимости от порядка.
    """
    from jarvis import doctor

    assert FastHandlerRegistry is not CheckRegistry
    # Проверки doctor лежат в CheckRegistry и не видны как быстрые обработчики.
    assert doctor.checks.contains("python")
    assert not FastHandlerRegistry.contains("python")


def test_entries_are_sorted_and_carry_priority():
    class Demo(RegistryBase[str]):
        pass

    Demo.register_value("b", "b", priority=20)
    Demo.register_value("a", "a", priority=10)
    entries = Demo.entries()
    assert [e.key for e in entries] == ["a", "b"]
    assert entries[0].priority == 10
    # Порядок регистрации сохраняется как есть: приоритет переставляет
    # записи, но не переписывает историю.
    assert {e.order for e in entries} == {0, 1}
