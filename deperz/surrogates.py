"""Генератор реалистичного словаря замены (суррогатов) по Приказу РКН № 140.

Реализует метод изменения состава или семантики путём замены значений атрибутов ПДн на
случайные значения, не относящиеся к субъекту (п. 9 пп. 3 Приложения № 2 Приказа
Роскомнадзора от 19.06.2025 № 140), а также искажение количественных атрибутов (п. 8).

Свойства:
  - сохраняет формат, пол и падеж русских ФИО (при наличии pymorphy3);
  - генерирует математически валидные по контрольным суммам синтетические реквизиты
    (ИНН 10/12, ОГРН 13/15, СНИЛС, карта по алгоритму Луна) из безопасных диапазонов;
  - гарантирует несовпадение суррогата с исходным значением и с уже занятыми строками;
  - поддерживает пользовательский словарь замен (`custom_replacements`).
"""

from __future__ import annotations

import random
import re

_MALE_FIRST = [
    "Алексей", "Андрей", "Антон", "Артём", "Борис", "Вадим", "Валерий", "Виктор",
    "Владимир", "Геннадий", "Георгий", "Григорий", "Денис", "Дмитрий", "Евгений", "Егор",
    "Игорь", "Илья", "Кирилл", "Константин", "Леонид", "Максим", "Михаил", "Никита",
    "Николай", "Олег", "Павел", "Пётр", "Роман", "Сергей", "Станислав", "Фёдор",
]
_MALE_PATR = [
    "Алексеевич", "Андреевич", "Борисович", "Викторович", "Владимирович", "Геннадьевич",
    "Дмитриевич", "Евгеньевич", "Игоревич", "Константинович", "Леонидович", "Михайлович",
    "Николаевич", "Олегович", "Павлович", "Петрович", "Романович", "Сергеевич",
]
_MALE_LAST = [
    "Абрамов", "Алексеев", "Андреев", "Белов", "Богданов", "Васильев", "Власов", "Волков",
    "Воробьёв", "Голубев", "Громов", "Давыдов", "Егоров", "Жуков", "Зайцев", "Захаров",
    "Калинин", "Карпов", "Киселёв", "Ковалёв", "Козлов", "Комаров", "Королёв", "Крылов",
    "Кудрявцев", "Кузнецов", "Лебедев", "Макаров", "Максимов", "Мельников", "Миронов", "Морозов",
]

_FEMALE_FIRST = [
    "Алина", "Алла", "Анастасия", "Анна", "Валентина", "Валерия", "Вера", "Вероника",
    "Виктория", "Галина", "Дарья", "Евгения", "Екатерина", "Елена", "Ирина", "Кристина",
    "Ксения", "Лариса", "Любовь", "Людмила", "Маргарита", "Марина", "Мария", "Надежда",
    "Наталья", "Оксана", "Ольга", "Полина", "Светлана", "София", "Татьяна", "Юлия",
]
_FEMALE_PATR = [
    "Алексеевна", "Андреевна", "Борисовна", "Викторовна", "Владимировна", "Геннадьевна",
    "Дмитриевна", "Евгеньевна", "Игоревна", "Константиновна", "Леонидовна", "Михайловна",
    "Николаевна", "Олеговна", "Павловна", "Петровна", "Романовна", "Сергеевна",
]
_FEMALE_LAST = [
    "Абрамова", "Алексеева", "Андреева", "Белова", "Богданова", "Васильева", "Власова", "Волкова",
    "Воробьёва", "Голубева", "Громова", "Давыдова", "Егорова", "Жукова", "Зайцева", "Захарова",
    "Калинина", "Карпова", "Киселёва", "Ковалёва", "Козлова", "Комарова", "Королёва", "Крылова",
    "Кудрявцева", "Кузнецова", "Лебедева", "Макарова", "Максимова", "Мельникова", "Миронова", "Морозова",
]

_ORG_NAMES = [
    "Вектор-Сервис", "Север-Логистика", "Орбита-Тех", "Гранит-Строй", "Меридиан-Групп",
    "Спектр-Инжиниринг", "Горизонт-Трейд", "Импульс-Проект", "Квант-Системы", "Атлант-Снаб",
    "Ресурс-Оптима", "Маяк-Девелопмент", "Синтез-Лаб", "Монолит-Консалтинг", "Полюс-Инвест",
    "Альянс-Решения", "Формат-Партнёр", "Контур-Плюс", "Базис-Техно", "Призма-Софт",
]

