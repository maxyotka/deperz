"""Тесты NatashaDetector и приоритетов при пересечении с structural/dictionary.

Опциональная зависимость: если natasha (или её модели navec/slovnet) недоступны — тесты
пропускаются, а не падают (pytest.importorskip).
"""

import pytest

pytest.importorskip("natasha")

from deperz import Deperz
from deperz.detectors.ner import NatashaDetector


def test_natasha_offsets_are_char_based():
    # Символьные (не байтовые) офсеты: text[start:end] должен буквально совпадать со value.
    detector = NatashaDetector()
    text = "Позвони Ивану Петрову из ООО «Ромашка» в Москве"
    spans = detector.detect(text)

    by_type = {s.entity_type: s for s in spans}
    assert by_type["PER"].value == "Ивану Петрову"
    assert by_type["ORG"].value == "ООО «Ромашка»"
    assert by_type["LOC"].value == "Москве"
    for s in spans:
        assert text[s.start : s.end] == s.value


def test_ner_detects_free_form_name_not_in_dictionary_roundtrip():
    d = Deperz(use_ner=True)
    text = "Свяжитесь с Иван Петров по вопросу договора"
    tokenized, vault = d.tokenize(text)

    assert "Иван Петров" not in tokenized
    assert any(k.startswith("[PER_") for k in vault)
    assert d.detokenize(tokenized, vault) == text


def test_ner_detects_organization():
    d = Deperz(use_ner=True)
    text = "Директор ООО Ромашка Иван Петров подписал документ"
    tokenized, vault = d.tokenize(text)

    assert "Ромашка" not in tokenized
    assert any(k.startswith("[ORG_") for k in vault)
    assert d.detokenize(tokenized, vault) == text


def test_overlap_structural_beats_ner():
    # NER захватывает «ООО Ромашка-7707083893» целиком как ORG (дефис без пробела перед
    # ИНН сливает токены при сегментации). Внутри этого фрагмента structural находит ИНН по
    # валидной контрольной сумме — приоритет структурного детектора выше NER, он побеждает,
    # а перекрывший его ORG-спан отбрасывается целиком (resolve_overlaps не режет спаны).
    d = Deperz(use_ner=True)
    text = "ООО Ромашка-7707083893 подписал акт"
    tokenized, vault = d.tokenize(text)

    assert "7707083893" not in tokenized
    assert any(k.startswith("[INN_") for k in vault)
    assert not any(k.startswith("[ORG_") for k in vault)
    assert d.detokenize(tokenized, vault) == text


def test_overlap_dictionary_beats_ner():
    # То же имя есть и в словаре (под другим типом сущности — CONTACT), и в NER (PER).
    # Если победил словарь, а не NER, в vault окажется CONTACT, а не PER.
    d = Deperz(dictionary={"CONTACT": ["Иван Петров"]}, use_ner=True)
    text = "Свяжитесь с Иван Петров по вопросу договора"
    tokenized, vault = d.tokenize(text)

    assert "Иван Петров" not in tokenized
    assert any(k.startswith("[CONTACT_") for k in vault)
    assert not any(k.startswith("[PER_") for k in vault)
    assert d.detokenize(tokenized, vault) == text
