"""Структурные детекторы: email, телефон, сумма, ИНН/ОГРН/КПП, IP, СНИЛС, карта, паспорт, счёт.

Проверенные регексы и проверки контрольных сумм для российских реквизитов и контактов. Там
маскировка была НЕОБРАТИМОЙ (значение -> плейсхолдер вида «[email]»); здесь детектор только
находит спаны — замену на номерные токены и ведение карты (vault) делает core.Deperz.

Приоритеты подобраны так, чтобы при пересечении спанов (resolve_overlaps в core) побеждали
более надёжные распознавания: реквизит/паспорт/счёт с явной меткой и чек-суммные типы
(ИНН/ОГРН/СНИЛС/карта) > email/IP > сумма > телефон. Это тот же порядок, что и
последовательные .replace() в redact.ts (реквизиты — до телефонов, иначе 12-значный ИНН
склеился бы в «[телефон]») — расширенный по итогам R3 (research/R3_findings.md) на новые типы.
"""

import re

from ..spans import Span

# Email: локальная часть @ домен. Простой и строгий паттерн — не цепляет обычный текст.
EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")

# Кириллица -> латиница конфузаблы (визуально неотличимые буквы) — R4-фикс #4. Только буквы,
# реально совпадающие по начертанию с латиницей; список сознательно не расширяем «на всякий
# случай» (минимализм + меньше риска ложных совпадений).
_CYRILLIC_TO_LATIN_CONFUSABLES = str.maketrans(
    "аеорсхукмнвтАЕОРСХУКМНВТ",
    "aeopcxykmhbtAEOPCXYKMHBT",
)

# Телефоны: +7/8/международные с разделителями (пробел/дефис/скобки). Разделитель между
# цифрами — ноль-и-более символов из [пробел/дефис/скобка]: так ловятся форматы вида
# «8 (916) 000 11 22». Точка НЕ разделитель — это отсекает номера пунктов нормативки вида
# «п. 4.2.1» (там цифры разделены точками, а не пробелом/дефисом/скобкой).
# Верхняя граница {9,11} (итого 10-12 цифр, R3-харденинг): без неё паттерн жадно проглатывал
# 16-значные карты и 20-значные счета целиком как «телефон» — теперь их ловят CARD/ACCOUNT
# (выше приоритетом, см. ниже), а PHONE ограничен реалистичной длиной номера.
PHONE_RE = re.compile(r"\+?\d(?:[\s\-()]*\d){9,11}")
# Диапазон «4-6 цифр-4-6 цифр» без пробелов и скобок телефоном не считаем.
# ponytail: номер, записанный ровно так («84951-234567»), пропустим; уточнять по живым данным
NUM_RANGE_RE = re.compile(r"\d{4,6}-\d{4,6}")

# IP-адрес (IPv4): строго 4 октета 0-255 через точку. Диапазон октета не даёт спутать с
# номером норматива вида «СП 484.1311500.2020» — там сегменты вроде «1311500» вне 0-255 и не
# по 1-3 цифры, ни один октет-альтернативы их не съедает целиком.
IP_RE = re.compile(r"\b(?:(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)\.){3}(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)\b")

# СНИЛС: «XXX-XXX-XXX YY» (по одному пробелу перед контрольными цифрами) либо слитно 11
# цифр. Маскируем только при валидной контрольной сумме (см. is_valid_snils) — как ИНН/ОГРН.
SNILS_RE = re.compile(r"\b\d{3}-\d{3}-\d{3}\s\d{2}\b|\b\d{11}\b")

# Банковская карта: 16 цифр группами по 4, разделитель — пробел/дефис либо ничего. Маскируем
# только при валидной сумме Луна (is_valid_luhn) — так отсекаются случайные 16-значные числа.
CARD_RE = re.compile(r"\b\d{4}[\s-]?\d{4}[\s-]?\d{4}[\s-]?\d{4}\b")

# Паспорт РФ: только по МЕТКЕ («паспорт»/«серия … номер …») — контрольной суммы у паспорта
# нет, поэтому без метки маскировать 4+6-значные числа было бы небезопасно для полезности
# (случайные пары чисел в тексте). Метка + 4 цифры серии + (опц. №/номер) + 6 цифр номера.
PASSPORT_RE = re.compile(
    r"(?:паспорт[а-я]*\s*(?:сери[яи])?|сери[яи])"
    r"(?:\s+(?:РФ|России))?"
    r"[\s№.:-]*(\d{4})[\s№.:-]*(?:номер[а-я]*|№|N)?[\s.:-]*(\d{6})\b",
    re.IGNORECASE,
)

