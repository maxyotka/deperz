"""Property-тесты инвариантов deperz (адверсариальный аудит — см. research/R4_adversarial_findings.md).

Проверяем на случайно сгенерированных текстах с вплетёнными известными ПДн:
  I1 (ноль утечек)      — ни одно значение из vault не встречается в замаскированном выводе;
  I2 (идеальный round-trip) — detokenize(tokenize(t)[0], vault) == t;
  I3 (консистентность)  — одинаковое значение -> один и тот же токен во всех вхождениях.

ЭТО АУДИТ: тесты, вскрывшие реальный баг, ПАДАЮТ — это ожидаемо на этом проходе (ничего не
чинится здесь, см. findings). Существующие тесты (test_core.py и др.) не трогаем.

Прогоняются с use_ner=False всегда; блок use_ner=True — guard pytest.importorskip("natasha").
"""

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from deperz import Deperz

try:
    import pymorphy3  # noqa: F401

    _HAS_PYMORPHY3 = True
except ImportError:
    _HAS_PYMORPHY3 = False

DICTIONARY = {
    "PER": ["Иван Петров", "Мария Соколова"],
    "ORG": ["ООО Ромашка"],
}

KNOWN_EMAILS = ["ivan.petrov@example.com", "test.user@mail.ru"]
KNOWN_PHONES = ["+7 916 000-11-22", "8 (495) 123-45-67"]
KNOWN_INNS = ["7707083893", "500100732259"]  # валидные по контрольной сумме
KNOWN_MONEY = ["1 850 000 руб.", "250000₽"]
KNOWN_PER_VALUES = ["Иван Петров", "Мария Соколова"]

ALL_KNOWN_VALUES = KNOWN_EMAILS + KNOWN_PHONES + KNOWN_INNS + KNOWN_MONEY + KNOWN_PER_VALUES + ["ООО Ромашка"]

CONTEXT_WORDS = [
    "привет", "пожалуйста", "договор", "письмо", "вопрос", "сегодня", "завтра",
    "спасибо", "хорошо", "проверьте", "отправьте", "документ", "проект", "встреча",
    "по", "срочно", "касательно", "уважаемый", "коллега",
]

# Общие настройки hypothesis: аудит должен быть быстрым, но давать реальное покрытие.
_SETTINGS_NO_NER = settings(max_examples=200, suppress_health_check=[HealthCheck.too_slow])
_SETTINGS_NER = settings(max_examples=25, deadline=None, suppress_health_check=[HealthCheck.too_slow])

# Один общий экземпляр Deperz на модуль — NatashaDetector строится лениво один раз при первом
# tokenize(), пересоздавать его на каждый hypothesis-пример было бы неоправданно дорого.
_deperz_no_ner = Deperz(dictionary=DICTIONARY, use_ner=False)


@st.composite
def text_with_embedded_pii(draw):
    """Случайный русский текст-контекст + одно известное ПДн-значение внутри (иногда — со
    случайным регистром, чтобы поймать возможные коллизии нормализации по регистру)."""
    value = draw(st.sampled_from(ALL_KNOWN_VALUES))
    if value in KNOWN_PER_VALUES and draw(st.booleans()):
        value = value.lower()  # намеренно: та же сущность, другой регистр написания
    before = draw(st.lists(st.sampled_from(CONTEXT_WORDS), min_size=0, max_size=4))
    after = draw(st.lists(st.sampled_from(CONTEXT_WORDS), min_size=0, max_size=4))
    text = " ".join(before + [value] + after)
    return text


# Склонённые формы известных словарных значений (R4-фикс #3: DictionaryDetector теперь
# матчит их через pymorphy3, не только именительный). Формы просклоняны заранее вручную
# (не через pymorphy3 в самом тесте) — тест должен проверять ПОВЕДЕНИЕ детектора, а не
# дублировать его же механизм генерации форм.
DECLINED_KNOWN_VALUES = [
    "Иван Петров", "Ивана Петрова", "Ивану Петрову", "Иваном Петровым", "Иване Петрове",
    "Мария Соколова", "Марии Соколовой", "Марию Соколову", "Марией Соколовой",
    "Ромашка", "Ромашки", "Ромашке", "Ромашку", "Ромашкой",
]


@st.composite
def text_with_declined_pii(draw):
    """Как text_with_embedded_pii, но значение — заведомо СКЛОНЁННАЯ форма (не именительный)."""
    value = draw(st.sampled_from(DECLINED_KNOWN_VALUES))
    before = draw(st.lists(st.sampled_from(CONTEXT_WORDS), min_size=0, max_size=4))
    after = draw(st.lists(st.sampled_from(CONTEXT_WORDS), min_size=0, max_size=4))
    return " ".join(before + [value] + after)


@st.composite
def text_with_multiple_pii(draw):
    """Текст с несколькими (возможно повторяющимися) известными ПДн-значениями подряд —
    для проверки консистентности/инъективности нумерации токенов."""
    values = draw(st.lists(st.sampled_from(ALL_KNOWN_VALUES), min_size=1, max_size=6))
    return " и ".join(values)


