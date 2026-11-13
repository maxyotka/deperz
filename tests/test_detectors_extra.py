"""Тесты Phase 7 (харденинг по итогам R3): новые structural-детекторы, фикс PHONE_RE, фильтр NER.

NER-тесты — отдельный блок внизу, guard `pytest.importorskip("natasha")`.
"""

import pytest

from deperz import Deperz
from deperz.detectors import structural


def _types(text: str) -> set[str]:
    return {s.entity_type for s in structural.detect(text)}


def _detect_one(text: str, entity_type: str):
    matches = [s for s in structural.detect(text) if s.entity_type == entity_type]
    return matches[0] if matches else None


# ── IP ───────────────────────────────────────────────────────────────────────────────────


def test_ip_valid_detected():
    span = _detect_one("Запрос поступил с IP-адреса 192.168.1.105 в 10:32.", "IP")
    assert span is not None
    assert span.value == "192.168.1.105"


def test_ip_not_confused_with_norm_number():
    assert "IP" not in _types("Что требует СП 1.13130.2020 для складов?")
    assert "IP" not in _types("СП 484.1311500.2020, таблица 3, пункт 4.2.1")


# ── СНИЛС ────────────────────────────────────────────────────────────────────────────────


def test_snils_valid_checksum_detected():
    span = _detect_one("СНИЛС сотрудника — 112-233-445 95.", "SNILS")
    assert span is not None
    assert span.value == "112-233-445 95"


def test_snils_bare_digits_valid_checksum_detected():
    span = _detect_one("СНИЛС: 11223344595 указан в анкете.", "SNILS")
    assert span is not None


def test_snils_invalid_checksum_not_masked():
    text = "СНИЛС сотрудника — 112-233-445 00."
    assert "SNILS" not in _types(text)


# ── банковская карта ────────────────────────────────────────────────────────────────────


def test_card_valid_luhn_detected():
    span = _detect_one("Оплата картой 4111 1111 1111 1111 прошла успешно.", "CARD")
    assert span is not None
    assert span.value == "4111 1111 1111 1111"


def test_card_invalid_luhn_not_masked():
    text = "Оплата картой 4111 1111 1111 1112 прошла успешно."
    assert "CARD" not in _types(text)


# ── паспорт ──────────────────────────────────────────────────────────────────────────────


def test_passport_with_label_detected():
    span = _detect_one("Паспорт серии 4512 №678901 выдан отделом УФМС.", "PASSPORT")
    assert span is not None
    assert "4512" in span.value and "678901" in span.value


def test_passport_without_label_not_masked():
    # Без метки «паспорт»/«серия … номер …» — чек-суммы нет, трогать нельзя (иначе режем
    # случайные пары чисел в тексте).
    text = "В отчёте фигурируют номера 4512 и 678901 для сверки."
    assert "PASSPORT" not in _types(text)


# ── расчётный счёт ───────────────────────────────────────────────────────────────────────


def test_account_with_label_detected():
    span = _detect_one("Расчётный счёт 40702810123450001234 указан в реквизитах.", "ACCOUNT")
    assert span is not None
    assert span.value == "Расчётный счёт 40702810123450001234"


def test_account_without_label_not_masked_as_account():
    text = "Число 40702810123450001234 упомянуто без пояснений."
    assert "ACCOUNT" not in _types(text)


# ── регресс: телефоны по-прежнему ловятся, карта/счёт — не как PHONE ──────────────────────


def test_phone_regression_old_formats_still_detected():
    variants = [
        "+7 916 000-11-22",
        "8 (916) 000 11 22",
        "+79160001122",
        "8-916-000-11-22",
        "74991234567",
    ]
    for phone in variants:
        d = Deperz()
        tokenized, vault = d.tokenize(f"Звоните: {phone}")
        assert any(k.startswith("[PHONE_") for k in vault), f"регресс телефона: {phone}"
        assert phone not in tokenized


def test_card_and_account_no_longer_tagged_as_phone():
    d = Deperz()
    tok, vault = d.tokenize("Оплата картой 4111 1111 1111 1111 прошла успешно.")
    assert any(k.startswith("[CARD_") for k in vault)
    assert not any(k.startswith("[PHONE_") for k in vault)

    d2 = Deperz()
    tok2, vault2 = d2.tokenize("Расчётный счёт 40702810123450001234 указан в реквизитах.")
    assert any(k.startswith("[ACCOUNT_") for k in vault2)
    assert not any(k.startswith("[PHONE_") for k in vault2)


# ── NER-фильтр (Часть A) — требует natasha ────────────────────────────────────────────────


pytest.importorskip("natasha")

from deperz.detectors.ner import NatashaDetector  # noqa: E402


@pytest.fixture(scope="module")
def ner():
    return NatashaDetector()


def test_ner_norm_number_not_tagged(ner):
    assert ner.detect("Что требует СП 1.13130.2020 для складов класса Ф5.1?") == []


def test_ner_pp_rf_citation_not_tagged(ner):
    assert ner.detect("Согласно ФЗ-123 и ПП РФ №87 проектируем систему пожаротушения.") == []


def test_ner_prikaz_agency_not_tagged(ner):
    assert ner.detect("Приказ МЧС №533 от 2024 года регламентирует испытания.") == []


def test_ner_imperative_not_tagged_as_per(ner):
    spans = ner.detect("Подготовь письмо клиенту как можно скорее.")
    assert not any(s.entity_type == "PER" for s in spans)


def test_ner_real_entities_still_detected(ner):
    spans = ner.detect("Директор Алексей Смирнов утвердил бюджет.")
    assert any(s.entity_type == "PER" and s.value == "Алексей Смирнов" for s in spans)


def test_ner_business_abbreviations_not_tagged_as_org(ner):
    # Живой баг: «КП» (коммерческое предложение) размечалось Natasha как ORG.
    text = "Иван Петров из ООО Ромашка просит подготовить КП по монтажу АУПС"
    spans = ner.detect(text)
    assert not any(s.value.strip().upper() in {"КП", "АУПС"} for s in spans)
    # Реальные сущности в этом же предложении по-прежнему ловятся.
    assert any(s.entity_type == "PER" and s.value == "Иван Петров" for s in spans)
    assert any(s.entity_type == "ORG" and s.value == "ООО Ромашка" for s in spans)


def test_number_range_is_not_phone():
    # 13.11.2026 у ЭКСО: описание инструмента Codex «Effective range on Windows is 10000-30000 ms»
    from deperz.detectors.structural import detect as find_structural
    for s in ("range is 10000-30000 ms", "wait 5000-300000 ms"):
        assert not [x for x in find_structural(s) if x.entity_type == "PHONE"], s
    for s in ("+7 921 555-01-23", "8 (916) 123-45-67", "89161234567"):
        assert [x for x in find_structural(s) if x.entity_type == "PHONE"], s