# Расчётный счёт: только по МЕТКЕ («р/с», «расчётный счёт», «счёт №») + 20 цифр — без чек-суммы
# и без метки 20-значное число слишком легко спутать со случайным набором цифр.
ACCOUNT_RE = re.compile(
    r"(?:р/с|расч[её]тный\s+сч[её]т|сч[её]т)\s*(?:№|N)?\s*[:]?\s*(\d{20})\b",
    re.IGNORECASE,
)

# Денежная сумма: число (с пробелами/точками/запятыми как разделителями разрядов) + денежный
# маркер (₽ / руб / рубль… / р.), опционально через масштаб (тыс./млн/млрд). Маркер —
# обязательный якорь: номер нормы/таблицы/года без «руб/₽» не трогается.
MONEY_RE = re.compile(
    r"\d[\d\s.,]*\s*"
    r"(?:тыс\.?|млн\.?|млрд\.?|тысяч[а-яА-Я]*|миллион[а-яА-Я]*|миллиард[а-яА-Я]*)?\s*"
    r"(?:₽|руб(?:\.|л[а-яА-Я]+)?|р\.)",
    re.IGNORECASE,
)

# Реквизиты с ЯВНОЙ меткой: ИНН/ОГРН/ОГРНИП/КПП + число 9-15 цифр. Требование цифр после
# метки снимает коллизию с «КПП» как контрольно-пропускным пунктом (без цифр — не трогаем).
# Fail-closed: помеченный реквизит маскируем без проверки контрольной суммы.
LABELED_REQUISITE_RE = re.compile(r"(ИНН|ОГРНИП|ОГРН|КПП)[\s:№]*\d{9,15}\b", re.IGNORECASE)

# Без метки: сплошная последовательность 10-15 цифр — кандидат в ИНН(10/12)/ОГРН(13)/
# ОГРНИП(15). Отбираем только прошедшие контрольную сумму (см. is_valid_inn/is_valid_ogrn) —
# это и отсекает номера СП/ГОСТ/годов, которые не проходят проверку.
BARE_DIGITS_RE = re.compile(r"\b\d{10,15}\b")

# Приоритеты (больше = важнее при разрешении пересечений). Новые метка-заякоренные типы
# (PASSPORT/ACCOUNT) — тот же уровень, что и помеченные реквизиты; новые чек-суммные
# (SNILS/CARD) — тот же уровень, что ИНН/ОГРН по контрольной сумме. Оба выше EMAIL/IP/MONEY/
# PHONE — все они попадают в BARE_DIGITS/PHONE_RE диапазон цифр и должны быть перебиты.
PRIORITY_LABELED_REQUISITE = 100
PRIORITY_VALID_CHECKSUM = 95
PRIORITY_EMAIL = 90
PRIORITY_IP = 90
PRIORITY_MONEY = 85
PRIORITY_PHONE = 80


def is_valid_inn(digits: str) -> bool:
    """Контрольная сумма ИНН (10 или 12 цифр) — по алгоритму ФНС. Отсекает случайные числа."""
    if len(digits) == 10:
        c = (2, 4, 10, 3, 5, 9, 4, 6, 8)
        total = sum(k * int(digits[i]) for i, k in enumerate(c))
        return (total % 11) % 10 == int(digits[9])
    if len(digits) == 12:
        c1 = (7, 2, 4, 10, 3, 5, 9, 4, 6, 8)
        c2 = (3, 7, 2, 4, 10, 3, 5, 9, 4, 6, 8)
        n1 = (sum(k * int(digits[i]) for i, k in enumerate(c1)) % 11) % 10
        n2 = (sum(k * int(digits[i]) for i, k in enumerate(c2)) % 11) % 10
        return n1 == int(digits[10]) and n2 == int(digits[11])
    return False


def is_valid_ogrn(digits: str) -> bool:
    """Контрольная сумма ОГРН (13 цифр) / ОГРНИП (15 цифр)."""
    if len(digits) == 13:
        control = (int(digits[:12]) % 11) % 10
        return control == int(digits[12])
    if len(digits) == 15:
        control = (int(digits[:14]) % 13) % 10
        return control == int(digits[14])
    return False


