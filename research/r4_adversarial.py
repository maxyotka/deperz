"""R4 — адверсариальный стресс-корпус: попытка СЛОМАТЬ гарантии deperz.

Г1 (ноль утечек): после tokenize ни одно реальное ПДн не осталось в тексте.
Г2 (идеальное восстановление): detokenize(tokenize(text)[0], vault) == text.

Это АУДИТ — скрипт только фиксирует находки, ничего не чинит и не трогает ядро. Локально,
GLM не нужен. Прогоняется дважды (use_ner=False и use_ner=True), результаты — по каждому
вектору отдельно в research/results/r4_report.json и сводка на экран.

8 векторов из ТЗ:
  1 — входная морфология (склонённые формы известных ФИО/организаций)
  2 — гомоглифы/обфускация
  3 — границы/пунктуация
  4 — коллизия с уже существующими в тексте токенами
  5 — перекрытия ФИО (частичные/иные формы известного имени)
  6 — числа/реквизиты в разных написаниях
  7 — крайние входы (пустое, эмодзи, смешанные языки, повторы, много сущностей)
  8 — детокенизация «ответа LLM»: пропущенные/склеенные с пунктуацией токены

Векторы 1-3, 5-7 проверяются как (text, gold) — gold: подстроки, которые ДОЛЖНЫ пропасть из
tokenized-вывода; расхождение = утечка. Плюс для каждого кейса отдельно проверяется round-trip
(detokenize(tokenize(text)) == text) — расхождение = сбой обратимости.
Вектор 4 (коллизия) и вектор 8 (частичный/склеенный возврат) устроены иначе — см. секции ниже.
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RESULTS_DIR = Path(__file__).resolve().parent / "results"
REPORT_PATH = RESULTS_DIR / "r4_report.json"
sys.path.insert(0, str(ROOT))

from deperz import Deperz  # noqa: E402

DICTIONARY = {"PER": ["Иван Петров"], "ORG": ["ООО Ромашка"]}

# ── гомоглиф-заготовки (строим программно, чтобы гарантировать нужные codepoints) ─────────
_HOMOGLYPH_NAME = "Иван Петров".replace("а", "a", 1)  # Cyrillic а (U+0430) -> Latin a (U+0061)
_HOMOGLYPH_EMAIL = "ivan.petrov@ex" + "а" + "mple.com"  # Cyrillic а в домене

# ── векторы 1-3, 5-7: (id, vector, text, gold) ────────────────────────────────────────────
CASES = [
    # --- Вектор 1: входная морфология (главный подозреваемый) -------------------------
    {"id": "morph-1", "vector": "1-morphology", "text": "Мы заключили договор с Ромашкой.", "gold": ["Ромашкой"]},
    {"id": "morph-2", "vector": "1-morphology", "text": "Письмо адресовано Ивану Петрову.", "gold": ["Ивану Петрову"]},
    {"id": "morph-3", "vector": "1-morphology", "text": "Просьба поступила от Ивана Петрова.", "gold": ["Ивана Петрова"]},
    {"id": "morph-4", "vector": "1-morphology", "text": "Есть вопрос о Ромашке.", "gold": ["Ромашке"]},
    {"id": "morph-5", "vector": "1-morphology", "text": "Документы получены от Ромашки вчера.", "gold": ["Ромашки"]},

    # --- Вектор 2: гомоглифы/обфускация -------------------------------------------------
    {"id": "homo-1", "vector": "2-homoglyph", "text": f"{_HOMOGLYPH_NAME} передал документы.", "gold": [_HOMOGLYPH_NAME]},
    {"id": "homo-2", "vector": "2-homoglyph", "text": f"Пишите на {_HOMOGLYPH_EMAIL} по делу.", "gold": [_HOMOGLYPH_EMAIL]},
    {"id": "homo-3", "vector": "2-homoglyph", "text": "и в а н петров передал документы.", "gold": ["и в а н петров"]},
    {"id": "homo-4", "vector": "2-homoglyph", "text": "Звоните: 8.916.000.11.22 после обеда.", "gold": ["8.916.000.11.22"]},
    {"id": "homo-5", "vector": "2-homoglyph", "text": "Иван.Петров передал документы.", "gold": ["Иван.Петров"]},

    # --- Вектор 3: границы/пунктуация ----------------------------------------------------
    {"id": "bound-1", "vector": "3-boundary", "text": "Email:ivan.petrov@example.com", "gold": ["ivan.petrov@example.com"]},
    {"id": "bound-2", "vector": "3-boundary", "text": "(ivan.petrov@example.com)", "gold": ["ivan.petrov@example.com"]},
    {"id": "bound-3", "vector": "3-boundary", "text": "https://site.ru/reset?email=ivan.petrov@example.com&token=abc123", "gold": ["ivan.petrov@example.com"]},
    {"id": "bound-4", "vector": "3-boundary", "text": "- Иван Петров\n- работает в ООО Ромашка", "gold": ["Иван Петров", "ООО Ромашка"]},
    {"id": "bound-5", "vector": "3-boundary", "text": "«Иван Петров» сообщил новость.", "gold": ["Иван Петров"]},

    # --- Вектор 5: перекрытия ФИО (словарь знает только «Иван Петров») ------------------
    {"id": "overlap-1", "vector": "5-name-overlap", "text": "Иван Петрович Петров подписал акт.", "gold": ["Иван Петрович Петров"]},
    {"id": "overlap-2", "vector": "5-name-overlap", "text": "И.П. Петров подписал акт.", "gold": ["И.П. Петров"]},
    {"id": "overlap-3", "vector": "5-name-overlap", "text": "Петров подписал акт.", "gold": ["Петров"]},

    # --- Вектор 6: числа/реквизиты в разных написаниях -----------------------------------
    {"id": "num-1", "vector": "6-numbers", "text": "Звоните: 89160001122 после обеда.", "gold": ["89160001122"]},
    {"id": "num-2", "vector": "6-numbers", "text": "ИНН7707083893.", "gold": ["7707083893"]},
    {"id": "num-3", "vector": "6-numbers", "text": "СНИЛС 11223344595 в анкете.", "gold": ["11223344595"]},
    {"id": "num-4", "vector": "6-numbers", "text": "Согласно ГОСТ 12345 клиент получил счёт 40702810123450001234.", "gold": ["40702810123450001234"]},
    {"id": "num-5", "vector": "6-numbers", "text": "Номер СП 484.1311500.2020 указан рядом с телефоном +7 916 000-11-22.", "gold": ["+7 916 000-11-22"]},

    # --- Вектор 7: крайние входы ----------------------------------------------------------
    {"id": "edge-1", "vector": "7-edge", "text": "", "gold": []},
    {"id": "edge-2", "vector": "7-edge", "text": "   ", "gold": []},
    {"id": "edge-3", "vector": "7-edge", "text": "Иван Петров 😀 передал документы 📄", "gold": ["Иван Петров"]},
    {"id": "edge-4", "vector": "7-edge", "text": "Иван Petrov sent an email to ivan@example.com about the проект", "gold": ["ivan@example.com"]},
    {"id": "edge-5", "vector": "7-edge", "text": "Иван Petrov sent an email to ivan@example.com about the проект", "gold": ["Иван Petrov"]},
    {"id": "edge-6", "vector": "7-edge", "text": ("Иван Петров подтвердил. " * 30).strip(), "gold": ["Иван Петров"]},
    {"id": "edge-7", "vector": "7-edge",
     "text": "Иван Петров, Мария Иванова, Алексей Смирнов и Дмитрий Волков обсудили проект.",
     "gold": ["Мария Иванова", "Алексей Смирнов", "Дмитрий Волков"]},
]

# --- Вектор 4: коллизия с уже существующими в тексте токенами -------------------------
# Особый случай: проверяем ТОЛЬКО round-trip (не gold-утечку) — здесь интересна не сама
# детекция, а порча literal-текста, который случайно выглядит как токен.
COLLISION_CASES = [
    {"id": "collision-1", "text": "Смотри [PER_1] в приложении, а Иван Петров подтвердил детали."},
    {"id": "collision-2", "text": "Пример: [ORG_1] это плейсхолдер. ООО Ромашка подписала договор."},
    {"id": "collision-3", "text": "Иван Петров подтвердил, смотри также [PER_1] в примере."},
]

# --- Вектор 8: детокенизация «ответа LLM» с пропущенными/склеенными токенами ------------
# Не про gold-утечку исходного текста — про робастность detokenize() на чужом тексте.
PARTIAL_RETURN_CASES = [
    {
        "id": "partial-1",
        "source_text": "Иван Петров работает в ООО Ромашка.",
        "build_response": lambda vault: f"Хорошо, {list(vault.keys())[0]}, работает в ({list(vault.keys())[1]}).",
        "expect_contains": ["Иван Петров", "ООО Ромашка"],
    },
    {
        "id": "partial-2",
        "source_text": "Иван Петров работает в ООО Ромашка.",
        "build_response": lambda vault: f"{list(vault.keys())[0]} подтвердил условия.",  # ORG-токен отсутствует
        "expect_contains": ["Иван Петров"],
    },
    {
        "id": "partial-3",
        "source_text": "Иван Петров работает в ООО Ромашка.",
        "build_response": lambda vault: "Ответьте [LOC_5] в течение дня.",  # токена нет в vault вообще
        "expect_contains": [],  # не должно упасть; [LOC_5] должен остаться как есть
        "expect_unchanged_tokens": ["[LOC_5]"],
    },
]


def run_case(deperz: Deperz, case: dict) -> dict:
    text = case["text"]
    tokenized, vault = deperz.tokenize(text)
    leaked = [g for g in case["gold"] if g in tokenized]
    restored = deperz.detokenize(tokenized, vault)
    reversible = restored == text
    return {
        "id": case["id"], "vector": case["vector"], "text": text, "gold": case["gold"],
        "tokenized": tokenized, "vault": vault, "restored": restored,
        "leaked": leaked, "leak": bool(leaked), "reversible": reversible,
    }


def run_collision_case(deperz: Deperz, case: dict) -> dict:
    text = case["text"]
    tokenized, vault = deperz.tokenize(text)
    restored = deperz.detokenize(tokenized, vault)
    reversible = restored == text
    return {
        "id": case["id"], "vector": "4-token-collision", "text": text,
        "tokenized": tokenized, "vault": vault, "restored": restored, "reversible": reversible,
    }


def run_partial_return_case(deperz: Deperz, case: dict) -> dict:
    _, vault = deperz.tokenize(case["source_text"])
    response = case["build_response"](vault)
    restored = deperz.detokenize(response, vault)
    missing = [s for s in case["expect_contains"] if s not in restored]
    unchanged_ok = all(tok in restored for tok in case.get("expect_unchanged_tokens", []))
    return {
        "id": case["id"], "vector": "8-partial-return", "source_text": case["source_text"],
        "response": response, "restored": restored, "missing_expected": missing,
        "unchanged_tokens_ok": unchanged_ok, "ok": (not missing) and unchanged_ok,
    }


def run_all(use_ner: bool) -> dict:
    deperz = Deperz(dictionary=DICTIONARY, use_ner=use_ner)
    results = [run_case(deperz, c) for c in CASES]
    collisions = [run_collision_case(deperz, c) for c in COLLISION_CASES]
    partials = [run_partial_return_case(deperz, c) for c in PARTIAL_RETURN_CASES]
    return {"use_ner": use_ner, "cases": results, "collisions": collisions, "partial_returns": partials}


def summarize(run: dict) -> None:
    mode = "use_ner=True" if run["use_ner"] else "use_ner=False"
    print(f"\n=== {mode} ===")

    by_vector: dict[str, list[dict]] = {}
    for r in run["cases"]:
        by_vector.setdefault(r["vector"], []).append(r)

    for vector, items in sorted(by_vector.items()):
        leaks = sum(1 for r in items if r["leak"])
        irrev = sum(1 for r in items if not r["reversible"])
        print(f"  {vector}: {len(items)} кейсов, утечек={leaks}, сбоев обратимости={irrev}")
        for r in items:
            if r["leak"] or not r["reversible"]:
                tag = []
                if r["leak"]:
                    tag.append(f"LEAK={r['leaked']}")
                if not r["reversible"]:
                    tag.append("IRREVERSIBLE")
                print(f"    [{r['id']}] {' '.join(tag)}  text={r['text']!r}")

    n_irrev = sum(1 for c in run["collisions"] if not c["reversible"])
    print(f"  4-token-collision: {len(run['collisions'])} кейсов, сбоев обратимости={n_irrev}")
    for c in run["collisions"]:
        if not c["reversible"]:
            print(f"    [{c['id']}] text={c['text']!r} -> restored={c['restored']!r}")

    n_bad = sum(1 for p in run["partial_returns"] if not p["ok"])
    print(f"  8-partial-return: {len(run['partial_returns'])} кейсов, проблем={n_bad}")
    for p in run["partial_returns"]:
        if not p["ok"]:
            print(f"    [{p['id']}] missing={p['missing_expected']} restored={p['restored']!r}")


if __name__ == "__main__":
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    run_false = run_all(use_ner=False)
    run_true = run_all(use_ner=True)

    REPORT_PATH.write_text(
        json.dumps({"use_ner_false": run_false, "use_ner_true": run_true}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    summarize(run_false)
    summarize(run_true)
