"""Словарный детектор: известные значения (клиенты, контакты, бренды).

Границы — юникод-safe lookaround по буквам/цифрам (`\\b` в стандартном re не работает на кириллице),
поэтому используется сторонний модуль `regex`, поддерживающий классы \\p{L}/\\p{N}.

Склонения (R4-фикс #3, decline=True по умолчанию): каждое словарное значение матчится не
только в точной (обычно именительной) форме, но и во всех падежных/числовых формах через
pymorphy3 — иначе «письмо Ивану Петрову» или «договор с Ромашкой» проходят мимо детектора
целиком (критичная утечка при use_ner=False — см. research/R4_adversarial_findings.md,
находка №1). pymorphy3 — ленивый импорт, опциональная зависимость (`pip install deperz[morph]`);
без неё detect() работает как раньше (точное совпадение), с одноразовым предупреждением.
"""

import warnings

import regex

from ..spans import Span

# Минимальная длина идентификатора: короче — совпало бы с обычными словами и убило бы
# осмысленность текста после токенизации. Действует на ИСХОДНУЮ фразу (до склонения).
MIN_IDENTIFIER_LEN = 4

# Приоритет словарных спанов: выше NER, ниже структурных (в т.ч. структурных без метки).
PRIORITY_DICTIONARY = 50

# Известные организационно-правовые формы — снимаем префикс, чтобы матчить и «голый» бренд.
_LEGAL_FORM_PREFIX_RE = regex.compile(
    r"^(ООО|ОАО|ЗАО|ПАО|АО|НАО|АНО|ИП|ГК|ПК)\s+", regex.IGNORECASE
)
_QUOTES_RE = regex.compile(r"^[«»\"'“”]+|[«»\"'“”]+$")

_missing_pymorphy_warned = False


def _org_variants(name: str) -> list[str]:
    """Варианты написания названия организации: полное, без орг-формы, без кавычек."""
    variants: list[str] = []
    seen: set[str] = set()

    def add(candidate: str) -> None:
        candidate = candidate.strip()
        if candidate and candidate not in seen:
            seen.add(candidate)
            variants.append(candidate)

    base = name.strip()
    add(base)
    no_form = _LEGAL_FORM_PREFIX_RE.sub("", base).strip()
    add(no_form)
    no_quotes = _QUOTES_RE.sub("", no_form).strip()
    add(no_quotes)
    return variants


def _get_morph_analyzer():
    """Ленивый MorphAnalyzer. None, если pymorphy3 не установлена — одноразовое предупреждение
    (не на каждый DictionaryDetector, на процесс), затем graceful fallback на точный матч."""
    global _missing_pymorphy_warned
    try:
        import pymorphy3
    except ImportError:
        if not _missing_pymorphy_warned:
            warnings.warn(
                "pymorphy3 не установлена — DictionaryDetector матчит только точную форму "
                "словарных значений, без склонений (пропустит «Ивану Петрову», «с Ромашкой» "
                "и т.п.). Установите: pip install deperz[morph]",
                stacklevel=3,
            )
            _missing_pymorphy_warned = True
        return None
    return pymorphy3.MorphAnalyzer()


def _word_forms(word: str, analyzer, cache: dict[str, list[str]]) -> list[str]:
    """Все словоформы слова (все падежи, ед.+мн. число) через pymorphy3 + исходное написание.

    Без analyzer (decline=False или pymorphy3 не установлена) — только слово как есть. Не
    пытаемся выбрать «грамматически верный» разбор среди неоднозначных (в отличие от
    deperz/morph.py, где это нужно для ПРАВИЛЬНОГО склонения при подстановке ответа) — здесь
    достаточно самого вероятного разбора pymorphy: цель — максимизировать recall матчинга по
    широкому набору форм, а не выбрать одну точную форму.
    """
    if word in cache:
        return cache[word]
    if analyzer is None:
        forms = [word]
    else:
        try:
            parsed = analyzer.parse(word)
            forms = sorted({f.word for f in parsed[0].lexeme} | {word}) if parsed else [word]
        except Exception:
            forms = [word]  # любая неожиданность pymorphy — fail-safe откат к точной форме
    cache[word] = forms
    return forms


