"""Тесты deperz. NER (Natasha) намеренно не тестируется здесь — опциональная зависимость."""

from deperz import Deperz, Span
from deperz.spans import resolve_overlaps


# ── round-trip и консистентность ────────────────────────────────────────────────────────


def test_roundtrip_email_phone_money_inn():
    d = Deperz()
    text = (
        "Пишите на petrov@romashka.ru, звоните +7 916 000-11-22, "
        "сумма договора 1 850 000 руб., ИНН 7707083893."
    )
    tokenized, vault = d.tokenize(text)

    assert "petrov@romashka.ru" not in tokenized
    assert "916 000-11-22" not in tokenized
    assert "1 850 000" not in tokenized
    assert "7707083893" not in tokenized

    restored = d.detokenize(tokenized, vault)
    assert restored == text


def test_consistency_same_value_gets_one_token():
    d = Deperz()
    text = "Пишите на petrov@romashka.ru, а можно и снова на petrov@romashka.ru."
    tokenized, vault = d.tokenize(text)

    assert tokenized.count("[EMAIL_1]") == 2
    assert "[EMAIL_2]" not in tokenized
    assert len(vault) == 1
    assert vault["[EMAIL_1]"] == "petrov@romashka.ru"


def test_detokenize_skips_unknown_tokens():
    # LLM могла вернуть не все токены — detokenize не должен падать.
    d = Deperz()
    tokenized, vault = d.tokenize("Пишите на petrov@romashka.ru.")
    llm_response = f"Хорошо, отвечу на {list(vault)[0]} и на [ORG_5] тоже."
    restored = d.detokenize(llm_response, vault)
    assert "petrov@romashka.ru" in restored
    assert "[ORG_5]" in restored  # неизвестный токен остался как есть


# ── structural: маскируется ─────────────────────────────────────────────────────────────


def test_phone_formats():
    variants = [
        "+7 916 000-11-22",
        "8 (916) 000 11 22",
        "+79160001122",
        "8-916-000-11-22",
    ]
    for phone in variants:
        d = Deperz()
        tokenized, vault = d.tokenize(f"Звоните: {phone}")
        assert any(k.startswith("[PHONE_") for k in vault), f"не замаскирован телефон: {phone}"
        assert phone not in tokenized


def test_money_markers():
    for text in [
        "Смета 1 850 000 руб. по договору",
        "Цена 250000₽",
        "бюджет 2,5 млн рублей",
    ]:
        d = Deperz()
        tokenized, vault = d.tokenize(text)
        assert any(k.startswith("[MONEY_") for k in vault), f"сумма не замаскирована: {text}"


def test_inn_by_checksum_and_by_label():
    d = Deperz()
    tokenized, vault = d.tokenize("реквизит 7707083893 в счёте")
    assert any(k.startswith("[INN_") for k in vault)
    assert "7707083893" not in tokenized

    d = Deperz()
    tokenized, vault = d.tokenize("плательщик 500100732259")
    assert any(k.startswith("[INN_") for k in vault)

    # По метке маскируем даже с неверной контрольной суммой (fail-closed на помеченном).
    d = Deperz()
    tokenized, vault = d.tokenize("ИНН: 7701234567")
    assert any(k.startswith("[INN_") for k in vault)
    assert "7701234567" not in tokenized


def test_ogrn_by_checksum_and_by_label():
    d = Deperz()
    tokenized, vault = d.tokenize("выписка 1027700132195 из ЕГРЮЛ")
    assert any(k.startswith("[OGRN_") for k in vault)

    d = Deperz()
    tokenized, vault = d.tokenize("ОГРН 1027700132195")
    assert any(k.startswith("[OGRN_") for k in vault)

    d = Deperz()
    tokenized, vault = d.tokenize("ОГРНИП 304525000001236")
    assert any(k.startswith("[OGRN_") for k in vault)


def test_kpp_by_label_but_not_as_term():
    d = Deperz()
    tokenized, vault = d.tokenize("КПП 770101001")
    assert any(k.startswith("[KPP_") for k in vault)
    assert "770101001" not in tokenized

    # «КПП» как техтермин (контрольно-пропускной пункт) без цифр — не трогаем.
    d = Deperz()
    text = "Какие требования к КПП на охраняемом объекте?"
    tokenized, vault = d.tokenize(text)
    assert tokenized == text
    assert vault == {}


# ── полезность: номера норм НЕ маскируются ──────────────────────────────────────────────


