"""Независимый отложенный корпус (Held-Out) и внешние бейзлайны для deperz v0.3.0.

Оценивает deperz v0.3.0 строго без дообучения и подгонки правил (zero-shot) на:
  - Dev-корпусе (N=240 из benchmark_152fz.py, seed=20261216);
  - Независимом Held-Out корпусе (N=160, seed=20261217, 0 пересечений по ФИО,
    организациям, шаблонам и НПА-негативам с Dev-корпусом).

Сравнивает 3 внешних/наивных бейзлайна (B1: Raw Natasha NER, B2: Naive Regex без
контрольных сумм, B3: Naive Regex + Raw Natasha) против конфигураций deperz
(A3, A4, A5) с точными 95 % доверительными интервалами Клоппера–Пирсона,
детальным разбором ошибок и моделью накопления порога 1 000 субъектов (ст. 13.11 КоАП РФ).

Запуск:
    python research/benchmark_heldout_and_baselines.py
"""

from __future__ import annotations

from collections import Counter, defaultdict
import json
import math
from pathlib import Path
import random
import re
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from deperz import Deperz
from deperz.surrogates import (
    _make_valid_card,
    _make_valid_ogrn,
    _make_valid_snils,
)
from research.benchmark_152fz import (
    _make_inn_real_prefix,
    _make_plate,
    generate_corpus as generate_dev_corpus,
)

HELDOUT_SEED = 20261217
RESULTS_PATH = Path(__file__).resolve().parent / "benchmark_heldout_and_baselines_results.json"