def _phrase_to_pattern(phrase: str, analyzer, cache: dict[str, list[str]]) -> str:
    """Под-паттерн фразы: каждое слово — альтернация его словоформ (при склонении), слова
    соединены `\\s+`.

    Кросс-покрытие форм между словами многословной фразы ДОПУСТИМО по ТЗ (например, «Ивану
    Петрова» — дательный + родительный вперемешку — тоже матчнётся, хотя грамматически падежи
    не согласованы между словами): цель — recall, не грамматически строгое согласование
    падежей по всей фразе.

    ОСОЗНАННЫЙ TRADEOFF (намеренно не «чинится» умной эвристикой): склонённая форма короткого
    имени-омонима из словаря (например, «Вера» -> «веру»/«вере») совпадёт с обычным словом
    русского языка вне контекста персоны («верю в веру», «вера в проект») и даст лишнюю
    маскировку. Для словаря это приемлемо и даже желательно — раз пользователь явно занёс
    значение в словарь как ПДн, fail-closed отдаёт приоритет тому, чтобы не пропустить, а не
    тому, чтобы не перестараться. Это осознанные качели recall/precision в пользу recall для
    явно помеченных значений, а не забытый баг.
    """
    word_groups = []
    for word in phrase.split(" "):
        forms = _word_forms(word, analyzer, cache)
        escaped = [regex.escape(f, literal_spaces=True) for f in forms]
        word_groups.append("(?:" + "|".join(escaped) + ")")
    return r"\s+".join(word_groups)


def _build_alternation(phrases: list[str], analyzer, cache: dict[str, list[str]]) -> "regex.Pattern | None":
    """Собрать регулярку-альтернацию по фразам (со склонениями, если задан analyzer) с
    юникод-границами. Длинные фразы идут первыми, фразы короче MIN_IDENTIFIER_LEN отброшены.
    """
    cleaned = sorted(
        {p.strip() for p in phrases if len(p.strip()) >= MIN_IDENTIFIER_LEN},
        key=len,
        reverse=True,
    )
    if not cleaned:
        return None
    body = "|".join(_phrase_to_pattern(p, analyzer, cache) for p in cleaned)
    pattern = rf"(?<![\p{{L}}\p{{N}}])(?:{body})(?![\p{{L}}\p{{N}}])"
    return regex.compile(pattern, regex.IGNORECASE)


def _per_partial_variants(name: str) -> list[str]:
    """Частичные формы ФИО (инициалы + фамилия, имя + фамилия) для закрытия R4-находки №5."""
    words = [w for w in name.strip().split() if w]
    variants: list[str] = [name.strip()]
    if len(words) == 2:
        a, b = words
        variants.extend([
            f"{b} {a}",
            f"{a[0]}. {b}",
            f"{a[0]}.{b}",
            f"{b} {a[0]}.",
        ])
    elif len(words) == 3:
        # Поддерживаем оба порядка: «Имя Отчество Фамилия» и «Фамилия Имя Отчество»
        w0, w1, w2 = words
        if w1.lower().endswith(("ович", "евич", "ич", "овна", "евна", "ична")):
            first, patr, last = w0, w1, w2
        else:
            last, first, patr = w0, w1, w2
        variants.extend([
            f"{first} {last}",
            f"{last} {first}",
            f"{last} {first} {patr}",
            f"{first} {patr} {last}",
            f"{first[0]}. {patr[0]}. {last}",
            f"{first[0]}.{patr[0]}. {last}",
            f"{first[0]}.{patr[0]}.{last}",
            f"{last} {first[0]}. {patr[0]}.",
            f"{last} {first[0]}.{patr[0]}.",
            f"{first[0]}. {last}",
            f"{last} {first[0]}.",
        ])
    seen: set[str] = set()
    out: list[str] = []
    for v in variants:
        if v and v not in seen:
            seen.add(v)
            out.append(v)
    return out


class DictionaryDetector:
    """Детектор известных значений (напр. ФИО контактов, названия клиентов).

    entities: {entity_type: [известные строки]}, например {"PER": [...], "ORG": [...]}.
    Для ORG дополнительно генерируются варианты написания (без орг-формы, без кавычек) —
    чтобы ловить и «голый» бренд. Пустой словарь -> detect всегда возвращает [].

    decline=True (по умолчанию): матчатся все словоформы значения (падежи + число) через
    pymorphy3, не только точное написание — см. докстринг модуля про recall/precision
    tradeoff. Если pymorphy3 не установлена — автоматический откат к точному совпадению (как
    было раньше), с одноразовым предупреждением. decline=False — точное совпадение всегда,
    без обращения к pymorphy3.
    """

    def __init__(
        self,
        entities: dict[str, list[str]],
        decline: bool = True,
        match_partials: bool = True,
    ):
        self._patterns: dict[str, "regex.Pattern"] = {}
        analyzer = _get_morph_analyzer() if decline else None
        cache: dict[str, list[str]] = {}
        for entity_type, values in entities.items():
            phrases: list[str] = []
            for value in values:
                if entity_type == "ORG":
                    phrases.extend(_org_variants(value))
                elif entity_type == "PER" and match_partials:
                    phrases.extend(_per_partial_variants(value))
                else:
                    phrases.append(value)
            pattern = _build_alternation(phrases, analyzer, cache)
            if pattern is not None:
                self._patterns[entity_type] = pattern

    def detect(self, text: str) -> list[Span]:
        spans: list[Span] = []
        for entity_type, pattern in self._patterns.items():
            for m in pattern.finditer(text):
                spans.append(Span(m.start(), m.end(), entity_type, m.group(), PRIORITY_DICTIONARY))
        return spans
