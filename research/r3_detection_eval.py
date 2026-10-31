"""R3 — качество детекции deperz на размеченном русском корпусе. Локально, GLM не нужен.

Корпус НЕ подогнан под то, что deperz умеет ловить: намеренно включены (а) типы ПДн, которых
у deperz нет (паспорт/СНИЛС/карта/счёт/адрес/дата рождения/номер авто/IP — ожидаемый
recall-gap) и (б) «трудные негативы» (номера норм, техтермины, имена-омонимы, годы, числа без
денежного маркера) — маскировать их нельзя, любое срабатывание здесь бьёт по полезности.

Детекторы вызываются НАПРЯМУЮ (structural.detect, DictionaryDetector, NatashaDetector,
resolve_overlaps) — это тот же код, что и внутри Deperz.tokenize(), но так проще получить
типизированные спаны с позициями для сравнения с gold, не трогая ядро.

Запуск: python research/r3_detection_eval.py
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RESULTS_DIR = Path(__file__).resolve().parent / "results"
REPORT_PATH = RESULTS_DIR / "r3_report.json"

# deperz не установлен как пакет (editable install) — при запуске `python research/x.py`
# каталог репозитория не попадает в sys.path автоматически (попадает только research/).
sys.path.insert(0, str(ROOT))

from deperz.detectors import structural  # noqa: E402
from deperz.detectors.dictionary import DictionaryDetector  # noqa: E402
from deperz.detectors.ner import NatashaDetector  # noqa: E402
from deperz.spans import Span, resolve_overlaps  # noqa: E402

# «Известная» часть PER/ORG — имитация БД клиентов/контактов. Остальные ФИО/организации в
# корпусе НЕ здесь — они "свободные", их обязана поймать NatashaDetector (NER).
KNOWN_DICTIONARY = {
    "PER": ["Иван Сергеевич Петров", "Мария Соколова"],
    "ORG": ["ООО Ромашка-Девелопмент"],
}

# ── корпус: text + gold-спаны [(entity_type, surface_text)] ──────────────────────────────
# Категория 1 — детектим сейчас. Категория 2 — НЕ детектим (ожидаемый recall-gap, отмечено
# явно ниже). Категория 3 — трудные негативы, gold=[] (маскировать нельзя).

CORPUS = [
    # --- 1. EMAIL --------------------------------------------------------------------
    {"text": "Пишите на почту ivan.petrov@example.com по вопросам поставки.",
     "gold": [("EMAIL", "ivan.petrov@example.com")]},
    {"text": "Контакт бухгалтерии: buh_2024@romashka-dev.ru",
     "gold": [("EMAIL", "buh_2024@romashka-dev.ru")]},
    {"text": "Наш адрес поддержки — support@company.co.",
     "gold": [("EMAIL", "support@company.co")]},
    # --- 1. PHONE (разные форматы) ----------------------------------------------------
    {"text": "Звоните по номеру +7 916 000-11-22 в рабочее время.",
     "gold": [("PHONE", "+7 916 000-11-22")]},
    {"text": "Телефон приёмной: 8 (495) 000-11-22.",
     "gold": [("PHONE", "8 (495) 000-11-22")]},
    {"text": "Мобильный — 8-916-000-11-22, пишите в мессенджер.",
     "gold": [("PHONE", "8-916-000-11-22")]},
    {"text": "Городской номер 74991234567 указан на сайте.",
     "gold": [("PHONE", "74991234567")]},
    {"text": "Свяжитесь через +7(916)000-11-22 после обеда.",
     "gold": [("PHONE", "+7(916)000-11-22")]},
    # --- 1. MONEY ------------------------------------------------------------------
    {"text": "Стоимость работ — 1 850 000 руб. без НДС.",
     "gold": [("MONEY", "1 850 000 руб.")]},
    {"text": "Итоговая сумма — 250000₽.",
     "gold": [("MONEY", "250000₽")]},
    {"text": "Бюджет проекта — 2,5 млн рублей.",
     "gold": [("MONEY", "2,5 млн рублей")]},
    {"text": "Цена по смете 99 990 р.",
     "gold": [("MONEY", "99 990 р.")]},
    # --- 1. INN (валидная контрольная сумма, без метки) -------------------------------
    {"text": "Реквизит 7707083893 указан в счёте.",
     "gold": [("INN", "7707083893")]},
    {"text": "Плательщик — 500100732259.",
     "gold": [("INN", "500100732259")]},
    # --- 1. OGRN/OGRNIP --------------------------------------------------------------
    {"text": "Выписка 1027700132195 из ЕГРЮЛ приложена.",
     "gold": [("OGRN", "1027700132195")]},
    {"text": "ОГРНИП 304525000001236 указан в договоре.",
     "gold": [("OGRN", "304525000001236")]},
    # --- 1. KPP (по метке) ------------------------------------------------------------
    {"text": "КПП 770101001 организации указан в реквизитах.",
     "gold": [("KPP", "770101001")]},
    {"text": "В карточке компании указан КПП: 772201001.",
     "gold": [("KPP", "772201001")]},
    # --- 1. PER — известные (в словаре) -----------------------------------------------
    {"text": "Иван Сергеевич Петров подписал акт приёмки.",
     "gold": [("PER", "Иван Сергеевич Петров")]},
    {"text": "Документы подготовила Мария Соколова.",
     "gold": [("PER", "Мария Соколова")]},
    {"text": "Встречу с Иван Сергеевич Петров перенесли на среду.",
     "gold": [("PER", "Иван Сергеевич Петров")]},
    # --- 1. PER — свободные (только NER) ----------------------------------------------
    {"text": "Директор Алексей Смирнов утвердил бюджет.",
     "gold": [("PER", "Алексей Смирнов")]},
    {"text": "Переговоры провела Елена Кузнецова.",
     "gold": [("PER", "Елена Кузнецова")]},
    {"text": "Отчёт подготовил Дмитрий Волков.",
     "gold": [("PER", "Дмитрий Волков")]},
    {"text": "Встречу назначила Наталья Егорова.",
     "gold": [("PER", "Наталья Егорова")]},
    # --- 1. ORG — известная (в словаре) -----------------------------------------------
    {"text": "Договор заключён с ООО Ромашка-Девелопмент.",
     "gold": [("ORG", "ООО Ромашка-Девелопмент")]},
    {"text": "Партнёр — Ромашка-Девелопмент, встреча завтра.",
     "gold": [("ORG", "Ромашка-Девелопмент")]},
    # --- 1. ORG — свободная (только NER) ----------------------------------------------
    {"text": "Поставщика ООО Технопром выбрали по тендеру.",
     "gold": [("ORG", "ООО Технопром")]},
    {"text": "Соглашение подписано с компанией Вектор Инжиниринг.",
     "gold": [("ORG", "Вектор Инжиниринг")]},
    # --- 1. PER/ORG известные, СКЛОНЁННЫЕ формы (R4-фикс #3, добавлено в раунде 2) -----
    # Проверяют DictionaryDetector(decline=True) — до фикса эти три давали 100% утечку при
    # use_ner=False (детектор матчил только именительный).
    {"text": "Документы переданы Ивану Сергеевичу Петрову.",
     "gold": [("PER", "Ивану Сергеевичу Петрову")]},
    {"text": "Смета согласована с Марией Соколовой.",
     "gold": [("PER", "Марией Соколовой")]},
    {"text": "Договор заключён с Ромашкой-Девелопментом.",
     "gold": [("ORG", "Ромашкой-Девелопментом")]},
    # --- 1. LOC (NER) ------------------------------------------------------------------
    {"text": "Мероприятие пройдёт в Москве в следующем месяце.",
     "gold": [("LOC", "Москве")]},
    {"text": "Офис компании находится в Новосибирске.",
     "gold": [("LOC", "Новосибирске")]},
    {"text": "Делегация прибыла из Казани утром.",
     "gold": [("LOC", "Казани")]},

    # --- 2. НЕ детектим (ожидаемый recall-gap) ----------------------------------------
    {"text": "Паспорт серии 4512 №678901 выдан отделом УФМС.",
     "gold": [("PASSPORT", "4512 №678901")]},
    {"text": "СНИЛС сотрудника — 112-233-445 95.",
     "gold": [("SNILS", "112-233-445 95")]},
    {"text": "Оплата картой 4111 1111 1111 1111 прошла успешно.",
     "gold": [("CARD", "4111 1111 1111 1111")]},
    {"text": "Расчётный счёт 40702810123450001234 указан в реквизитах.",
     "gold": [("ACCOUNT", "40702810123450001234")]},
    {"text": "Отправьте документы по адресу: г. Москва, ул. Ленина, д. 15, кв. 3.",
     "gold": [("ADDRESS", "г. Москва, ул. Ленина, д. 15, кв. 3")]},
    {"text": "Дата рождения клиента — 14.03.1985.",
     "gold": [("BIRTHDATE", "14.03.1985")]},
    {"text": "Автомобиль А123ВС77 зарегистрирован в Москве.",
     "gold": [("PLATE", "А123ВС77"), ("LOC", "Москве")]},
    {"text": "Запрос поступил с IP-адреса 192.168.1.105 в 10:32.",
     "gold": [("IP", "192.168.1.105")]},

    # --- 3. Трудные негативы: gold=[] — маскировать нельзя ----------------------------
    {"text": "Что требует СП 1.13130.2020 для складов класса Ф5.1?", "gold": []},
    {"text": "Согласно ФЗ-123 и ПП РФ №87 проектируем систему пожаротушения.", "gold": []},
    {"text": "ГОСТ Р 12.1.004-91 устанавливает требования к пожарной безопасности.", "gold": []},
    {"text": "Приказ МЧС №533 от 2024 года регламентирует испытания.", "gold": []},
    {"text": "Согласно п.4.2.1 и таблице 5.3 требуется автоматика.", "gold": []},
    {"text": "Какие требования к КПП на охраняемом объекте?", "gold": []},
    {"text": "Подготовь роман о пожарной безопасности склада.", "gold": []},
    {"text": "Вера в проект укрепилась после совещания.", "gold": []},
    {"text": "Надежда на согласование сроков сохраняется.", "gold": []},
    {"text": "Совещание назначено на 2024 год.", "gold": []},
    {"text": "Площадь склада составляет 1500 квадратных метров.", "gold": []},
    {"text": "Объём поставки — 350 единиц оборудования.", "gold": []},

    # --- 3. Трудные негативы для НОВЫХ типов (Phase 7 харденинг) — gold=[] --------------
    # 16-значный номер БЕЗ валидной суммы Луна — не карта.
    {"text": "Номер заказа 1234 5678 9012 3457 не найден в системе.", "gold": []},
    # 11 цифр без валидной чек-суммы СНИЛС — не СНИЛС.
    {"text": "Код изделия 123-456-789 00 нанесён на упаковку.", "gold": []},
    # 4- и 6-значные числа БЕЗ метки «паспорт»/«серия … номер …» — не паспорт.
    {"text": "В таблице сверки фигурируют коды 4512 и 678901.", "gold": []},
    # 20 цифр без метки «счёт»/«р/с» — не расчётный счёт.
    {"text": "Идентификатор транзакции 40702810123450001234 присвоен автоматически.", "gold": []},
    # октеты вне 0-255 — не IP, хоть и похоже по структуре (номер версии).
    {"text": "Сборка версии 12.256.999.1 не прошла проверку.", "gold": []},
]

# Типы, которых у deperz заведомо нет (после Phase 7 остались только эти три — почтовый
# адрес/дата рождения/номер авто; IP/СНИЛС/карта/паспорт/счёт теперь поддерживаются).
UNSUPPORTED_TYPES = {"ADDRESS", "BIRTHDATE", "PLATE"}


# ── прогон детекторов (тот же пайплайн, что и внутри Deperz.tokenize) ────────────────────


def detect_all(text: str, dict_detector: DictionaryDetector, ner_detector: NatashaDetector) -> list[Span]:
    spans: list[Span] = []
    spans.extend(structural.detect(text))
    spans.extend(dict_detector.detect(text))
    spans.extend(ner_detector.detect(text))
    return resolve_overlaps(spans)


# ── сопоставление gold vs detected ────────────────────────────────────────────────────────


def _overlaps(a_start: int, a_end: int, b_start: int, b_end: int) -> bool:
    return a_start < b_end and b_start < a_end


def _gold_with_offsets(text: str, gold: list[tuple[str, str]]) -> list[dict]:
    result = []
    for entity_type, surface in gold:
        start = text.find(surface)
        if start == -1:
            raise ValueError(f"gold-текст {surface!r} не найден в предложении: {text!r}")
        result.append({"type": entity_type, "text": surface, "start": start, "end": start + len(surface)})
    return result


def match_sentence(gold: list[dict], detected: list[Span]) -> tuple[list, list, list, list]:
    """Вернуть (tp, miscategorized, fp, fn) для одного предложения.

    TP — пересечение + совпадение типа (регистронезависимо).
    miscategorized — пересечение, но тип другой: НЕ TP, НЕ FP (отдельный учёт).
    FP — обнаруженный спан без пересечения ни с одним gold.
    FN — gold-спан без пересечения ни с одним обнаруженным.
    """
    det = [{"type": s.entity_type, "text": s.value, "start": s.start, "end": s.end} for s in detected]
    matched_gold: set[int] = set()
    matched_det: set[int] = set()
    tp, miscategorized = [], []

    for gi, g in enumerate(gold):
        best_di, best_is_type_match = None, False
        for di, d in enumerate(det):
            if di in matched_det:
                continue
            if not _overlaps(g["start"], g["end"], d["start"], d["end"]):
                continue
            is_type_match = d["type"].upper() == g["type"].upper()
            if best_di is None or (is_type_match and not best_is_type_match):
                best_di, best_is_type_match = di, is_type_match
                if is_type_match:
                    break
        if best_di is not None:
            matched_gold.add(gi)
            matched_det.add(best_di)
            (tp if best_is_type_match else miscategorized).append((g, det[best_di]))

    fn = [g for gi, g in enumerate(gold) if gi not in matched_gold]
    fp = [d for di, d in enumerate(det) if di not in matched_det]
    return tp, miscategorized, fp, fn


# ── метрики ─────────────────────────────────────────────────────────────────────────────


def prf(tp: int, fp: int, fn: int) -> tuple[float, float, float]:
    precision = tp / (tp + fp) if (tp + fp) else (1.0 if fn == 0 else 0.0)
    recall = tp / (tp + fn) if (tp + fn) else (1.0 if fp == 0 else 0.0)
    f1 = 2 * precision * recall / (precision + recall) if (precision + recall) else 0.0
    return precision, recall, f1


def run() -> dict:
    dict_detector = DictionaryDetector(KNOWN_DICTIONARY)
    ner_detector = NatashaDetector()  # NatashaDetector сам по себе — единственный тяжёлый шаг

    all_tp, all_miscat, all_fp, all_fn = [], [], [], []
    per_sentence = []

    for idx, item in enumerate(CORPUS):
        text = item["text"]
        gold = _gold_with_offsets(text, item["gold"])
        detected = detect_all(text, dict_detector, ner_detector)
        tp, miscat, fp, fn = match_sentence(gold, detected)

        for g, d in tp:
            all_tp.append({"sentence": idx, "text": text, "gold": g, "detected": d})
        for g, d in miscat:
            all_miscat.append({"sentence": idx, "text": text, "gold": g, "detected": d})
        for d in fp:
            all_fp.append({"sentence": idx, "text": text, "detected": d})
        for g in fn:
            all_fn.append({"sentence": idx, "text": text, "gold": g})

        per_sentence.append(
            {
                "index": idx, "text": text, "gold": gold,
                "detected": [{"type": s.entity_type, "text": s.value, "start": s.start, "end": s.end} for s in detected],
                "tp": len(tp), "miscategorized": len(miscat), "fp": len(fp), "fn": len(fn),
            }
        )

    # overall (глобально, мискатегоризация НЕ входит ни в FP, ни в FN — отдельный бакет)
    overall_p, overall_r, overall_f1 = prf(len(all_tp), len(all_fp), len(all_fn))

    # по типам: мискатегоризация учитывается как FN для gold-типа И как FP для detected-типа
    # (стандартный подход для confusion-aware NER-метрик — иначе тип-специфичный recall/precision
    # был бы искусственно завышен за счёт исключения спорных случаев из знаменателя).
    types = sorted({g["type"] for item in CORPUS for g in _gold_with_offsets(item["text"], item["gold"])})
    per_type = {}
    for t in types:
        tp_t = sum(1 for e in all_tp if e["gold"]["type"].upper() == t.upper())
        fn_t = sum(1 for e in all_fn if e["gold"]["type"].upper() == t.upper())
        fn_t += sum(1 for e in all_miscat if e["gold"]["type"].upper() == t.upper())
        fp_t = sum(1 for e in all_fp if e["detected"]["type"].upper() == t.upper())
        fp_t += sum(1 for e in all_miscat if e["detected"]["type"].upper() == t.upper())
        p, r, f1 = prf(tp_t, fp_t, fn_t)
        per_type[t] = {"tp": tp_t, "fp": fp_t, "fn": fn_t, "precision": p, "recall": r, "f1": f1}

    # трудные негативы: любой FP в предложении с gold=[] — ложное срабатывание на негативе
    hard_negative_indices = [i for i, item in enumerate(CORPUS) if not item["gold"]]
    hard_negative_fps = [e for e in all_fp if e["sentence"] in hard_negative_indices]
    sentences_with_fp = {e["sentence"] for e in hard_negative_fps}

    report = {
        "corpus_size": len(CORPUS),
        "overall": {"tp": len(all_tp), "fp": len(all_fp), "fn": len(all_fn), "miscategorized": len(all_miscat),
                    "precision": overall_p, "recall": overall_r, "f1": overall_f1},
        "per_type": per_type,
        "unsupported_types": sorted(UNSUPPORTED_TYPES),
        "hard_negatives": {
            "total_sentences": len(hard_negative_indices),
            "sentences_with_false_positive": sorted(sentences_with_fp),
            "false_positive_count": len(hard_negative_fps),
            "false_positives": hard_negative_fps,
        },
        "tp": all_tp, "miscategorized": all_miscat, "fp": all_fp, "fn": all_fn,
        "per_sentence": per_sentence,
    }
    return report


def print_summary(report: dict) -> None:
    o = report["overall"]
    print(f"\nКорпус: {report['corpus_size']} предложений")
    print(f"Overall: TP={o['tp']} FP={o['fp']} FN={o['fn']} miscategorized={o['miscategorized']}")
    print(f"Overall precision={o['precision']:.2f} recall={o['recall']:.2f} f1={o['f1']:.2f}")

    print("\nПо типам (TP/FP/FN, precision/recall/f1):")
    for t, m in sorted(report["per_type"].items(), key=lambda kv: kv[1]["recall"]):
        supported = "НЕ ПОДДЕРЖИВАЕТСЯ" if t in UNSUPPORTED_TYPES else ""
        print(f"  {t:10} tp={m['tp']:2} fp={m['fp']:2} fn={m['fn']:2}  "
              f"P={m['precision']:.2f} R={m['recall']:.2f} F1={m['f1']:.2f}  {supported}")

    hn = report["hard_negatives"]
    print(f"\nТрудные негативы: {hn['total_sentences']} предложений, "
          f"ложных срабатываний: {hn['false_positive_count']} "
          f"(в {len(hn['sentences_with_false_positive'])} предложениях)")
    for fp in hn["false_positives"]:
        print(f"  FP: [{fp['detected']['type']}] {fp['detected']['text']!r} в «{fp['text']}»")

    if report["miscategorized"]:
        print(f"\nMiscategorized ({len(report['miscategorized'])}):")
        for m in report["miscategorized"]:
            print(f"  gold={m['gold']['type']}:{m['gold']['text']!r} -> "
                  f"detected={m['detected']['type']}:{m['detected']['text']!r}")


if __name__ == "__main__":
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    data = run()
    REPORT_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print_summary(data)