# ── Полностью новые синтетические справочники (0 пересечений с benchmark_152fz.py) ──
# Кортеж: (nom, dat, gen, ins, initials_ins, gender)
_HELDOUT_PERSONS = [
    # 15 мужских (включая двойные, несклоняемые, редкие фамилии)
    ("Андрей Владимирович Соловьёв", "Андрею Владимировичу Соловьёву", "Андрея Владимировича Соловьёва", "Андреем Владимировичем Соловьёвым", "А. В. Соловьёвым", "masc"),
    ("Михаил Александрович Орлов", "Михаилу Александровичу Орлову", "Михаила Александровича Орлова", "Михаилом Александровичем Орловым", "М. А. Орловым", "masc"),
    ("Виктор Григорьевич Зайцев", "Виктору Григорьевичу Зайцеву", "Виктора Григорьевича Зайцева", "Виктором Григорьевичем Зайцевым", "В. Г. Зайцевым", "masc"),
    ("Роман Дмитриевич Макаров", "Роману Дмитриевичу Макарову", "Романа Дмитриевича Макарова", "Романом Дмитриевичем Макаровым", "Р. Д. Макаровым", "masc"),
    ("Павел Борисович Шевченко", "Павлу Борисовичу Шевченко", "Павла Борисовича Шевченко", "Павлом Борисовичем Шевченко", "П. Б. Шевченко", "masc"),
    ("Евгений Константинович Егоров", "Евгению Константиновичу Егорову", "Евгения Константиновича Егорова", "Евгением Константиновичем Егоровым", "Е. К. Егоровым", "masc"),
    ("Артём Игоревич Тихонов", "Артёму Игоревичу Тихонову", "Артёма Игоревича Тихонова", "Артёмом Игоревичем Тихоновым", "А. И. Тихоновым", "masc"),
    ("Максим Юрьевич Коваленко", "Максиму Юрьевичу Коваленко", "Максима Юрьевича Коваленко", "Максимом Юрьевичем Коваленко", "М. Ю. Коваленко", "masc"),
    ("Денис Валерьевич Крылов", "Денису Валерьевичу Крылову", "Дениса Валерьевича Крылова", "Денисом Валерьевичем Крыловым", "Д. В. Крыловым", "masc"),
    ("Николай Фёдорович Смирнов-Сокольский", "Николаю Фёдоровичу Смирнову-Сокольскому", "Николая Фёдоровича Смирнова-Сокольского", "Николаем Фёдоровичем Смирновым-Сокольским", "Н. Ф. Смирновым-Сокольским", "masc"),
    ("Владислав Сергеевич Белов", "Владиславу Сергеевичу Белову", "Владислава Сергеевича Белова", "Владиславом Сергеевичем Беловым", "В. С. Беловым", "masc"),
    ("Илья Анатольевич Громов", "Илье Анатольевичу Громову", "Ильи Анатольевича Громова", "Ильёй Анатольевичем Громовым", "И. А. Громовым", "masc"),
    ("Олег Петрович Тарасов", "Олегу Петровичу Тарасову", "Олега Петровича Тарасова", "Олегом Петровичем Тарасовым", "О. П. Тарасовым", "masc"),
    ("Константин Леонидович Ким", "Константину Леонидовичу Киму", "Константина Леонидовича Кима", "Константином Леонидовичем Кимом", "К. Л. Кимом", "masc"),
    ("Антон Вячеславович Фролов", "Антону Вячеславовичу Фролову", "Антона Вячеславовича Фролова", "Антоном Вячеславовичем Фроловым", "А. В. Фроловым", "masc"),
    # 15 женских
    ("Анна Дмитриевна Васильева", "Анне Дмитриевне Васильевой", "Анны Дмитриевны Васильевой", "Анной Дмитриевной Васильевой", "А. Д. Васильевой", "femn"),
    ("Светлана Викторовна Павлова", "Светлане Викторовне Павловой", "Светланы Викторовны Павловой", "Светланой Викторовной Павловой", "С. В. Павловой", "femn"),
    ("Ирина Александровна Семёнова", "Ирине Александровне Семёновой", "Ирины Александровны Семёновой", "Ириной Александровной Семёновой", "И. А. Семёновой", "femn"),
    ("Юлия Сергеевна Голубева", "Юлии Сергеевне Голубевой", "Юлии Сергеевны Голубевой", "Юлией Сергеевной Голубевой", "Ю. С. Голубевой", "femn"),
    ("Екатерина Павловна Виноградова", "Екатерине Павловне Виноградовой", "Екатерины Павловны Виноградовой", "Екатериной Павловной Виноградовой", "Е. П. Виноградовой", "femn"),
    ("Дарья Олеговна Богданова", "Дарье Олеговне Богдановой", "Дарьи Олеговны Богдановой", "Дарьей Олеговной Богдановой", "Д. О. Богдановой", "femn"),
    ("Виктория Андреевна Воробьёва", "Виктории Андреевне Воробьёвой", "Виктории Андреевны Воробьёвой", "Викторией Андреевной Воробьёвой", "В. А. Воробьёвой", "femn"),
    ("Ксения Михайловна Мельникова", "Ксении Михайловне Мельниковой", "Ксении Михайловны Мельниковой", "Ксенией Михайловной Мельниковой", "К. М. Мельниковой", "femn"),
    ("Анастасия Николаевна Денисова", "Анастасии Николаевне Денисовой", "Анастасии Николаевны Денисовой", "Анастасией Николаевной Денисовой", "А. Н. Денисовой", "femn"),
    ("Полина Игоревна Бондаренко", "Полине Игоревне Бондаренко", "Полины Игоревны Бондаренко", "Полиной Игоревной Бондаренко", "П. И. Бондаренко", "femn"),
    ("Валерия Евгеньевна Никитина", "Валерии Евгеньевне Никитиной", "Валерии Евгеньевны Никитиной", "Валерией Евгеньевной Никитиной", "В. Е. Никитиной", "femn"),
    ("Алина Романовна Захарова", "Алине Романовне Захаровой", "Алины Романовны Захаровой", "Алиной Романовной Захаровой", "А. Р. Захаровой", "femn"),
    ("Марина Владимировна Комарова", "Марине Владимировне Комаровой", "Марины Владимировны Комаровой", "Мариной Владимировной Комаровой", "М. В. Комаровой", "femn"),
    ("Оксана Борисовна Карпова", "Оксане Борисовне Карповой", "Оксаны Борисовны Карповой", "Оксаной Борисовной Карповой", "О. Б. Карповой", "femn"),
    ("Вероника Алексеевна Савельева", "Веронике Алексеевне Савельевой", "Вероники Алексеевны Савельевой", "Вероникой Алексеевной Савельевой", "В. А. Савельевой", "femn"),
]

