"""«Что ты обо мне знаешь»: короткий список — плоско, длинный — по группам.

Голосом десять фактов подряд не разобрать, поэтому длинный список идёт с
категориями. Здесь проверяется именно выбор формы и обратная совместимость
короткого ответа (его ждут тесты интентов: строка «Знаю»).
"""

from jarvis.intents.fast.profile import _describe_known


class FakeProfile:
    def __init__(self, facts=None, name=None, city=None):
        self._facts = facts or {}
        self._name = name
        self._city = city

    def all_facts(self):
        return self._facts

    def get(self, key, default=None):
        if key == "name":
            return self._name
        if key == "default_city":
            return self._city
        return default


def test_short_list_stays_flat():
    text = _describe_known(FakeProfile({"город": "Казань"}))
    assert text == "Знаю: город — Казань."


def test_five_facts_still_flat():
    facts = {f"ключ{i}": f"значение{i}" for i in range(5)}
    text = _describe_known(FakeProfile(facts))
    assert text.startswith("Знаю: ")
    assert ":" not in text[len("Знаю: "):].replace(" — ", "")


def test_long_list_is_grouped():
    facts = {"имя": "Максим", "город": "Казань", "работа": "программист",
             "любимая еда": "пицца", "видеокарта": "RTX 3060", "собака": "Рекс"}
    text = _describe_known(FakeProfile(facts))

    assert text.startswith("Знаю. ")
    assert "о тебе и близких: имя — Максим" in text
    assert "места: город — Казань" in text


def test_no_facts_but_name():
    text = _describe_known(FakeProfile({}, name="Максим"))
    assert text == "Тебя зовут Максим."


def test_nothing_known_is_honest():
    assert _describe_known(FakeProfile({})) == "Пока ничего о тебе не знаю."