_LOC_NAMES = [
    "Озёрск", "Заречный", "Светлогорск", "Березовский", "Сосновоборск",
    "Мирный", "Приморск", "Североморск", "Новоуральск", "Речной",
]

_STREETS = [
    "ул. Садовая", "ул. Лесная", "ул. Школьная", "ул. Новая", "ул. Центральная",
    "пр-т Мира", "ул. Набережная", "ул. Парковая", "ул. Строителей", "ул. Заводская",
]

_ORG_PREFIX_RE = re.compile(r"^(ООО|ОАО|ЗАО|ПАО|АО|НАО|АНО|ИП|ГК|ПК)\s+", re.IGNORECASE)
_INITIAL_RE = re.compile(r"^[А-ЯЁA-Z]\.$")
_MONEY_NUM_RE = re.compile(r"(\d(?:[\d\s\u00a0]*\d)?(?:[.,]\d+)?)")
_PLATE_LETTERS = "АВЕКМНОРСТУХ"

_morph_analyzer = None
_morph_checked = False


def _get_morph():
    global _morph_analyzer, _morph_checked
    if not _morph_checked:
        _morph_checked = True
        try:
            import pymorphy3
            _morph_analyzer = pymorphy3.MorphAnalyzer()
        except ImportError:
            _morph_analyzer = None
    return _morph_analyzer


def _detect_gender_and_case(words: list[str]) -> tuple[str, str | None]:
    """Определить пол ('masc' | 'femn') и падеж ('nomn' | 'gent' | ...) по ФИО.

    Приоритет определения пола:
      1. Отчество (однозначно различает род: -ович/-евич vs -овна/-евна).
      2. Имя (исключает омонимию женской фамилии в им.п. «Соколова» с мужской в род.п.).
      3. Голосование остальных слов.
    """
    morph = _get_morph()
    case = None
    patr_gender: str | None = None
    name_gender: str | None = None
    votes = {"masc": 0, "femn": 0}

    for w in words:
        lw = w.lower()
        if lw.endswith(("овна", "евна", "ична", "овны", "евны", "овне", "евне", "овну", "евну", "овной", "евной")):
            patr_gender = "femn"
        elif lw.endswith(("ович", "евич", "ич", "овича", "евича", "овичу", "евичу", "овичем", "евичем", "овиче", "евиче")):
            patr_gender = "masc"

    if morph is not None:
        for w in words:
            if _INITIAL_RE.match(w):
                continue
            parses = morph.parse(w)
            if not parses:
                continue
            # Предпочитаем именительный падеж среди Name/Patr/Surn, если есть, чтобы «Соколова» не ушла в masc/gent
            person_parses = [p for p in parses if {"Name", "Surn", "Patr"} & p.tag.grammemes]
            best = person_parses[0] if person_parses else parses[0]
            if "Patr" in best.tag and patr_gender is None:
                if "femn" in best.tag:
                    patr_gender = "femn"
                elif "masc" in best.tag:
                    patr_gender = "masc"
            if "Name" in best.tag and name_gender is None:
                if "femn" in best.tag:
                    name_gender = "femn"
                elif "masc" in best.tag:
                    name_gender = "masc"
            if "femn" in best.tag:
                votes["femn"] += 1
            elif "masc" in best.tag:
                votes["masc"] += 1
            if case is None and best.tag.case:
                case = best.tag.case

        gender = patr_gender or name_gender or ("femn" if votes["femn"] > votes["masc"] else "masc")
        return gender, case

    if patr_gender:
        return patr_gender, None
    for w in words:
        lw = w.lower()
        if lw.endswith(("ова", "ева", "ина", "ая", "овой", "евой", "иной")):
            return "femn", None
    return "masc", None


def _inflect_phrase(phrase: str, target_case: str | None) -> str:
    if not target_case or target_case == "nomn":
        return phrase
    morph = _get_morph()
    if morph is None:
        return phrase
    out: list[str] = []
    for token in phrase.split():
        if _INITIAL_RE.match(token):
            out.append(token)
            continue
        parses = morph.parse(token)
        if not parses:
            out.append(token)
            continue
        best = next((p for p in parses if {"Name", "Surn", "Patr"} & p.tag.grammemes), parses[0])
        inflected = best.inflect({target_case})
        if inflected:
            word = inflected.word
            out.append(word.capitalize() if token[0].isupper() else word)
        else:
            out.append(token)
    return " ".join(out)