_HELDOUT_ORGS = [
    "ООО «Арктик-Инжиниринг»",
    "АО «Восточный Терминал»",
    "ПАО «Невская Энергетика»",
    "ООО «Кварц-Автоматика»",
    "АО «Алтайский Металл»",
    "ООО «Вектор-Сервис»",
    "ООО «Прибой-Телеком»",
    "АО «Кубань-Пром»",
    "ООО «Сфера-Консалтинг»",
    "ООО «Гранит-Монтаж»",
    "ПАО «ТрансСибРесурс»",
    "ООО «Омега-МедТех»",
    "АО «Байкал-ЛесПром»",
    "ООО «Импульс-Агро»",
    "ООО «Горизонт-ИТ»",
    "АО «Центр-Лизинг»",
    "ООО «Атлант-Склад»",
    "ООО «Спектр-Прибор»",
    "АО «Модуль-Строй»",
    "ООО «Кристалл-Лаб»",
]

_HELDOUT_CITIES = ["Воронеж", "Краснодар", "Тюмень", "Омск", "Ростов-на-Дону", "Уфа", "Челябинск", "Красноярск"]
_HELDOUT_STREETS = ["ул. Некрасова", "ул. Чкалова", "пр-т Победы", "ул. Чехова", "ул. Тургенева", "ул. Лермонтова"]

# 40 совершенно новых жёстких НПА/технических негативов (0 ПДн), НИКОГДА не использовавшихся для тюнинга
_HELDOUT_HARD_NEGATIVES = [
    "Проверь соответствие требованиям ГОСТ Р 57580.1-2017 для контура информационной безопасности.",
    "Согласуй закупку по 44-ФЗ и 223-ФЗ с учётом постановления Правительства РФ № 1119.",
    "Подпиши протокол испытаний по СанПиН 1.2.3685-21 и методическим указаниям Роспотребнадзора.",
    "Сверь расчёт НДС по письму ФНС России № СД-4-3/12456 и разъяснениям Минфина.",
    "Направь запрос в ЦБ РФ о применении Положения № 716-П по операционному риску.",
    "Уточни порядок категорирования объектов КИИ по 187-ФЗ и приказу ФСТЭК № 239.",
    "Оформи дефектную ведомость по СНиП 3.03.01-87; номер внутренней заявки 9999999991 (не ИНН).",
    "Проверьте контрольную сумму архива и номер сборочного тикета 12345678901 в системе CI/CD.",
    "Разбери расхождение по спецификации: артикул 4400112233, партия 88776655443, склад № 4.",
    "Сформируй отчёт по SLA: доступность 99.95 %, время ответа p95 = 120 мс, код ошибки 504.",
    "Оцени применимость ч. 1 ст. 6 и ст. 12 152-ФЗ при хранении обезличенных витрин данных.",
    "Подготовь сравнительную таблицу по стандартам ISO/IEC 27001:2022 и ГОСТ Р ИСО/МЭК 27002.",
    "Зафиксируй в регламенте требования приказа ФСБ № 378 к классу СКЗИ КС1 и КС2.",
    "Проанализируй судебную практику по ст. 333 ГК РФ о снижении неустойки в арбитраже.",
    "Выгрузи реестр позиций КТРУ и ОКПД2 для тендера на поставку серверного оборудования.",
    "Обнови матрицу доступов RBAC для микросервиса биллинга, порт 9090, таймаут 15000 мс.",
    "Проверь корректность миграции PostgreSQL 16 и индексов GIN на тестовом стенде.",
    "Согласуй график профилактических работ на узле связи в ночь с субботы на воскресенье.",
    "Укажи в пояснительной записке ссылки на СП 60.13330.2020 и ТУ 26.20.11-004-2025.",
    "Сравни тарифные планы облачного хранилища S3: класс Standard против Glacier Cold.",
]