@st.composite
def same_value_different_case(draw):
    """Одна и та же сущность встречается ДВАЖДЫ в разном регистре написания — гипотеза:
    консистентность по нормализованному (lower) значению может ломать round-trip, если
    второе вхождение восстанавливается написанием ПЕРВОГО (см. test_i2_roundtrip_case_*)."""
    value = draw(st.sampled_from(KNOWN_PER_VALUES + ["ООО Ромашка"]))
    variant_a = value
    variant_b = draw(st.sampled_from([value.lower(), value.upper(), value]))
    connector = draw(st.sampled_from([" и ", ", а также ", ". Отдельно "]))
    return f"{variant_a}{connector}{variant_b} встретились."


# ── I1 / I2 — без NER ──────────────────────────────────────────────────────────────────


@given(text=text_with_embedded_pii())
@_SETTINGS_NO_NER
def test_i1_no_leak_no_ner(text):
    tokenized, vault = _deperz_no_ner.tokenize(text)
    for value in vault.values():
        assert value not in tokenized, f"утечка: {value!r} осталась в {tokenized!r} (вход: {text!r})"


@given(text=text_with_embedded_pii())
@_SETTINGS_NO_NER
def test_i2_roundtrip_identity_no_ner(text):
    tokenized, vault = _deperz_no_ner.tokenize(text)
    restored = _deperz_no_ner.detokenize(tokenized, vault)
    assert restored == text, f"round-trip сломан: {text!r} -> {tokenized!r} -> {restored!r}"


@pytest.mark.skipif(
    not _HAS_PYMORPHY3,
    reason="pymorphy3 не установлена — DictionaryDetector без склонений не пройдёт этот тест",
)
@given(text=text_with_declined_pii())
@_SETTINGS_NO_NER
def test_i1_no_leak_declined_forms_no_ner(text):
    """R4-фикс #3: склонённая форма словарного значения должна и НАЙТИСЬ, и не утечь —
    раньше (до фикса) DictionaryDetector матчил только именительный, vault оставался пустым,
    а «no leak» был бы тривиально (и обманчиво) верен на пустом vault."""
    tokenized, vault = _deperz_no_ner.tokenize(text)
    assert vault, f"склонённая форма не найдена вовсе (морфо-утечка): {text!r}"
    for value in vault.values():
        assert value not in tokenized, f"утечка: {value!r} осталась в {tokenized!r} (вход: {text!r})"


@given(text=same_value_different_case())
@_SETTINGS_NO_NER
def test_i2_roundtrip_case_variation_no_ner(text):
    """Целевой поиск бага: одна сущность, две разные капитализации в одном тексте."""
    tokenized, vault = _deperz_no_ner.tokenize(text)
    restored = _deperz_no_ner.detokenize(tokenized, vault)
    assert restored == text, f"round-trip сломан на разнице регистра: {text!r} -> {restored!r}"


@given(text=text_with_multiple_pii())
@_SETTINGS_NO_NER
def test_i3_consistency_no_ner(text):
    tokenized, vault = _deperz_no_ner.tokenize(text)
    # инъективность структурно гарантирована типом vault (dict token->value); проверяем
    # содержательный инвариант — одинаковое (после strip/lower) значение не породило два
    # разных токена одного типа.
    seen_by_normalized: dict[str, str] = {}
    for token, value in vault.items():
        key = value.strip().lower()
        if key in seen_by_normalized:
            assert seen_by_normalized[key] == token, (
                f"одно и то же значение {value!r} получило разные токены: "
                f"{seen_by_normalized[key]!r} и {token!r} (вход: {text!r})"
            )
        seen_by_normalized[key] = token


# ── те же инварианты с use_ner=True (если natasha установлена) ───────────────────────────


pytest.importorskip("natasha")

_deperz_with_ner = Deperz(dictionary=DICTIONARY, use_ner=True)
_deperz_with_ner.tokenize("прогрев")  # ленивая инициализация NatashaDetector один раз здесь


@given(text=text_with_embedded_pii())
@_SETTINGS_NER
def test_i1_no_leak_with_ner(text):
    tokenized, vault = _deperz_with_ner.tokenize(text)
    for value in vault.values():
        assert value not in tokenized, f"утечка: {value!r} осталась в {tokenized!r} (вход: {text!r})"


@given(text=text_with_embedded_pii())
@_SETTINGS_NER
def test_i2_roundtrip_identity_with_ner(text):
    tokenized, vault = _deperz_with_ner.tokenize(text)
    restored = _deperz_with_ner.detokenize(tokenized, vault)
    assert restored == text, f"round-trip сломан: {text!r} -> {tokenized!r} -> {restored!r}"


@given(text=same_value_different_case())
@_SETTINGS_NER
def test_i2_roundtrip_case_variation_with_ner(text):
    tokenized, vault = _deperz_with_ner.tokenize(text)
    restored = _deperz_with_ner.detokenize(tokenized, vault)
    assert restored == text, f"round-trip сломан на разнице регистра: {text!r} -> {restored!r}"


@given(text=text_with_multiple_pii())
@_SETTINGS_NER
def test_i3_consistency_with_ner(text):
    tokenized, vault = _deperz_with_ner.tokenize(text)
    seen_by_normalized: dict[str, str] = {}
    for token, value in vault.items():
        key = value.strip().lower()
        if key in seen_by_normalized:
            assert seen_by_normalized[key] == token, (
                f"одно и то же значение {value!r} получило разные токены: "
                f"{seen_by_normalized[key]!r} и {token!r} (вход: {text!r})"
            )
        seen_by_normalized[key] = token