def _make_valid_inn(rng: random.Random, length: int = 10) -> str:
    """Сгенерировать валидный по контрольным цифрам ИНН (префикс 99 — безопасный диапазон)."""
    if length == 12:
        base = [9, 9] + [rng.randint(0, 9) for _ in range(8)]
        w11 = (7, 2, 4, 10, 3, 5, 9, 4, 6, 8)
        w12 = (3, 7, 2, 4, 10, 3, 5, 9, 4, 6, 8)
        c11 = sum(a * b for a, b in zip(base, w11)) % 11 % 10
        base.append(c11)
        c12 = sum(a * b for a, b in zip(base, w12)) % 11 % 10
        base.append(c12)
        return "".join(str(d) for d in base)
    base = [9, 9] + [rng.randint(0, 9) for _ in range(7)]
    w10 = (2, 4, 10, 3, 5, 9, 4, 6, 8)
    c10 = sum(a * b for a, b in zip(base, w10)) % 11 % 10
    base.append(c10)
    return "".join(str(d) for d in base)


def _make_valid_ogrn(rng: random.Random, length: int = 13) -> str:
    if length == 15:
        head = "399" + "".join(str(rng.randint(0, 9)) for _ in range(11))
        check = int(head) % 13 % 10
        return f"{head}{check}"
    head = "199" + "".join(str(rng.randint(0, 9)) for _ in range(9))
    check = int(head) % 11 % 10
    return f"{head}{check}"


def _make_valid_snils(rng: random.Random) -> str:
    body = "900" + "".join(str(rng.randint(0, 9)) for _ in range(6))
    total = sum(int(d) * (9 - i) for i, d in enumerate(body))
    if total < 100:
        check = total
    elif total in (100, 101):
        check = 0
    else:
        check = total % 101
        if check == 100:
            check = 0
    return f"{body[:3]}-{body[3:6]}-{body[6:9]} {check:02d}"


def _make_valid_card(rng: random.Random) -> str:
    digits = [4, 0, 0, 0, 0, 0] + [rng.randint(0, 9) for _ in range(9)]
    # Luhn check digit
    total = 0
    for idx, d in enumerate(reversed(digits)):
        if idx % 2 == 0:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    check = (10 - (total % 10)) % 10
    digits.append(check)
    s = "".join(str(d) for d in digits)
    return f"{s[:4]} {s[4:8]} {s[8:12]} {s[12:]}"