def test_normative_numbers_are_not_masked():
    norms = [
        "Что требует СП 1.13130.2020 для складов?",
        "Согласно ФЗ-123 и ПП РФ №87 проектируем",
        "ГОСТ Р 12.1.004-91 устанавливает требования",
        "СП 484.1311500.2020, таблица 3, пункт 4.2.1",
        "Приказ МЧС №533 от 2024 года",
    ]
    for text in norms:
        d = Deperz()
        tokenized, vault = d.tokenize(text)
        assert tokenized == text, f"текст изменился: {text!r} -> {tokenized!r}"
        assert vault == {}


# ── dictionary ───────────────────────────────────────────────────────────────────────────


def test_dictionary_known_org_full_and_bare_brand():
    d = Deperz(dictionary={"ORG": ["ООО Ромашка-Девелопмент"]})
    tokenized, vault = d.tokenize("Подготовь письмо для ООО Ромашка-Девелопмент по объекту")
    assert "Ромашка-Девелопмент" not in tokenized
    assert any(k.startswith("[ORG_") for k in vault)

    d = Deperz(dictionary={"ORG": ["ООО Ромашка-Девелопмент"]})
    tokenized, vault = d.tokenize("вопрос по Ромашка-Девелопмент срочно")
    assert "Ромашка-Девелопмент" not in tokenized
    assert any(k.startswith("[ORG_") for k in vault)


def test_dictionary_multiword_phrase_matches_in_full():
    # Регрессия: regex.escape() экранирует пробел как «\ » (в отличие от re.escape), из-за
    # чего собранная альтернация могла терять пробел между словами и матчить только часть
    # многословной фразы вместо неё целиком.
    d = Deperz(dictionary={"PER": ["Иван Сергеевич Петров"]})
    tokenized, vault = d.tokenize("Свяжись с Иван Сергеевич Петров насчёт замечаний")
    assert vault.get("[PER_1]") == "Иван Сергеевич Петров"
    assert "Иван Сергеевич Петров" not in tokenized


def test_dictionary_short_names_not_masked():
    d = Deperz(dictionary={"ORG": ["ИП", "Мир"]})
    text = "Мир и порядок на объекте по нормам"
    tokenized, vault = d.tokenize(text)
    assert tokenized == text
    assert vault == {}


def test_dictionary_empty_returns_no_spans():
    from deperz.detectors.dictionary import DictionaryDetector

    det = DictionaryDetector({})
    assert det.detect("любой текст с Ромашка-Девелопмент") == []


# ── overlap ──────────────────────────────────────────────────────────────────────────────


def test_resolve_overlaps_prefers_higher_priority():
    lower = Span(0, 10, "PHONE", "1234567890", priority=60)
    higher = Span(0, 10, "INN", "1234567890", priority=95)
    resolved = resolve_overlaps([lower, higher])
    assert resolved == [higher]


def test_resolve_overlaps_prefers_wider_span_on_tie():
    narrow = Span(0, 6, "PER", "Иванов", priority=50)
    wide = Span(0, 11, "PER", "Иванов Иван", priority=50)
    resolved = resolve_overlaps([narrow, wide])
    assert resolved == [wide]


# ── graceful degradation без natasha ────────────────────────────────────────────────────


def test_use_ner_false_works_without_natasha():
    d = Deperz(use_ner=False)
    text = "Просто текст без персданных."
    tokenized, vault = d.tokenize(text)
    assert tokenized == text
    assert vault == {}


# ── харденинг ────────────────────────────────────────────────────────────────────────────


def test_empty_string():
    d = Deperz()
    tokenized, vault = d.tokenize("")
    assert tokenized == ""
    assert vault == {}


def test_text_without_pii_is_unchanged():
    d = Deperz(dictionary={"ORG": ["ООО Ромашка"]})
    text = "Какие нормы по АУПС для офиса категории В?"
    tokenized, vault = d.tokenize(text)
    assert tokenized == text
    assert vault == {}


def test_custom_token_format():
    d = Deperz(token_format="<{type}_{n}>")
    text = "Пишите на a@example.com."
    tokenized, vault = d.tokenize(text)

    assert "<EMAIL_1>" in tokenized
    assert list(vault.keys()) == ["<EMAIL_1>"]
    assert d.detokenize(tokenized, vault) == text


def test_detokenize_handles_partial_vault_coverage():
    # Симулируем ответ LLM, где вернулся только один из двух токенов, — не должно падать.
    d = Deperz()
    _, vault = d.tokenize("Пишите на a@example.com или на b@example.com.")
    assert len(vault) == 2

    only_token = next(iter(vault))
    partial_response = f"Отвечу на {only_token}, всё в порядке."
    restored = d.detokenize(partial_response, vault)

    assert vault[only_token] in restored
    assert only_token not in restored