def is_valid_snils(digits: str) -> bool:
    """Контрольная сумма СНИЛС (11 цифр: 9 базовых + 2 контрольные). Отсекает случайные числа."""
    if len(digits) != 11:
        return False
    base, control = digits[:9], int(digits[9:])
    total = sum(int(d) * (9 - i) for i, d in enumerate(base))
    if total < 100:
        checksum = total
    elif total in (100, 101):
        checksum = 0
    else:
        remainder = total % 101
        checksum = 0 if remainder in (100, 101) else remainder
    return checksum == control


def is_valid_luhn(digits: str) -> bool:
    """Алгоритм Луна (банковские карты). Отсекает случайные 16-значные числа."""
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch)
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def _requisite_type_by_label(label: str) -> str:
    """Тип сущности по метке реквизита (ОГРН/ОГРНИП -> OGRN, КПП -> KPP, иначе -> INN)."""
    upper = label.upper()
    if upper.startswith("ОГРН"):
        return "OGRN"
    if upper == "КПП":
        return "KPP"
    return "INN"


def _find_email_homoglyphs(text: str) -> list[Span]:
    """EMAIL с кириллическими конфузаблами внутри («exаmple.com» с кириллической «а») —
    R4-фикс #4. Сворачиваем ТЕНЕВУЮ копию текста кир->лат (посимвольно, длина не меняется —
    офсеты совпадают с оригиналом) и матчим EMAIL_RE на ней; сам спан и его value берём из
    ОРИГИНАЛЬНОГО текста (маскировать нужно то, что реально написано).

    Консервативно: не создаёт новых ложных срабатываний на обычном тексте — EMAIL_RE требует
    буквальный «@», а обычная русская проза его не содержит вообще, так что подмена букв вне
    уже-похожего-на-email фрагмента ни на что не влияет.
    """
    shadow = text.translate(_CYRILLIC_TO_LATIN_CONFUSABLES)
    spans: list[Span] = []
    for m in EMAIL_RE.finditer(shadow):
        start, end = m.start(), m.end()
        original = text[start:end]
        if original == m.group():
            continue  # без кириллических букв внутри — уже поймано обычным проходом выше
        spans.append(Span(start, end, "EMAIL", original, PRIORITY_EMAIL))
    return spans


def detect(text: str) -> list[Span]:
    """Найти структурные ПДн в тексте: EMAIL, PHONE, MONEY, INN, OGRN, KPP, IP, SNILS, CARD,
    PASSPORT, ACCOUNT.

    Возвращает только спаны (без замены) — возможно пересекающиеся между собой (например,
    реквизит по метке и «голый» телефон на тех же цифрах). Разрешение пересечений — забота
    вызывающего кода (core.Deperz через resolve_overlaps). Порядок вызова ниже значения не
    имеет (порядок определяют priority-константы), но метка-заякоренные и чек-суммные типы
    идут раньше PHONE по тексту функции для читаемости — тот же порядок, что и в приоритетах.
    """
    spans: list[Span] = []

    for m in EMAIL_RE.finditer(text):
        spans.append(Span(m.start(), m.end(), "EMAIL", m.group(), PRIORITY_EMAIL))

    spans.extend(_find_email_homoglyphs(text))

    for m in IP_RE.finditer(text):
        spans.append(Span(m.start(), m.end(), "IP", m.group(), PRIORITY_IP))

    for m in MONEY_RE.finditer(text):
        spans.append(Span(m.start(), m.end(), "MONEY", m.group(), PRIORITY_MONEY))

    for m in LABELED_REQUISITE_RE.finditer(text):
        entity_type = _requisite_type_by_label(m.group(1))
        spans.append(
            Span(m.start(), m.end(), entity_type, m.group(), PRIORITY_LABELED_REQUISITE)
        )

    for m in PASSPORT_RE.finditer(text):
        spans.append(Span(m.start(), m.end(), "PASSPORT", m.group(), PRIORITY_LABELED_REQUISITE))

    for m in ACCOUNT_RE.finditer(text):
        spans.append(Span(m.start(), m.end(), "ACCOUNT", m.group(), PRIORITY_LABELED_REQUISITE))

    for m in BARE_DIGITS_RE.finditer(text):
        digits = m.group()
        if len(digits) in (13, 15) and is_valid_ogrn(digits):
            spans.append(Span(m.start(), m.end(), "OGRN", digits, PRIORITY_VALID_CHECKSUM))
        elif len(digits) in (10, 12) and is_valid_inn(digits):
            spans.append(Span(m.start(), m.end(), "INN", digits, PRIORITY_VALID_CHECKSUM))

    for m in SNILS_RE.finditer(text):
        digits = re.sub(r"\D", "", m.group())
        if is_valid_snils(digits):
            spans.append(Span(m.start(), m.end(), "SNILS", m.group(), PRIORITY_VALID_CHECKSUM))

    for m in CARD_RE.finditer(text):
        digits = re.sub(r"\D", "", m.group())
        if is_valid_luhn(digits):
            spans.append(Span(m.start(), m.end(), "CARD", m.group(), PRIORITY_VALID_CHECKSUM))

    for m in PHONE_RE.finditer(text):
        if NUM_RANGE_RE.fullmatch(m.group()):
            continue  # «10000-30000 ms» в описаниях инструментов Codex — диапазон, а не номер
        spans.append(Span(m.start(), m.end(), "PHONE", m.group(), PRIORITY_PHONE))

    for m in BIRTHDATE_RE.finditer(text):
        # Маскируем саму дату (group 1 или 2), сохраняя контекстную метку («дата рождения: ...»)
        grp = 1 if m.group(1) is not None else 2
        spans.append(Span(m.start(grp), m.end(grp), "BIRTHDATE", m.group(grp), PRIORITY_LABELED_REQUISITE))

    for m in PLATE_RE.finditer(text):
        spans.append(Span(m.start(), m.end(), "PLATE", m.group(), PRIORITY_VALID_CHECKSUM))

    for m in ADDRESS_RE.finditer(text):
        spans.append(Span(m.start(), m.end(), "ADDRESS", m.group(), PRIORITY_LABELED_REQUISITE))

    return spans


