"""Тесты опциональной морфологии (deperz/morph.py, detokenize(..., morph=True)).

Опциональная зависимость: если pymorphy3 недоступна — тесты пропускаются, а не падают.
"""

import pytest

pytest.importorskip("pymorphy3")

from deperz import Deperz
from deperz.morph import detect_case, inflect_name


def test_genitive_by_preposition_ot():
    d = Deperz()
    out = d.detokenize(
        "Отчёт получен от [PER_1].",
        {"[PER_1]": "Мария Соколова"},
        morph=True,
    )
    assert "Марии Соколовой" in out
    assert "Мария Соколова" not in out


def test_dative_by_preposition_k():
    d = Deperz()
    out = d.detokenize(
        "Обратитесь к [PER_1] за деталями.",
        {"[PER_1]": "Иван Петров"},
        morph=True,
    )
    assert "Ивану Петрову" in out


def test_no_preposition_treated_as_nominative_unchanged():
    d = Deperz()
    out = d.detokenize(
        "[PER_1] подписал договор.",
        {"[PER_1]": "Иван Петров"},
        morph=True,
    )
    assert out == "Иван Петров подписал договор."


def test_vault_stores_oblique_case_normalizes_and_redeclines():
    # NER мог взять поверхностную форму «Марии Соколовой» (косвенный падеж) прямо из текста.
    # Даже так, при подстановке в НОВЫЙ (другой) падёжный слот результат должен быть верным —
    # т.е. сначала нормализация к именительному, потом склонение в целевой падёж.
    d = Deperz()
    out = d.detokenize(
        "Свяжитесь с [PER_1] по вопросу договора.",
        {"[PER_1]": "Марии Соколовой"},  # уже дательный/творительный/родительный в vault
        morph=True,
    )
    assert "Марией Соколовой" in out  # творительный по предлогу «с»


def test_non_name_values_are_left_unchanged():
    d = Deperz()
    cases = [
        ("Пишите на [EMAIL_1] по вопросу.", {"[EMAIL_1]": "ivan@example.com"}),
        ("Свяжитесь с [ORG_1] напрямую.", {"[ORG_1]": "ООО Ромашка"}),
    ]
    for text, vault in cases:
        out = d.detokenize(text, vault, morph=True)
        naive = d.detokenize(text, vault, morph=False)
        assert out == naive


def test_indeclinable_foreign_surname_unchanged():
    # «Дюма» pymorphy не склоняет (несклоняемая иностранная фамилия) — fail-safe: как есть.
    result = inflect_name("Александр Дюма", "gent")
    assert "Дюма" in result  # фамилия не искажена
    assert result.startswith("Александр") or "Александра" in result  # имя могло просклоняться


def test_inflect_name_unrecognized_value_returned_as_is():
    assert inflect_name("ivan@example.com", "gent") == "ivan@example.com"
    assert inflect_name("7707083893", "datv") == "7707083893"


def test_detect_case_skips_quotes_before_token():
    text = 'Информация получена от «[PER_1]» вчера.'
    pos = text.index("[PER_1]")
    assert detect_case(text, pos) == "gent"


def test_detect_case_returns_none_without_preposition():
    text = "[PER_1] подписал договор."
    assert detect_case(text, 0) is None


def test_default_detokenize_morph_false_matches_naive_behavior():
    d = Deperz()
    tokenized, vault = d.tokenize("Пишите на a@example.com.")
    assert d.detokenize(tokenized, vault) == d.detokenize(tokenized, vault, morph=False)
