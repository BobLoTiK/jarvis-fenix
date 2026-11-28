"""Типизированные реестры компонентов.

Идея адаптирована из open-jarvis/OpenJarvis, `core/registry.py`
(Apache-2.0): у каждого подкласса реестра своё хранилище, поэтому
регистрации одного реестра не протекают в другой, а повторный ключ —
явная ошибка, а не тихая замена.

Наши отличия:
    * у записи есть приоритет (меньше — выше в списке), потому что порядок
      применения у нас значим: специфичные обработчики должны стоять выше
      общих (иначе `open` съест `open_profile`);
    * порядок при равном приоритете стабилен — по времени регистрации;
    * никакого автоматического импорта: реестр заполняется там, где
      объявлен компонент, при импорте этого модуля.

Реестры намеренно без состояния процесса: ни потоков, ни файлов.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass
from typing import Any, Callable, Dict, Generic, Optional, Tuple, TypeVar

T = TypeVar("T")

# Приоритет по умолчанию: «обычная» запись.
DEFAULT_PRIORITY = 100


@dataclass(frozen=True, slots=True)
class Entry(Generic[T]):
    """Запись реестра: ключ, значение, приоритет и порядок регистрации."""

    key: str
    value: T
    priority: int = DEFAULT_PRIORITY
    order: int = 0


class RegistryBase(Generic[T]):
    """Реестр с изолированным на подкласс хранилищем.

    Пример:
        class Tools(RegistryBase[Callable]):
            pass

        @Tools.register("screenshot", priority=10)
        def screenshot(...): ...
    """

    # Перекрываются в __init_subclass__: у каждого подкласса своё хранилище.
    _entries_map: Dict[str, Entry] = {}
    _counter: itertools.count = itertools.count()

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        cls._entries_map = {}
        cls._counter = itertools.count()

    # ------------------------------------------------------------------
    # Регистрация
    # ------------------------------------------------------------------

    @classmethod
    def register(
        cls,
        key: str,
        *,
        priority: int = DEFAULT_PRIORITY,
    ) -> Callable[[T], T]:
        """Декоратор регистрации значения (обычно функции или класса)."""

        def decorator(value: T) -> T:
            cls.register_value(key, value, priority=priority)
            return value

        return decorator

    @classmethod
    def register_value(
        cls,
        key: str,
        value: T,
        *,
        priority: int = DEFAULT_PRIORITY,
    ) -> T:
        """Регистрирует значение явно. Дубликат ключа — ошибка."""
        if not key or not isinstance(key, str):
            raise ValueError("ключ реестра должен быть непустой строкой")
        entries = cls._entries_map
        if key in entries:
            raise ValueError(
                f"{cls.__name__}: ключ '{key}' уже зарегистрирован"
                " (тихая замена запрещена)"
            )
        entries[key] = Entry(
            key=key,
            value=value,
            priority=int(priority),
            order=next(cls._counter),
        )
        return value

    # ------------------------------------------------------------------
    # Чтение
    # ------------------------------------------------------------------

    @classmethod
    def get(cls, key: str) -> T:
        """Значение по ключу. Отсутствие — KeyError с понятным текстом."""
        try:
            return cls._entries_map[key].value
        except KeyError:
            raise KeyError(f"{cls.__name__}: нет записи '{key}'") from None

    @classmethod
    def contains(cls, key: str) -> bool:
        return key in cls._entries_map

    @classmethod
    def entries(cls) -> Tuple[Entry[T], ...]:
        """Все записи, отсортированные по приоритету и порядку регистрации."""
        return tuple(
            sorted(cls._entries_map.values(), key=lambda e: (e.priority, e.order))
        )

    @classmethod
    def items(cls) -> Tuple[Tuple[str, T], ...]:
        """Пары (ключ, значение) в порядке применения."""
        return tuple((e.key, e.value) for e in cls.entries())

    @classmethod
    def keys(cls) -> Tuple[str, ...]:
        return tuple(e.key for e in cls.entries())

    @classmethod
    def clear(cls) -> None:
        """Очищает только этот реестр — для тестов."""
        cls._entries_map.clear()
        cls._counter = itertools.count()

    # ------------------------------------------------------------------
    # Удобства
    # ------------------------------------------------------------------

    @classmethod
    def size(cls) -> int:
        """Сколько записей в реестре.

        Обычные `__len__`/`__contains__`/`__iter__` здесь не годятся: они
        ищутся на метаклассе, а не на самом классе, поэтому `len(Registry)`
        не сработает. Отсюда явный метод.
        """
        return len(cls._entries_map)


# ----------------------------------------------------------------------
# Реестры Феникса
# ----------------------------------------------------------------------


class FastHandlerRegistry(RegistryBase[Callable[..., Optional[str]]]):
    """Быстрые обработчики команд.

    Значение — фабрика: `factory(handler) -> callable(cmd) -> str | None`.
    Фабрика нужна потому, что обработчики привязаны к конкретному
    `IntentHandler`, а он один на процесс.
    """


class CheckRegistry(RegistryBase[Callable[..., Any]]):
    """Проверки готовности для `jarvis.doctor`."""


__all__ = [
    "CheckRegistry",
    "DEFAULT_PRIORITY",
    "Entry",
    "FastHandlerRegistry",
    "RegistryBase",
]