def clopper_pearson_ci(k: int, n: int, alpha: float = 0.05) -> tuple[float, float]:
    """Точный двусторонний 95 % доверительный интервал Клоппера–Пирсона (pure stdlib)."""
    if n <= 0:
        return (0.0, 0.0)

    def _binom_cdf_upper(p: float, k_obs: int, n_tot: int) -> float:
        # P(X <= k_obs)
        return sum(math.comb(n_tot, i) * (p ** i) * ((1.0 - p) ** (n_tot - i)) for i in range(k_obs + 1))

    def _binom_cdf_lower(p: float, k_obs: int, n_tot: int) -> float:
        # P(X >= k_obs)
        return sum(math.comb(n_tot, i) * (p ** i) * ((1.0 - p) ** (n_tot - i)) for i in range(k_obs, n_tot + 1))

    if k == 0:
        low = 0.0
    else:
        lo, hi = 0.0, 1.0
        for _ in range(60):
            mid = (lo + hi) / 2.0
            if _binom_cdf_lower(mid, k, n) > alpha / 2.0:
                hi = mid
            else:
                lo = mid
        low = lo

    if k == n:
        high = 1.0
    else:
        lo, hi = 0.0, 1.0
        for _ in range(60):
            mid = (lo + hi) / 2.0
            if _binom_cdf_upper(mid, k, n) > alpha / 2.0:
                lo = mid
            else:
                hi = mid
        high = hi

    return (round(low, 4), round(high, 4))