def test_consistency_same_dictionary_value_gets_one_token():
    d = Deperz(dictionary={"ORG": ["ООО Ромашка"]})
    text = "ООО Ромашка написала нам, а потом ООО Ромашка написала снова"
    tokenized, vault = d.tokenize(text)

    assert tokenized.count("[ORG_1]") == 2
    assert "[ORG_2]" not in tokenized
    assert len(vault) == 1


def test_unicode_values_restored_exactly():
    d = Deperz(dictionary={"ORG": ["ООО «Ромашка-Девелопмент»"]})
    text = "Письмо от ООО «Ромашка-Девелопмент» получено вчера"
    tokenized, vault = d.tokenize(text)
    assert d.detokenize(tokenized, vault) == text


def test_full_mixed_roundtrip_byte_for_byte():
    d = Deperz(dictionary={"ORG": ["ООО Ромашка"]})
    text = (
        "Иван из ООО Ромашка пишет на ivan@example.com, "
        "звонит +7 916 000-11-22, сумма договора 1 850 000 руб., ИНН 7707083893."
    )
    tokenized, vault = d.tokenize(text)

    assert "ivan@example.com" not in tokenized
    assert "916 000-11-22" not in tokenized
    assert "1 850 000" not in tokenized
    assert "7707083893" not in tokenized
    assert "Ромашка" not in tokenized

    restored = d.detokenize(tokenized, vault)
    assert restored == text


def test_detokenize_morph_false_default_is_unchanged_behavior():
    # Регресс-защита (Phase 5): добавление параметра morph к detokenize не должно менять
    # поведение по умолчанию — вызов без morph и явный morph=False должны совпадать и
    # оставаться наивной подстановкой, как во всех предыдущих фазах.
    d = Deperz(dictionary={"ORG": ["ООО Ромашка"]})
    text = (
        "Иван из ООО Ромашка пишет на ivan@example.com, "
        "звонит +7 916 000-11-22, сумма договора 1 850 000 руб., ИНН 7707083893."
    )
    tokenized, vault = d.tokenize(text)

    default_result = d.detokenize(tokenized, vault)
    explicit_false_result = d.detokenize(tokenized, vault, morph=False)

    assert default_result == explicit_false_result == text


# ── R4-фиксы раунда 1: коллизия токенов, потеря регистра при повторе ──────────────────────


def test_preexisting_token_literal_survives_roundtrip():
    # R4 находка №3: текст УЖЕ содержит «[PER_1]» (пример/цитата), а реальная сущность в том
    # же тексте не должна получить тот же номер и испортить пред-существующий литерал.
    d = Deperz(dictionary={"PER": ["Иван Петров"]})
    text = "Смотри [PER_1] в приложении, а Иван Петров подтвердил детали."
    tokenized, vault = d.tokenize(text)

    assert "[PER_1]" in tokenized  # пред-существующий литерал не тронут детекцией
    assert vault  # реальная сущность всё же найдена и вынесена в vault
    assert "[PER_1]" not in vault.values()  # ей не присвоен зарезервированный номер

    restored = d.detokenize(tokenized, vault)
    assert restored == text  # байт-в-байт, включая нетронутый литерал


def test_preexisting_token_literal_survives_roundtrip_org():
    d = Deperz(dictionary={"ORG": ["ООО Ромашка"]})
    text = "Пример: [ORG_1] это плейсхолдер. ООО Ромашка подписала договор."
    tokenized, vault = d.tokenize(text)
    restored = d.detokenize(tokenized, vault)
    assert restored == text


def test_case_variation_of_same_entity_gets_distinct_tokens_and_roundtrips():
    # R4 находка №4: одна и та же сущность в разном регистре написания — раньше схлопывалась
    # в один токен, и восстановление тихо портило регистр второго вхождения. Теперь ключ
    # консистентности — точная поверхностная форма: разные написания -> разные токены.
    d = Deperz(dictionary={"PER": ["Иван Петров"]})
    text = "иван петров и Иван Петров встретились сегодня."
    tokenized, vault = d.tokenize(text)

    assert len(vault) == 2  # два разных токена — регистр не схлопнут
    assert set(vault.values()) == {"иван петров", "Иван Петров"}

    restored = d.detokenize(tokenized, vault)
    assert restored == text  # точный round-trip, регистр не потерян

    # Консистентность для ОДИНАКОВОГО написания по-прежнему сохраняется.
    tokenized2, vault2 = d.tokenize("Иван Петров и Иван Петров встретились.")
    assert len(vault2) == 1
    assert tokenized2.count("[PER_1]") == 2