# Контекстная дата рождения: DD.MM.YYYY после/перед маркером рождения (не ловит даты договоров).
BIRTHDATE_RE = re.compile(
    r"(?:(?:дат[аеуы]\s+рождения|д\.?\s*р\.?|родил(?:ся|ась)|рожд\.?)\s*[:—–-]?\s*)"
    r"((?:0[1-9]|[12]\d|3[01])\.(?:0[1-9]|1[0-2])\.(?:19[2-9]\d|20[0-2]\d))"
    r"|((?:0[1-9]|[12]\d|3[01])\.(?:0[1-9]|1[0-2])\.(?:19[2-9]\d|20[0-2]\d))(?=\s*г\.?\s*р\.?)",
    re.IGNORECASE,
)

# Госномер автомобиля РФ (ГОСТ Р 50577): допустимые буквы АВЕКМНОРСТУХ (кириллица).
PLATE_RE = re.compile(
    r"(?<![А-ЯЁа-яёA-Za-z0-9])[АВЕКМНОРСТУХавекмнорстух]\s?\d{3}\s?[АВЕКМНОРСТУХавекмнорстух]{2}\s?\d{2,3}(?![А-ЯЁа-яёA-Za-z0-9])"
)

# Структурированный почтовый адрес РФ: [индекс,] [г. Город,] ул./пр-т/... Улица, д. N[, корп./стр.][, кв./оф.]
ADDRESS_RE = re.compile(
    r"(?:(?<!\d)\d{6}\s*,\s*)?"
    r"(?:(?:г\.|город|пос\.|пгт\.?|дер\.|д\.|с\.|село)\s+[А-ЯЁ][А-ЯЁа-яё\-]+(?:\s+[А-ЯЁ][А-ЯЁа-яё\-]+)?\s*,\s*)?"
    r"(?:ул\.|улица|пр-т\.?|пр\.|проспект|пер\.|переулок|б-р\.?|бульвар|ш\.|шоссе|наб\.|набережная|пл\.|площадь)\s+"
    r"[А-ЯЁа-яё0-9\-]+(?:\s+[А-ЯЁа-яё0-9\-]+){0,2}\s*,\s*"
    r"(?:д\.|дом)\s*\d+[А-ЯЁа-яё/\-]*"
    r"(?:\s*,\s*(?:корп\.|к\.|стр\.|с\.|лит\.)\s*[0-9А-ЯЁа-яё]+)?"
    r"(?:\s*,\s*(?:кв\.|квартира|оф\.|офис|пом\.|помещение)\s*[0-9А-ЯЁа-яё]+)?",
    re.IGNORECASE,
)