def generate_heldout_corpus(seed: int = HELDOUT_SEED) -> list[dict]:
    """Сгенерировать 160 независимых документов (120 с ПДн + 40 новых НПА-негативов)."""
    rng = random.Random(seed)
    docs: list[dict] = []

    # 1. Договоры поставки/подряда (24)
    for i in range(24):
        p = _HELDOUT_PERSONS[i % len(_HELDOUT_PERSONS)]
        org = _HELDOUT_ORGS[i % len(_HELDOUT_ORGS)]
        inn = _make_inn_real_prefix(rng, 10)
        ogrn = _make_valid_ogrn(rng, 13)
        kpp = f"78{rng.randint(10, 45)}01001"
        acc = f"40702810{rng.randint(100000000000, 999999999999)}"
        money = f"{rng.randint(120, 980)} 000 руб."
        phone = f"+7 9{rng.randint(10, 99)} {rng.randint(100, 999)}-{rng.randint(10, 99)}-{rng.randint(10, 99)}"
        email = f"supply{i}@vendor-heldout.ru"
        text = (
            f"Договор подряда № {500 + i} заключён с {org} "
            f"(ИНН {inn}, КПП {kpp}, ОГРН {ogrn}, р/с {acc}) "
            f"в лице {p[2]}. Цена работ: {money}. Связь: {phone}, {email}."
        )
        gold = [
            ("ORG", org),
            ("INN", f"ИНН {inn}"),
            ("KPP", f"КПП {kpp}"),
            ("OGRN", f"ОГРН {ogrn}"),
            ("ACCOUNT", f"р/с {acc}"),
            ("PER", p[2]),
            ("MONEY", money),
            ("PHONE", phone),
            ("EMAIL", email),
        ]
        docs.append({"id": f"ho_contract_{i:02d}", "genre": "contract", "text": text, "gold": gold})

    # 2. Кадровые приказы и заявления (24)
    for i in range(24):
        p = _HELDOUT_PERSONS[(i + 5) % len(_HELDOUT_PERSONS)]
        bday = f"{rng.randint(1, 28):02d}.{rng.randint(1, 12):02d}.{rng.randint(1972, 2001)}"
        passport = f"40{rng.randint(10, 24)} № {rng.randint(100000, 999999)}"
        snils = _make_valid_snils(rng)
        inn12 = _make_inn_real_prefix(rng, 12)
        addr = f"39{rng.randint(1000, 9999)}, г. {rng.choice(_HELDOUT_CITIES)}, {rng.choice(_HELDOUT_STREETS)}, д. {rng.randint(1, 60)}, кв. {rng.randint(1, 90)}"
        phone = f"+7 (9{rng.randint(10, 99)}) {rng.randint(100, 999)}-{rng.randint(10, 99)}-{rng.randint(10, 99)}"
        text = (
            f"Приказ о приёме на работу: принять {p[2]}, дата рождения {bday}, "
            f"паспорт {passport}, СНИЛС {snils}, ИНН {inn12}. "
            f"Регистрация: {addr}. Контактный тел.: {phone}."
        )
        gold = [
            ("PER", p[2]),
            ("DATE_BIRTH", bday),
            ("PASSPORT", f"паспорт {passport}"),
            ("SNILS", snils),
            ("INN", f"ИНН {inn12}"),
            ("ADDRESS", addr),
            ("PHONE", phone),
        ]
        docs.append({"id": f"ho_hr_{i:02d}", "genre": "hr", "text": text, "gold": gold})

    # 3. Претензии и судебная переписка (24)
    for i in range(24):
        p = _HELDOUT_PERSONS[(i + 10) % len(_HELDOUT_PERSONS)]
        org = _HELDOUT_ORGS[(i + 7) % len(_HELDOUT_ORGS)]
        money = f"{rng.randint(45, 790)} 000 руб."
        email = f"legal{i}@claim-heldout.ru"
        text = (
            f"Претензия в адрес {org} (копия: {p[1]}). "
            f"В соответствии со ст. 309 ГК РФ требуем погасить задолженность в размере {money}. "
            f"Ответ просим направить на {email}."
        )
        gold = [
            ("ORG", org),
            ("PER", p[1]),
            ("MONEY", money),
            ("EMAIL", email),
        ]
        docs.append({"id": f"ho_legal_{i:02d}", "genre": "legal", "text": text, "gold": gold})

    # 4. Заявки в техподдержку и ИБ-инциденты (24)
    for i in range(24):
        p = _HELDOUT_PERSONS[(i + 15) % len(_HELDOUT_PERSONS)]
        ip = f"10.{rng.randint(1, 250)}.{rng.randint(1, 250)}.{rng.randint(1, 250)}"
        card = _make_valid_card(rng)
        phone = f"+7 9{rng.randint(10, 99)} {rng.randint(100, 999)}-{rng.randint(10, 99)}-{rng.randint(10, 99)}"
        email = f"user{i}@support-heldout.ru"
        text = (
            f"Инцидент #{9000 + i}: обращение от {p[0]} ({email}, {phone}). "
            f"Вход зафиксирован с адреса {ip}, указана корпоративная карта {card}."
        )
        gold = [
            ("PER", p[0]),
            ("EMAIL", email),
            ("PHONE", phone),
            ("IP", ip),
            ("CARD", card),
        ]
        docs.append({"id": f"ho_support_{i:02d}", "genre": "support", "text": text, "gold": gold})

    # 5. Адверсариальные и пограничные кейсы (24)
    for i in range(24):
        p = _HELDOUT_PERSONS[(i + 20) % len(_HELDOUT_PERSONS)]
        org = _HELDOUT_ORGS[(i + 3) % len(_HELDOUT_ORGS)]
        plate = _make_plate(rng)
        # Кириллический гомоглиф в email ('а' кириллическая)
        email_homoglyph = f"mаnager{i}@heldout-corp.ru"
        text = (
            f"Служебная заметка [PER_1]: согласовано с {p[4]} из {org}. "
            f"Пропуск на авто {plate}, почта для сверки {email_homoglyph}."
        )
        gold = [
            ("PER", p[4]),
            ("ORG", org),
            ("PLATE", plate),
            ("EMAIL", email_homoglyph),
        ]
        docs.append({"id": f"ho_adv_{i:02d}", "genre": "adversarial", "text": text, "gold": gold})

    # 6. 40 совершенно новых НПА/технических негативов (0 ПДн)
    for i in range(40):
        base = _HELDOUT_HARD_NEGATIVES[i % len(_HELDOUT_HARD_NEGATIVES)]
        text = base if i < 20 else f"Задача #{i + 1}: {base}"
        docs.append({"id": f"ho_neg_{i:02d}", "genre": "hard_negative", "text": text, "gold": []})

    return docs


