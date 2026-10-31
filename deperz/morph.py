"""Опциональная русская морфология для detokenize (см. research/R2_findings.md).

Импорт pymorphy3 — ЛЕНИВЫЙ (только внутри inflect_name), чтобы deperz.core работал и без
установленной pymorphy3. Устанавливается опционально: `pip install deperz[morph]`.

Покрытие сознательно ограничено ПРОСТЫМ ПРЕДЛОЖНЫМ УПРАВЛЕНИЕМ (предлог непосредственно
перед токеном). Беспредложные конструкции (например, творительный агенса пассива: «отчёт
согласован Иваном Петровым») и составные предлоги («со стороны») НЕ определяются — это
задокументированное ограничение (R2_findings.md), а не забытый баг: их надёжное определение
требует полноценного синтаксического разбора на каждый detokenize, что несоразмерно дорого
для косметической полировки падежей.
"""

_INSTALL_HINT = "pymorphy3 не установлена. Установите дополнительную зависимость: pip install deperz[morph]"

# Падеж по предлогу непосредственно перед токеном (коды pymorphy: gent/datv/accs/ablt/loct).
# с/со могут управлять и родительным («с горы»), и творительным («с директором») — берём
# ablt как более частый в деловом тексте случай (совместность), это осознанное упрощение.
PREPOSITION_CASE = {
    "для": "gent", "у": "gent", "от": "gent", "ото": "gent", "до": "gent",
    "из": "gent", "изо": "gent", "без": "gent", "около": "gent", "возле": "gent",
    "к": "datv", "ко": "datv", "по": "datv",
    "о": "loct", "об": "loct", "обо": "loct", "при": "loct",
    "с": "ablt", "со": "ablt",
    "через": "accs", "про": "accs", "сквозь": "accs",
}

# Символы, которые пропускаем, сканируя назад от токена в поисках предлога: пробелы и
# кавычки/«ёлочки» — GLM нередко оборачивает токен в кавычки при цитировании.
_SKIP_CHARS = set(" \t\n\"'«»„“”‚’`")

_analyzer = None  # ленивый кэш MorphAnalyzer — словари грузятся один раз на процесс


def _get_analyzer():
    global _analyzer
    if _analyzer is None:
        try:
            import pymorphy3
        except ImportError as exc:
            raise ImportError(_INSTALL_HINT) from exc
        _analyzer = pymorphy3.MorphAnalyzer()
    return _analyzer


def detect_case(text: str, token_pos: int) -> str | None:
    """Определить падеж слота по предлогу непосредственно перед токеном.

    token_pos — индекс начала токена в text. Сканирует назад, пропуская пробелы и открывающие
    кавычки, до ближайшего слова; если это известный предлог — возвращает падеж (код pymorphy:
    'gent'|'datv'|'accs'|'ablt'|'loct'). Если предлога нет — None (слот считаем именительным,
    наивная подстановка). Не требует pymorphy3 — чистая работа с текстом.
    """
    i = token_pos
    while i > 0 and text[i - 1] in _SKIP_CHARS:
        i -= 1
    end = i
    while i > 0 and text[i - 1].isalpha():
        i -= 1
    word = text[i:end]
    if not word:
        return None
    return PREPOSITION_CASE.get(word.lower())


def _name_like_parses(word: str, analyzer):
    """Разборы pymorphy, помеченные как часть личного имени (Name/Surn/Patr)."""
    return [p for p in analyzer.parse(word) if {"Name", "Surn", "Patr"} & set(p.tag.grammemes)]


def _nominative_anchor(word: str, analyzer):
    """Вернуть Parse в именительном падеже ЕДИНСТВЕННОГО числа для слова — части имени, либо None.

    Значение в vault может быть уже в косвенном падеже (NER берёт поверхностную форму из
    текста «Марии Соколовой», не лемму) — поэтому сначала явно нормализуем к именительному
    (через разбор, помеченный Name/Surn/Patr), и только потом склоняем в целевой падеж.
    Так же чинит гендерную неоднозначность фамилий на -ова/-ева (см. R2_findings.md): среди
    разборов предпочитаем уже помеченный именительным, а не первый по вероятности.

    ВАЖНО: требуем ЯВНО и nomn, и sing. Без sing самая частая ошибка — для форм вида «Марии»
    (омоним родительного/дательного/предложного ЕДИНСТВЕННОГО и именительного МНОЖЕСТВЕННОГО
    числа «Марии» = «несколько Марий») pymorphy иногда среди разборов, помеченных nomn, отдаёт
    именно множественное число, и склонение съезжает («Марии» -> твор. «Мариями» вместо
    «Марией»). Имена собственные в deperz всегда единственного числа — форсируем это явно.
    """
    candidates = _name_like_parses(word, analyzer)
    if not candidates:
        return None
    for p in candidates:
        if "nomn" in p.tag and "sing" in p.tag:
            return p
    normalized = candidates[0].inflect({"nomn", "sing"})
    return normalized


def inflect_name(value: str, case: str) -> str:
    """Склонить (возможно многословное) личное имя в заданный падеж pymorphy ('gent'/'datv'/…).

    Консервативно (fail-safe): склоняет значение, ТОЛЬКО если хотя бы одно его слово
    распознано pymorphy как часть личного имени (Name/Surn/Patr). Иначе — и при любой другой
    неудаче склонения отдельного слова (несклоняемая иностранная фамилия, ошибка pymorphy) —
    возвращает исходное значение без изменений. Наружу никогда не бросает исключение из-за
    неудачи склонения; ImportError бросается только если сама pymorphy3 не установлена.
    """
    analyzer = _get_analyzer()

    words = value.split(" ")
    anchors = [_nominative_anchor(w, analyzer) for w in words]
    if not any(a is not None for a in anchors):
        return value  # ни одно слово не похоже на личное имя — не трогаем (email/ИНН/ORG/...)

    result_words = []
    for word, anchor in zip(words, anchors):
        if anchor is None:
            result_words.append(word)
            continue
        try:
            inflected = anchor.word if case == "nomn" else anchor.inflect({case, "sing"})
            new_word = inflected if isinstance(inflected, str) else (inflected.word if inflected else word)
        except Exception:
            new_word = word  # любая неудача склонения слова — откат к исходному, без исключений наружу
        if word[:1].isupper():
            new_word = new_word[:1].upper() + new_word[1:]
        result_words.append(new_word)

    return " ".join(result_words)