class SurrogateGenerator:
    """Генератор реалистичных суррогатов для словаря замены (Приказ РКН № 140)."""

    def __init__(
        self,
        seed: int | None = None,
        custom_replacements: dict[str, str] | None = None,
    ) -> None:
        self._rng: random.Random = random.Random(seed) if seed is not None else random.SystemRandom()
        self._custom_exact: dict[str, str] = dict(custom_replacements or {})
        self._custom_lower: dict[str, str] = {k.strip().lower(): v for k, v in self._custom_exact.items()}

    def generate(self, entity_type: str, original: str, used: set[str], counter: int) -> str:
        """Вернуть уникальный реалистичный суррогат, не совпадающий с original и used."""
        stripped = original.strip()
        if stripped in self._custom_exact:
            return self._custom_exact[stripped]
        if stripped.lower() in self._custom_lower:
            return self._custom_lower[stripped.lower()]

        for attempt in range(40):
            candidate = self._generate_once(entity_type, stripped, counter + attempt)
            if candidate.lower() != stripped.lower() and candidate not in used:
                return candidate
        return f"[{entity_type}_{counter}]"

    def _generate_once(self, entity_type: str, original: str, idx: int) -> str:
        rng = self._rng
        if entity_type == "PER":
            return self._gen_person(original)
        if entity_type == "ORG":
            return self._gen_org(original)
        if entity_type == "LOC":
            city = rng.choice(_LOC_NAMES)
            if original.lower().startswith("г."):
                return f"г. {city}"
            return city
        if entity_type == "ADDRESS":
            city = rng.choice(_LOC_NAMES)
            street = rng.choice(_STREETS)
            house = rng.randint(1, 95)
            flat = rng.randint(1, 140)
            return f"100{rng.randint(100, 999)}, г. {city}, {street}, д. {house}, кв. {flat}"
        if entity_type == "EMAIL":
            return f"contact{idx}@example.org"
        if entity_type == "PHONE":
            prefix = "8" if original.startswith("8") else "+7"
            tail = f"{rng.randint(100, 999)}-{rng.randint(10, 99)}-{rng.randint(10, 99)}"
            return f"{prefix} 999 {tail}"
        if entity_type == "INN":
            digits = re.sub(r"\D", "", original)
            return _make_valid_inn(rng, 12 if len(digits) == 12 else 10)
        if entity_type == "OGRN":
            digits = re.sub(r"\D", "", original)
            return _make_valid_ogrn(rng, 15 if len(digits) == 15 else 13)
        if entity_type == "SNILS":
            return _make_valid_snils(rng)
        if entity_type == "KPP":
            return f"990101{rng.randint(100, 999)}"
        if entity_type == "CARD":
            return _make_valid_card(rng)
        if entity_type == "ACCOUNT":
            return f"407028100000000{rng.randint(10000, 99999)}"
        if entity_type == "PASSPORT":
            sep = " № " if "№" in original else " "
            return f"000{rng.randint(1, 9)}{sep}{rng.randint(100000, 999999)}"
        if entity_type == "BIRTHDATE":
            day = rng.randint(1, 28)
            month = rng.randint(1, 12)
            year = rng.randint(1965, 2002)
            return f"{day:02d}.{month:02d}.{year}"
        if entity_type == "PLATE":
            a, b, c = (rng.choice(_PLATE_LETTERS) for _ in range(3))
            num = rng.randint(100, 999)
            return f"{a}{num}{b}{c}99"
        if entity_type == "IP":
            return f"192.0.2.{rng.randint(1, 254)}"
        if entity_type == "MONEY":
            return self._gen_money(original)
        return f"[{entity_type}_{idx}]"

    def _gen_person(self, original: str) -> str:
        rng = self._rng
        words = original.split()
        gender, case = _detect_gender_and_case(words)
        firsts = _FEMALE_FIRST if gender == "femn" else _MALE_FIRST
        patrs = _FEMALE_PATR if gender == "femn" else _MALE_PATR
        lasts = _FEMALE_LAST if gender == "femn" else _MALE_LAST

        f_name = rng.choice(firsts)
        p_name = rng.choice(patrs)
        l_name = rng.choice(lasts)

        if len(words) == 1:
            base = l_name
        elif len(words) == 2:
            if _INITIAL_RE.match(words[0]):
                base = f"{f_name[0]}. {l_name}"
            elif _INITIAL_RE.match(words[1]):
                base = f"{l_name} {f_name[0]}."
            else:
                base = f"{f_name} {l_name}"
        else:
            if _INITIAL_RE.match(words[0]) and _INITIAL_RE.match(words[1]):
                base = f"{f_name[0]}. {p_name[0]}. {l_name}"
            elif _INITIAL_RE.match(words[1]) and _INITIAL_RE.match(words[2]):
                base = f"{l_name} {f_name[0]}. {p_name[0]}."
            elif words[1].lower().endswith(("ович", "евич", "ич", "овна", "евна", "ична", "овича", "евича", "овны", "евны", "овичу", "евичу", "овне", "евне")):
                base = f"{f_name} {p_name} {l_name}"
            else:
                base = f"{l_name} {f_name} {p_name}"

        return _inflect_phrase(base, case)

    def _gen_org(self, original: str) -> str:
        name = self._rng.choice(_ORG_NAMES)
        m = _ORG_PREFIX_RE.match(original)
        prefix = m.group(1) if m else ""
        rest = original[m.end() :] if m else original
        if rest.startswith("«") and rest.endswith("»"):
            styled = f"«{name}»"
        elif rest.startswith('"') and rest.endswith('"'):
            styled = f'"{name}"'
        else:
            styled = name
        return f"{prefix} {styled}".strip()

    def _gen_money(self, original: str) -> str:
        """Искажение количественного атрибута (п. 8 Приложения № 2 Приказа РКН № 140)."""
        factor = self._rng.choice([0.8, 0.85, 1.15, 1.2, 1.25])

        def _scale(match: re.Match) -> str:
            raw = match.group(1)
            has_space = " " in raw or "\u00a0" in raw
            sep = "," if "," in raw else ("." if "." in raw else None)
            clean = raw.replace(" ", "").replace("\u00a0", "").replace(",", ".")
            try:
                val = float(clean)
            except ValueError:
                return raw
            scaled = round(val * factor, 2 if sep else 0)
            if not sep:
                int_s = f"{int(scaled):,}".replace(",", " ") if has_space else str(int(scaled))
                return int_s
            int_part, dec_part = f"{scaled:.2f}".split(".")
            if has_space:
                int_part = f"{int(int_part):,}".replace(",", " ")
            return f"{int_part}{sep}{dec_part}"

        return _MONEY_NUM_RE.sub(_scale, original, count=1)