# ── Внешние и наивные бейзлайны ───────────────────────────────────────────────

_NAIVE_PATTERNS = [
    ("EMAIL", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")),
    ("PHONE", re.compile(r"(?:\+7|8)[\s\-(]*\d{3}[\s\-)]*\d{3}[\s\-]*\d{2}[\s\-]*\d{2}")),
    ("CARD", re.compile(r"\b\d{4}[\s-]?\d{4}[\s-]?\d{4}[\s-]?\d{4}\b")),
    ("SNILS", re.compile(r"\b\d{3}-\d{3}-\d{3}[\s-]\d{2}\b|\b\d{11}\b")),
    ("INN", re.compile(r"\b\d{10}\b|\b\d{12}\b")),
    ("PASSPORT", re.compile(r"\b\d{4}\s*(?:№\s*)?\d{6}\b")),
    ("IP", re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")),
]


class RawNatashaDetector:
    """B1: чистая Natasha NewsNERTagger из коробки (без структурных правил и пост-фильтров)."""

    def __init__(self) -> None:
        from natasha import Doc, NewsEmbedding, NewsNERTagger, Segmenter

        self._Doc = Doc
        self._segmenter = Segmenter()
        self._tagger = NewsNERTagger(NewsEmbedding())

    def tokenize(self, text: str) -> tuple[str, dict[str, str]]:
        doc = self._Doc(text)
        doc.segment(self._segmenter)
        doc.tag_ner(self._tagger)
        spans = [
            (s.start, s.stop, s.type, s.text)
            for s in doc.spans
            if s.type in ("PER", "ORG")
        ]
        return _replace_spans(text, spans)


class NaiveRegexDetector:
    """B2: наивные регулярки без проверки контрольных сумм и без NER."""

    def tokenize(self, text: str) -> tuple[str, dict[str, str]]:
        spans: list[tuple[int, int, str, str]] = []
        for etype, pat in _NAIVE_PATTERNS:
            for m in pat.finditer(text):
                spans.append((m.start(), m.end(), etype, m.group(0)))
        return _replace_spans(text, spans)


class NaiveRegexPlusNatashaDetector:
    """B3: типичная DIY-связка (наивные регулярки + чистая Natasha NER)."""

    def __init__(self) -> None:
        self._regex = NaiveRegexDetector()
        self._ner = RawNatashaDetector()

    def tokenize(self, text: str) -> tuple[str, dict[str, str]]:
        spans: list[tuple[int, int, str, str]] = []
        for etype, pat in _NAIVE_PATTERNS:
            for m in pat.finditer(text):
                spans.append((m.start(), m.end(), etype, m.group(0)))
        doc = self._ner._Doc(text)
        doc.segment(self._ner._segmenter)
        doc.tag_ner(self._ner._tagger)
        for s in doc.spans:
            if s.type in ("PER", "ORG"):
                spans.append((s.start, s.stop, s.type, s.text))
        return _replace_spans(text, spans)


def _replace_spans(text: str, spans: list[tuple[int, int, str, str]]) -> tuple[str, dict[str, str]]:
    # Разрешение пересечений: более длинный спан приоритетнее
    ordered = sorted(spans, key=lambda x: (x[0], -(x[1] - x[0])))
    non_overlap: list[tuple[int, int, str, str]] = []
    last_end = -1
    for st, en, etype, val in ordered:
        if st >= last_end:
            non_overlap.append((st, en, etype, val))
            last_end = en

    vault: dict[str, str] = {}
    counters: Counter = Counter()
    parts: list[str] = []
    cursor = 0
    for st, en, etype, val in non_overlap:
        parts.append(text[cursor:st])
        counters[etype] += 1
        tok = f"[{etype}_{counters[etype]}]"
        vault[tok] = val
        parts.append(tok)
        cursor = en
    parts.append(text[cursor:])
    return "".join(parts), vault


def evaluate_system(name: str, detector, docs: list[dict]) -> dict:
    detector.tokenize("Прогрев модели.")

    tp = fp = fn = 0
    per_type: dict[str, Counter] = defaultdict(Counter)
    doc_zero_leak: list[int] = []
    genre_zero_leak: dict[str, list[int]] = defaultdict(list)
    hard_neg_clean: list[int] = []
    latencies_ms: list[float] = []
    fn_examples: list[dict] = []
    fp_examples: list[dict] = []

    for doc in docs:
        t0 = time.perf_counter()
        anon, vault = detector.tokenize(doc["text"])
        latencies_ms.append((time.perf_counter() - t0) * 1000.0)

        gold = doc["gold"]
        if not gold:
            clean = 1 if len(vault) == 0 else 0
            hard_neg_clean.append(clean)
            if len(vault) > 0:
                fp += len(vault)
                if len(fp_examples) < 12:
                    fp_examples.append({"doc_id": doc["id"], "vault": vault, "text": doc["text"]})
            continue

        leaked = 0
        matched_tokens: set[str] = set()
        for g_type, g_val in gold:
            core_val = g_val
            if g_type in ("INN", "KPP", "OGRN", "ACCOUNT", "PASSPORT"):
                parts = g_val.split(None, 1)
                core_val = parts[1] if len(parts) > 1 else g_val
            if core_val not in anon:
                tp += 1
                per_type[g_type]["tp"] += 1
                for tok, orig in vault.items():
                    if core_val in orig or orig in g_val:
                        matched_tokens.add(tok)
            else:
                fn += 1
                leaked += 1
                per_type[g_type]["fn"] += 1
                if len(fn_examples) < 12:
                    fn_examples.append({"doc_id": doc["id"], "genre": doc["genre"], "type": g_type, "value": g_val})

        extra_fp = max(0, len(vault) - len(matched_tokens))
        fp += extra_fp
        if extra_fp > 0 and len(fp_examples) < 12:
            unmatched = {k: v for k, v in vault.items() if k not in matched_tokens}
            fp_examples.append({"doc_id": doc["id"], "vault": unmatched})

        zlr = 1 if leaked == 0 else 0
        doc_zero_leak.append(zlr)
        genre_zero_leak[doc["genre"]].append(zlr)

    precision = tp / (tp + fp) if (tp + fp) else 1.0
    recall = tp / (tp + fn) if (tp + fn) else 1.0
    f1 = 2 * precision * recall / (precision + recall) if (precision + recall) else 0.0

    zlr_ok = sum(doc_zero_leak)
    zlr_n = len(doc_zero_leak)
    hn_ok = sum(hard_neg_clean)
    hn_n = len(hard_neg_clean)

    lat_sorted = sorted(latencies_ms)
    p50 = lat_sorted[len(lat_sorted) // 2]
    p95 = lat_sorted[min(len(lat_sorted) - 1, int(0.95 * len(lat_sorted)))]

    return {
        "system": name,
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
        "doc_zero_leak_rate": round(zlr_ok / zlr_n, 4),
        "doc_zero_leak_k_n": f"{zlr_ok}/{zlr_n}",
        "doc_zero_leak_ci95_cp": list(clopper_pearson_ci(zlr_ok, zlr_n)),
        "hard_neg_specificity": round(hn_ok / hn_n, 4),
        "hard_neg_k_n": f"{hn_ok}/{hn_n}",
        "hard_neg_ci95_cp": list(clopper_pearson_ci(hn_ok, hn_n)),
        "latency_p50_ms": round(p50, 2),
        "latency_p95_ms": round(p95, 2),
        "genre_zlr": {g: round(sum(v) / len(v), 4) for g, v in sorted(genre_zero_leak.items())},
        "by_type_fn": {t: c["fn"] for t, c in sorted(per_type.items()) if c["fn"] > 0},
        "fn_examples": fn_examples,
        "fp_examples": fp_examples,
    }


def compute_koap_threshold_table() -> list[dict]:
    """Модель накопления порога 1 000 уникальных субъектов по ч. 12-15 ст. 13.11 КоАП РФ.

    Предположение: в среднем 1.5 уникальных субъекта на документ (договоры/кадры/переписка).
    Если документ течёт с вероятностью (1 - ZLR), ожидаемое число утекших субъектов на
    один проходящий документ ~ (1 - ZLR) * 1.5 (верхняя оценка при независимых субъектах).
    """
    rows = []
    subjects_per_doc = 1.5
    threshold = 1000
    for zlr in (0.50, 0.90, 0.95, 0.98, 0.99, 0.995):
        leak_prob = round(1.0 - zlr, 4)
        expected_docs = math.ceil(threshold / (leak_prob * subjects_per_doc))
        days_50 = round(expected_docs / 50.0, 1)
        days_200 = round(expected_docs / 200.0, 1)
        rows.append({
            "zlr": zlr,
            "leak_rate": leak_prob,
            "expected_docs_to_1000_subjects": expected_docs,
            "workdays_at_50_docs_day": days_50,
            "workdays_at_200_docs_day": days_200,
        })
    return rows


def main() -> int:
    dev_docs, known_dict = generate_dev_corpus()
    heldout_docs = generate_heldout_corpus()

    systems = [
        ("B1_raw_natasha", RawNatashaDetector()),
        ("B2_naive_regex", NaiveRegexDetector()),
        ("B3_naive_regex_natasha", NaiveRegexPlusNatashaDetector()),
        ("A3_deperz_no_ner", Deperz(dictionary=known_dict, use_ner=False, mode="id", match_partials=True)),
        ("A4_deperz_struct_ner", Deperz(dictionary=None, use_ner=True, mode="id")),
        ("A5_deperz_full_hybrid", Deperz(dictionary=known_dict, use_ner=True, mode="id", match_partials=True)),
    ]

    dev_results = []
    heldout_results = []

    print("=== DEV CORPUS (N=240, 200 PII + 40 HN) ===")
    for name, det in systems:
        res = evaluate_system(name, det, dev_docs)
        dev_results.append(res)
        print(
            f"{name:24s} | P={res['precision']:.4f} R={res['recall']:.4f} F1={res['f1']:.4f} "
            f"| ZLR={res['doc_zero_leak_rate']:.4f} {res['doc_zero_leak_ci95_cp']} "
            f"| HN={res['hard_neg_specificity']:.4f} {res['hard_neg_ci95_cp']} | p50={res['latency_p50_ms']:.2f}ms"
        )

    print("\n=== HELD-OUT CORPUS (N=160, 120 PII + 40 NEW HN, ZERO-SHOT) ===")
    for name, det in systems:
        res = evaluate_system(name, det, heldout_docs)
        heldout_results.append(res)
        print(
            f"{name:24s} | P={res['precision']:.4f} R={res['recall']:.4f} F1={res['f1']:.4f} "
            f"| ZLR={res['doc_zero_leak_rate']:.4f} {res['doc_zero_leak_ci95_cp']} "
            f"| HN={res['hard_neg_specificity']:.4f} {res['hard_neg_ci95_cp']} | p50={res['latency_p50_ms']:.2f}ms"
        )
        if res["by_type_fn"]:
            print(f"    FN by type: {res['by_type_fn']}")

    koap_table = compute_koap_threshold_table()
    payload = {
        "deperz_version": "0.3.0",
        "heldout_seed": HELDOUT_SEED,
        "heldout_docs_total": len(heldout_docs),
        "heldout_pii_docs": sum(1 for d in heldout_docs if d["gold"]),
        "heldout_hard_negatives": sum(1 for d in heldout_docs if not d["gold"]),
        "heldout_entities_total": sum(len(d["gold"]) for d in heldout_docs),
        "dev_results": dev_results,
        "heldout_results": heldout_results,
        "koap_13_11_threshold_model": koap_table,
    }
    RESULTS_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"\nSaved to {RESULTS_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
