"""Тесты склонения словаря (R4-фикс #3, DictionaryDetector decline=True) и email-гомоглифов
(R4-фикс #4, structural._find_email_homoglyphs). Опциональная зависимость pymorphy3 для
склонений — guard pytest.importorskip; гомоглифы pymorphy3 не требуют (это structural.py).
"""

import pytest

from deperz.detectors import structural

pytest.importorskip("pymorphy3")

from deperz import Deperz  # noqa: E402
from deperz.detectors.dictionary import DictionaryDetector  # noqa: E402

DICTIONARY = {"PER": ["Иван Петров"], "ORG": ["ООО Ромашка"]}


@pytest.mark.parametrize(
    "text,leaked_form",
    [
        ("Мы заключили договор с Ромашкой.", "Ромашкой"),
        ("Есть вопрос о Ромашке.", "Ромашке"),
        ("Письмо адресовано Ивану Петрову.", "Ивану Петрову"),
        ("Просьба поступила от Ивана Петрова.", "Ивана Петрова"),
    ],
)
def test_declined_dictionary_forms_masked_and_reversible(text, leaked_form):
    d = Deperz(dictionary=DICTIONARY, use_ner=False)
    tokenized, vault = d.tokenize(text)
    assert leaked_form not in tokenized, f"склонённая форма не замаскирована: {leaked_form!r}"
    assert d.detokenize(tokenized, vault) == text


def test_exact_nominative_form_still_matches():
    d = Deperz(dictionary=DICTIONARY, use_ner=False)
    text = "Иван Петров подписал договор с ООО Ромашка."
    tokenized, vault = d.tokenize(text)
    assert "Иван Петров" not in tokenized
    assert "ООО Ромашка" not in tokenized
    assert d.detokenize(tokenized, vault) == text


def test_decline_false_falls_back_to_exact_match_only():
    # decline=False — поведение как в фазах 1-7: только точная (обычно именительная) форма.
    detector = DictionaryDetector(DICTIONARY, decline=False)
    assert detector.detect("Мы заключили договор с Ромашкой.") == []
    assert len(detector.detect("Договор с ООО Ромашка подписан.")) == 1


def test_decline_true_does_not_break_short_name_min_length_guard():
    # MIN_IDENTIFIER_LEN всё ещё действует на ИСХОДНУЮ фразу — короткие идентификаторы
    # по-прежнему не матчатся, склонение их не «удлиняет» в словаре.
    detector = DictionaryDetector({"ORG": ["ИП", "Мир"]}, decline=True)
    assert detector.detect("Мир и порядок на объекте по нормам") == []


# ── email-гомоглифы (не требуют pymorphy3, но тестируем в этом же файле для группировки) ──


def test_email_with_cyrillic_homoglyph_detected():
    homoglyph_email = "ivan.petrov@ex" + "а" + "mple.com"  # кириллическая «а» вместо latin a
    spans = structural.detect(f"Пишите на {homoglyph_email} по делу.")
    matched = [s for s in spans if s.entity_type == "EMAIL"]
    assert len(matched) == 1
    assert matched[0].value == homoglyph_email


def test_email_homoglyph_roundtrip():
    d = Deperz()
    homoglyph_email = "ivan.petrov@ex" + "а" + "mple.com"
    text = f"Пишите на {homoglyph_email} по делу."
    tokenized, vault = d.tokenize(text)
    assert homoglyph_email not in tokenized
    assert d.detokenize(tokenized, vault) == text


def test_normal_email_not_duplicated_by_homoglyph_pass():
    # Обычный (без кириллицы) email не должен породить два спана — обычный проход + гомоглиф-проход.
    spans = structural.detect("Пишите на ivan.petrov@example.com по делу.")
    matched = [s for s in spans if s.entity_type == "EMAIL"]
    assert len(matched) == 1


def test_normal_russian_prose_without_at_sign_no_false_positive():
    # Без буквального «@» гомоглиф-проход не должен ничего найти — консервативность фикса.
    text = "Совещание назначено на среду, приходите вовремя, распорядок и регламент соблюдаем."
    assert structural.detect(text) == []
