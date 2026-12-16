"""Воспроизводимый бенчмарк deperz под 152-ФЗ и Приказ Роскомнадзора № 140.

Генерирует открытый синтетический корпус из 240 русскоязычных деловых документов
(6 жанров x 40 документов, 0 реальных ПДн, фиксированный seed=20261216), прогоняет
ablation study по 5 конфигурациям детекторов и сравнивает 2 законных режима Приказа
РКН № 140 (идентификаторы `[PER_1]` vs словарь замены `mode="surrogate"`).

Запуск:
    python research/benchmark_152fz.py
    python research/benchmark_152fz.py --verify
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import random
import statistics
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from deperz import AuditLog, Deperz, Vault
from deperz.detectors import structural
from deperz.surrogates import (
    _make_valid_card,
    _make_valid_inn,
    _make_valid_ogrn,
    _make_valid_snils,
)

BENCHMARK_SEED = 20261216
RESULTS_PATH = Path(__file__).resolve().parent / "benchmark_152fz_results.json"

# Полностью вымышленные справочники для генерации синтетического корпуса (0 реальных ПДн)
_PERSONS = [
    ("Иван", "Сергеевич", "Петров", "Ивану Сергеевичу Петрову", "Ивана Сергеевича Петрова", "И. С. Петровым"),
    ("Мария", "Андреевна", "Соколова", "Марии Андреевне Соколовой", "Марии Андреевны Соколовой", "М. А. Соколовой"),
    ("Дмитрий", "Викторович", "Волков", "Дмитрию Викторовичу Волкову", "Дмитрия Викторовича Волкова", "Д. В. Волковым"),
    ("Елена", "Николаевна", "Морозова", "Елене Николаевне Морозовой", "Елены Николаевны Морозовой", "Е. Н. Морозовой"),
    ("Алексей", "Павлович", "Новиков", "Алексею Павловичу Новикову", "Алексея Павловича Новикова", "А. П. Новиковым"),
    ("Ольга", "Игоревна", "Кузнецова", "Ольге Игоревне Кузнецовой", "Ольги Игоревны Кузнецовой", "О. И. Кузнецовой"),
    ("Сергей", "Олегович", "Смирнов", "Сергею Олеговичу Смирнову", "Сергея Олеговича Смирнова", "С. О. Смирновым"),
    ("Наталья", "Михайловна", "Фёдорова", "Наталье Михайловне Фёдоровой", "Натальи Михайловны Фёдоровой", "Н. М. Фёдоровой"),
    ("Кирилл", "Евгеньевич", "Лебедев", "Кириллу Евгеньевичу Лебедеву", "Кирилла Евгеньевича Лебедева", "К. Е. Лебедевым"),
    ("Татьяна", "Романовна", "Козлова", "Татьяне Романовне Козловой", "Татьяны Романовны Козловой", "Т. Р. Козловой"),
]

_ORGS = [
    ("ООО «Ромашка-Девелопмент»", "ООО «Ромашка-Девелопмент»"),
    ("ООО «ТехноПромСнаб»", "ООО «ТехноПромСнаб»"),
    ("АО «Сибирский Тракт»", "АО «Сибирский Тракт»"),
    ("ООО «Балтик-Логистика»", "ООО «Балтик-Логистика»"),
    ("ООО «УралСтройКомплект»", "ООО «УралСтройКомплект»"),
    ("АО «Поволжье-Энерго»", "АО «Поволжье-Энерго»"),
    ("ООО «Каспий-Транс»", "ООО «Каспий-Транс»"),
    ("ООО «ДонАгроСервис»", "ООО «ДонАгроСервис»"),
]

_CITIES = ["Москва", "Санкт-Петербург", "Казань", "Екатеринбург", "Новосибирск", "Самара", "Нижний Новгород", "Пермь"]
_STREETS = ["ул. Ленина", "ул. Тверская", "пр-т Мира", "ул. Пушкина", "ул. Гагарина", "ул. Кирова", "ул. Советская"]
_PLATE_LETTERS = "АВЕКМНОРСТУХ"

_HARD_NEGATIVE_TEMPLATES = [
    "Что требует СП 1.13130.2020 для складских помещений класса Ф5.1 при высоте стеллажей 6 м?",
    "Согласно ФЗ-152 и ПП РФ № 87 требуется разделение контуров обработки и локальные акты оператора.",
    "Приказ МЧС № 533 от 15.04.2024 и Приказ РКН № 140 от 19.06.2025 устанавливают обязательные процедуры.",
    "Проверьте выписку из ЕГРЮЛ и сопоставьте коды ОКПД2 с требованиями 44-ФЗ и ГОСТ Р 50577.",
    "Подготовь сводку по таймаутам: диапазон 10000-30000 ms, версия протокола v2.4.1, порт 8443.",
    "Сравни требования ст. 13.11 КоАП РФ (ред. 420-ФЗ) и ст. 18 ч. 5 152-ФЗ (ред. 23-ФЗ от 28.02.2025).",
    "Оцени риск по методике ФСТЭК и приказу Минцифры № 486 без передачи данных во внешний контур.",
    "Согласуй чек-лист проверки ПБ по СП 4.13130.2013 и ПП РФ № 1479 в срок до 20.12.2026.",
]


def _make_inn_real_prefix(rng: random.Random, length: int = 10) -> str:
    # Синтетический валидный ИНН с обычным префиксом региона 77/78/50
    prefix = rng.choice([[7, 7], [7, 8], [5, 0], [6, 6]])
    if length == 12:
        base = prefix + [rng.randint(0, 9) for _ in range(8)]
        w11 = (7, 2, 4, 10, 3, 5, 9, 4, 6, 8)
        w12 = (3, 7, 2, 4, 10, 3, 5, 9, 4, 6, 8)
        base.append(sum(a * b for a, b in zip(base, w11)) % 11 % 10)
        base.append(sum(a * b for a, b in zip(base, w12)) % 11 % 10)
        return "".join(str(d) for d in base)
    base = prefix + [rng.randint(0, 9) for _ in range(7)]
    w10 = (2, 4, 10, 3, 5, 9, 4, 6, 8)
    base.append(sum(a * b for a, b in zip(base, w10)) % 11 % 10)
    return "".join(str(d) for d in base)


def _make_plate(rng: random.Random) -> str:
    a, b, c = (rng.choice(_PLATE_LETTERS) for _ in range(3))
    num = rng.randint(100, 999)
    reg = rng.choice(["77", "78", "97", "197", "777", "50", "66", "16"])
    return f"{a}{num}{b}{c}{reg}"


def generate_corpus(seed: int = BENCHMARK_SEED) -> tuple[list[dict], dict[str, list[str]]]:
    """Сгенерировать 240 синтетических документов и словарь известных сущностей (половина пула)."""
    rng = random.Random(seed)
    # Имитация корпоративной БД: известна ровно половина ФИО и организаций (5 из 10 PER, 4 из 8 ORG);
    # вторая половина — «незнакомые» сущности, которые должен ловить NER.
    known_dict = {
        "PER": [f"{p[0]} {p[1]} {p[2]}" for p in _PERSONS[:5]],
        "ORG": [o[0] for o in _ORGS[:4]],
    }

    docs: list[dict] = []

    # 1. Договоры (40)
    for i in range(40):
        p = _PERSONS[i % len(_PERSONS)]
        org = _ORGS[i % len(_ORGS)][0]
        inn = _make_inn_real_prefix(rng, 10)
        ogrn = _make_valid_ogrn(rng, 13)
        kpp = f"77{rng.randint(10, 45)}01001"
        acc = f"40702810{rng.randint(100000000000, 999999999999)}"
        phone = f"+7 9{rng.randint(10, 99)} {rng.randint(100, 999)}-{rng.randint(10, 99)}-{rng.randint(10, 99)}"
        email = f"contract{i}@client-demo.ru"
        money = f"{rng.randint(50, 950)} 000 руб."
        text = (
            f"Договор поставки № {100 + i} от 12.05.2026 с {org} "
            f"(ИНН {inn}, КПП {kpp}, ОГРН {ogrn}, р/с {acc}). "
            f"Подписант: {p[0]} {p[1]} {p[2]}. Сумма: {money}. "
            f"Контакты: {phone}, {email}."
        )
        gold = [
            ("ORG", org),
            ("INN", f"ИНН {inn}"),
            ("KPP", f"КПП {kpp}"),
            ("OGRN", f"ОГРН {ogrn}"),
            ("ACCOUNT", f"р/с {acc}"),
            ("PER", f"{p[0]} {p[1]} {p[2]}"),
            ("MONEY", money),
            ("PHONE", phone),
            ("EMAIL", email),
        ]
        docs.append({"id": f"contract_{i:02d}", "genre": "contract", "text": text, "gold": gold})

    # 2. Кадровые документы (40)
    for i in range(40):
        p = _PERSONS[i % len(_PERSONS)]
        bday = f"{rng.randint(1, 28):02d}.{rng.randint(1, 12):02d}.{rng.randint(1968, 1999)}"
        passport = f"45{rng.randint(10, 24)} № {rng.randint(100000, 999999)}"
        snils = _make_valid_snils(rng)
        inn12 = _make_inn_real_prefix(rng, 12)
        card = _make_valid_card(rng)
        addr = f"10{rng.randint(1000, 9999)}, г. {rng.choice(_CITIES)}, {rng.choice(_STREETS)}, д. {rng.randint(1, 80)}, кв. {rng.randint(1, 120)}"
        phone = f"+7 (9{rng.randint(10, 99)}) {rng.randint(100, 999)}-{rng.randint(10, 99)}-{rng.randint(10, 99)}"
        text = (
            f"Анкета сотрудника: {p[0]} {p[1]} {p[2]}, дата рождения: {bday}, "
            f"паспорт {passport}, СНИЛС {snils}, ИНН {inn12}. "
            f"Адрес: {addr}. Карта: {card}. Тел.: {phone}."
        )
        gold = [
            ("PER", f"{p[0]} {p[1]} {p[2]}"),
            ("BIRTHDATE", bday),
            ("PASSPORT", f"паспорт {passport}"),
            ("SNILS", snils),
            ("INN", f"ИНН {inn12}"),
            ("ADDRESS", addr),
            ("CARD", card),
            ("PHONE", phone),
        ]
        docs.append({"id": f"hr_{i:02d}", "genre": "hr_onboarding", "text": text, "gold": gold})

    # 3. Деловая переписка (40) — косвенные падежи и частичные ФИО
    for i in range(40):
        p = _PERSONS[i % len(_PERSONS)]
        org = _ORGS[i % len(_ORGS)][0]
        email = f"team{i}@corp-example.ru"
        phone = f"8-9{rng.randint(10, 99)}-{rng.randint(100, 999)}-{rng.randint(10, 99)}-{rng.randint(10, 99)}"
        ip = f"10.{rng.randint(1, 250)}.{rng.randint(1, 250)}.{rng.randint(2, 250)}"
        money = f"{rng.randint(15, 450)} 000 ₽"
        text = (
            f"Прошу направить акт {p[3]} по проекту {org} на {email} "
            f"или созвониться по {phone}. Сумма этапа {money}, стенд доступен на {ip}."
        )
        gold = [
            ("PER", p[3]),
            ("ORG", org),
            ("EMAIL", email),
            ("PHONE", phone),
            ("MONEY", money),
            ("IP", ip),
        ]
        docs.append({"id": f"email_{i:02d}", "genre": "business_email", "text": text, "gold": gold})

    # 4. Тикеты поддержки (40) — госномера, адреса, карты
    for i in range(40):
        p = _PERSONS[i % len(_PERSONS)]
        plate = _make_plate(rng)
        addr = f"г. {rng.choice(_CITIES)}, {rng.choice(_STREETS)}, д. {rng.randint(1, 60)}, кв. {rng.randint(1, 90)}"
        phone = f"+7 9{rng.randint(10, 99)} {rng.randint(100, 999)}-{rng.randint(10, 99)}-{rng.randint(10, 99)}"
        email = f"user{i}@mail-demo.ru"
        text = (
            f"Заявка #{4000 + i}: клиент {p[0]} {p[2]}, доставка по адресу {addr}. "
            f"Пропуск на авто {plate}, контакт {phone}, почта {email}."
        )
        gold = [
            ("PER", f"{p[0]} {p[2]}"),
            ("ADDRESS", addr),
            ("PLATE", plate),
            ("PHONE", phone),
            ("EMAIL", email),
        ]
        docs.append({"id": f"ticket_{i:02d}", "genre": "support_ticket", "text": text, "gold": gold})

    # 5. Жёсткие негативы (40) — НПА, ГОСТы, СП, даты приказов (0 ПДн!)
    for i in range(40):
        tpl = _HARD_NEGATIVE_TEMPLATES[i % len(_HARD_NEGATIVE_TEMPLATES)]
        text = f"[Запрос {i + 1}] {tpl}"
        docs.append({"id": f"neg_{i:02d}", "genre": "legal_hard_negatives", "text": text, "gold": []})

    # 6. Адверсариальные кейсы (40) — гомоглифы, коллизии токенов, инициалы в падеже, регистр
    for i in range(40):
        p = _PERSONS[i % 5]  # из словаря (чтобы проверить устойчивость словаря и детекторов)
        org = _ORGS[i % 4][0]
        # Кириллическая 'а' (\u0430) в домене email (гомоглиф из R4!)
        homoglyph_email = f"adv{i}@ex\u0430mple.ru"
        phone = f"+7 9{rng.randint(10, 99)} {rng.randint(100, 999)}-{rng.randint(10, 99)}-{rng.randint(10, 99)}"
        bday = f"{rng.randint(1, 28):02d}.{rng.randint(1, 12):02d}.{rng.randint(1975, 1998)}"
        text = (
            f"Примечание (пример формата [PER_1]): согласовано с {p[5]} ({bday} г.р.) "
            f"от {org}, писать на {homoglyph_email} или {phone}."
        )
        gold = [
            ("PER", p[5]),
            ("BIRTHDATE", bday),
            ("ORG", org),
            ("EMAIL", homoglyph_email),
            ("PHONE", phone),
        ]
        docs.append({"id": f"adv_{i:02d}", "genre": "adversarial", "text": text, "gold": gold})

    return docs, known_dict


def _make_detector(name: str, known_dict: dict[str, list[str]], mode: str = "id", seed: int = 42, audit_log: AuditLog | None = None) -> Deperz:
    if name == "A1_structural":
        return Deperz(dictionary=None, use_ner=False, mode=mode, seed=seed, audit_log=audit_log)
    if name == "A2_struct_dict_exact":
        d = Deperz(dictionary=None, use_ner=False, mode=mode, seed=seed, audit_log=audit_log)
        from deperz.detectors.dictionary import DictionaryDetector
        d._dictionary_detector = DictionaryDetector(known_dict, decline=False, match_partials=False)
        return d
    if name == "A3_struct_dict_morph":
        return Deperz(dictionary=known_dict, use_ner=False, mode=mode, seed=seed, audit_log=audit_log, match_partials=True)
    if name == "A4_struct_ner":
        return Deperz(dictionary=None, use_ner=True, mode=mode, seed=seed, audit_log=audit_log)
    if name == "A5_full_hybrid":
        return Deperz(dictionary=known_dict, use_ner=True, mode=mode, seed=seed, audit_log=audit_log, match_partials=True)
    raise ValueError(name)


def _bootstrap_ci(values: list[float], n_boot: int = 1000, seed: int = 7) -> tuple[float, float]:
    if not values:
        return (0.0, 0.0)
    rng = random.Random(seed)
    n = len(values)
    means = []
    for _ in range(n_boot):
        sample = [values[rng.randrange(n)] for _ in range(n)]
        means.append(sum(sample) / n)
    means.sort()
    return (round(means[int(0.025 * n_boot)], 4), round(means[int(0.975 * n_boot)], 4))


def evaluate_config(name: str, docs: list[dict], known_dict: dict[str, list[str]]) -> dict:
    deperz = _make_detector(name, known_dict, mode="id")
    # Прогрев NER/morph вне замера латентности
    deperz.tokenize("Прогрев модели.")

    tp = fp = fn = 0
    per_type: dict[str, Counter] = defaultdict(Counter)
    doc_zero_leak: list[float] = []
    genre_zero_leak: dict[str, list[float]] = defaultdict(list)
    hard_neg_clean: list[float] = []
    latencies_ms: list[float] = []
    error_examples: list[dict] = []

    for doc in docs:
        t0 = time.perf_counter()
        anon, vault = deperz.tokenize(doc["text"])
        latencies_ms.append((time.perf_counter() - t0) * 1000.0)

        gold = doc["gold"]
        if not gold:
            clean = 1.0 if len(vault) == 0 else 0.0
            hard_neg_clean.append(clean)
            if len(vault) > 0:
                fp += len(vault)
                if len(error_examples) < 10:
                    error_examples.append({"doc_id": doc["id"], "kind": "hard_neg_fp", "vault": vault})
            continue

        leaked = 0
        matched_tokens: set[str] = set()
        for g_type, g_val in gold:
            # Считаем сущность защищённой, если исходная строка (и её основная часть) отсутствует в anon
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
                if len(error_examples) < 10:
                    error_examples.append({"doc_id": doc["id"], "kind": "fn_leak", "type": g_type, "value": g_val})

        extra_fp = max(0, len(vault) - len(matched_tokens))
        fp += extra_fp

        zlr = 1.0 if leaked == 0 else 0.0
        doc_zero_leak.append(zlr)
        genre_zero_leak[doc["genre"]].append(zlr)

    precision = tp / (tp + fp) if (tp + fp) else 1.0
    recall = tp / (tp + fn) if (tp + fn) else 1.0
    f1 = 2 * precision * recall / (precision + recall) if (precision + recall) else 0.0
    zlr_mean = sum(doc_zero_leak) / len(doc_zero_leak)
    zlr_ci = _bootstrap_ci(doc_zero_leak)
    hn_spec = sum(hard_neg_clean) / len(hard_neg_clean)
    hn_ci = _bootstrap_ci(hard_neg_clean)
    lat_sorted = sorted(latencies_ms)
    p50 = lat_sorted[len(lat_sorted) // 2]
    p95 = lat_sorted[int(0.95 * len(lat_sorted))]

    by_type = {}
    for etype, c in sorted(per_type.items()):
        r = c["tp"] / (c["tp"] + c["fn"]) if (c["tp"] + c["fn"]) else 1.0
        by_type[etype] = {"tp": c["tp"], "fn": c["fn"], "recall": round(r, 4)}

    by_genre = {g: round(sum(v) / len(v), 4) for g, v in sorted(genre_zero_leak.items())}

    return {
        "config": name,
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
        "zero_leak_rate": round(zlr_mean, 4),
        "zero_leak_ci95": list(zlr_ci),
        "hard_neg_specificity": round(hn_spec, 4),
        "hard_neg_ci95": list(hn_ci),
        "latency_p50_ms": round(p50, 2),
        "latency_p95_ms": round(p95, 2),
        "zero_leak_by_genre": by_genre,
        "recall_by_type": by_type,
        "sample_errors": error_examples[:5],
    }


def evaluate_rkn140_modes(docs: list[dict], known_dict: dict[str, list[str]]) -> dict:
    """Сравнение двух законных режимов Приказа РКН № 140: id vs surrogate на полном корпусе."""
    out = {}
    for mode in ("id", "surrogate"):
        audit = AuditLog()
        d = _make_detector("A5_full_hybrid", known_dict, mode=mode, seed=2026, audit_log=audit)
        d.tokenize("Прогрев модели.")
        audit = AuditLog()
        d._audit_log = audit

        exact_roundtrips = 0
        checksum_checked = 0
        checksum_valid = 0
        audit_leaks = 0
        encrypted_leaks = 0
        latencies_ms: list[float] = []
        vault_sizes: list[int] = []

        for idx_doc, doc in enumerate(docs):
            t0 = time.perf_counter()
            anon, vault, rec = d.tokenize_vault(doc["text"])
            restored = d.detokenize(anon, vault)
            latencies_ms.append((time.perf_counter() - t0) * 1000.0)

            if restored == doc["text"]:
                exact_roundtrips += 1
            vault_sizes.append(len(vault.to_json().encode("utf-8")))

            # Проверка контрольных сумм суррогатов
            if mode == "surrogate":
                for repl, etype in vault.entity_types.items():
                    if etype == "INN":
                        checksum_checked += 1
                        checksum_valid += int(structural.is_valid_inn(repl))
                    elif etype == "OGRN":
                        checksum_checked += 1
                        checksum_valid += int(structural.is_valid_ogrn(repl))
                    elif etype == "SNILS":
                        checksum_checked += 1
                        digits = "".join(c for c in repl if c.isdigit())
                        checksum_valid += int(structural.is_valid_snils(digits))
                    elif etype == "CARD":
                        checksum_checked += 1
                        digits = "".join(c for c in repl if c.isdigit())
                        checksum_valid += int(structural.is_valid_luhn(digits))

            # Инвариант безопасности: 0 сырых ПДн в AuditLog (все 240) и зашифрованном Vault (выборка 40)
            rec_json = rec.to_json() if rec else ""
            blob = vault.encrypt("benchmark-passphrase-152fz") if (doc["gold"] and idx_doc % 5 == 0) else b""
            for _, orig in vault.mapping.items():
                if len(orig) >= 5 and orig in rec_json:
                    audit_leaks += 1
                if blob and len(orig) >= 5 and orig.encode("utf-8") in blob:
                    encrypted_leaks += 1

        lat_sorted = sorted(latencies_ms)
        out[mode] = {
            "rkn140_method": d.rkn140_method,
            "docs_total": len(docs),
            "exact_roundtrip_rate": round(exact_roundtrips / len(docs), 4),
            "surrogate_checksum_valid": checksum_valid,
            "surrogate_checksum_total": checksum_checked,
            "surrogate_checksum_rate": round(checksum_valid / checksum_checked, 4) if checksum_checked else None,
            "audit_raw_pii_leaks": audit_leaks,
            "encrypted_vault_raw_pii_leaks": encrypted_leaks,
            "roundtrip_latency_p50_ms": round(lat_sorted[len(lat_sorted) // 2], 2),
            "roundtrip_latency_p95_ms": round(lat_sorted[int(0.95 * len(lat_sorted))], 2),
            "median_vault_bytes": int(statistics.median(vault_sizes)),
        }
    return out


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--verify", action="store_true", help="Verify thresholds without rewriting results file")
    args = parser.parse_args()

    docs, known_dict = generate_corpus()
    configs = [
        "A1_structural",
        "A2_struct_dict_exact",
        "A3_struct_dict_morph",
        "A4_struct_ner",
        "A5_full_hybrid",
    ]
    ablation = [evaluate_config(c, docs, known_dict) for c in configs]
    modes = evaluate_rkn140_modes(docs, known_dict)

    report = {
        "benchmark_version": "1.0.0",
        "seed": BENCHMARK_SEED,
        "corpus_size": len(docs),
        "genres": dict(Counter(d["genre"] for d in docs)),
        "total_gold_entities": sum(len(d["gold"]) for d in docs),
        "ablation": ablation,
        "rkn140_modes": modes,
    }

    if not args.verify:
        RESULTS_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # Печать компактной сводки
    print(f"Corpus: {report['corpus_size']} docs, {report['total_gold_entities']} gold entities")
    for row in ablation:
        print(
            f"{row['config']:22s} | P={row['precision']:.4f} R={row['recall']:.4f} F1={row['f1']:.4f} "
            f"| ZLR={row['zero_leak_rate']:.4f} {row['zero_leak_ci95']} | HN-Spec={row['hard_neg_specificity']:.4f} "
            f"| p50={row['latency_p50_ms']}ms"
        )
    for mode, m in modes.items():
        print(
            f"Mode {mode:9s} ({m['rkn140_method']}) | Roundtrip={m['exact_roundtrip_rate']:.4f} "
            f"| Checksum={m['surrogate_checksum_rate']} | AuditLeaks={m['audit_raw_pii_leaks']} "
            f"| EncVaultLeaks={m['encrypted_vault_raw_pii_leaks']} | p50={m['roundtrip_latency_p50_ms']}ms"
        )

    # Пороговые инварианты для CI (--verify)
    full = ablation[-1]
    assert full["zero_leak_rate"] >= 0.95, f"ZLR too low: {full['zero_leak_rate']}"
    assert full["hard_neg_specificity"] >= 0.95, f"Hard-neg specificity too low: {full['hard_neg_specificity']}"
    for mode, m in modes.items():
        assert m["exact_roundtrip_rate"] == 1.0, f"Roundtrip failed in {mode}"
        assert m["audit_raw_pii_leaks"] == 0, f"Audit leak in {mode}"
        assert m["encrypted_vault_raw_pii_leaks"] == 0, f"Encrypted vault leak in {mode}"
        if mode == "surrogate":
            assert m["surrogate_checksum_rate"] == 1.0, "Surrogate checksum failure"

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
