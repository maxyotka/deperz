"""R2 — русская морфология при обратной подстановке токена.

Проблема: `[PER_1]` в ответе GLM может стоять в слоте, требующем не именительного падежа
(«позвонить [PER_1]» -> нужно «Ивану Петрову», не «Иван Петров»). Наивная детокенизация
(vault хранит именительную форму) в этом случае даёт грамматически неверный текст.

Скрипт:
  R2a — измеряет, КАК ЧАСТО это реально происходит на живых ответах GLM (rewrite/summarize/qa).
  R2b — прототипирует фикс: определение падежа слота + склонение через pymorphy3, сравнивает
        наивную подстановку с morph-подстановкой.

Это ИССЛЕДОВАНИЕ (research/), ядро deperz не трогает и не импортирует его логику детокенизации.

Запуск: python research/r2_morphology.py
Зависимости сверх deperz: pymorphy3 (research-only, НЕ добавлен в pyproject.toml).
"""

import json
import sys
from pathlib import Path

RESEARCH_DIR = Path(__file__).resolve().parent
ROOT = RESEARCH_DIR.parent
RESULTS_DIR = RESEARCH_DIR / "results"
RAW_PATH = RESULTS_DIR / "r2_raw.json"

# Переиспользуем .env-парсер и вызов GLM из r1 — не дублируем HTTP-код.
sys.path.insert(0, str(RESEARCH_DIR))
from r1_token_survival import ENV_PATH, load_env, call_glm  # noqa: E402

import pymorphy3  # noqa: E402
from natasha import Doc, MorphVocab, NewsEmbedding, NewsMorphTagger, NewsSyntaxParser, Segmenter  # noqa: E402

RUNS_PER_COMBO = 1  # R2a измеряет частоту на корпусе, а не сравнивает условия — 1 прогона достаточно

# ── корпус: 12 реалистичных деловых предложений, имя в источнике — ИМЕНИТЕЛЬНЫЙ падеж ────
# (часть — с организацией). Вопрос для qa подобран так, чтобы естественно провоцировать
# разные синтаксические роли токена в ответе (не только «кто сделал X»).

SENTENCES = [
    {
        "id": 1, "name": "Иван Петров", "org": None,
        "text": "Иван Петров подписал договор поставки оборудования.",
        "qa": "Кто подписал договор поставки оборудования?",
    },
    {
        "id": 2, "name": "Мария Соколова", "org": None,
        "text": "Мария Соколова отправила клиенту коммерческое предложение.",
        "qa": "От кого клиент получил коммерческое предложение?",
    },
    {
        "id": 3, "name": "Алексей Смирнов", "org": None,
        "text": "Директор Алексей Смирнов утвердил бюджет на следующий квартал.",
        "qa": "Кем был утверждён бюджет на следующий квартал?",
    },
    {
        "id": 4, "name": "Елена Кузнецова", "org": None,
        "text": "Елена Кузнецова провела переговоры с поставщиком оборудования.",
        "qa": "Кто провёл переговоры с поставщиком оборудования?",
    },
    {
        "id": 5, "name": "Дмитрий Волков", "org": "ООО Ромашка",
        "text": "Дмитрий Волков заключил партнёрское соглашение с компанией ООО Ромашка.",
        "qa": "С какой компанией и с чьей стороны было заключено соглашение?",
    },
    {
        "id": 6, "name": "Ольга Новикова", "org": None,
        "text": "Ольга Новикова подготовила отчёт для совета директоров.",
        "qa": "Кем был подготовлен отчёт для совета директоров?",
    },
    {
        "id": 7, "name": "Сергей Морозов", "org": None,
        "text": "Сергей Морозов курирует проект внедрения новой CRM-системы.",
        "qa": "Кто курирует проект внедрения новой CRM-системы?",
    },
    {
        "id": 8, "name": "Анна Лебедева", "org": "ООО Технопром",
        "text": "Анна Лебедева согласовала условия оплаты с бухгалтерией компании ООО Технопром.",
        "qa": "С кем были согласованы условия оплаты?",
    },
    {
        "id": 9, "name": "Павел Орлов", "org": None,
        "text": "Павел Орлов представил компанию на выставке в Москве.",
        "qa": "Кем компания была представлена на выставке в Москве?",
    },
    {
        "id": 10, "name": "Наталья Егорова", "org": None,
        "text": "Наталья Егорова назначила встречу с юристами на понедельник.",
        "qa": "Кто назначил встречу с юристами на понедельник?",
    },
    {
        "id": 11, "name": "Виктор Козлов", "org": None,
        "text": "Виктор Козлов договорился о поставке материалов до конца недели.",
        "qa": "Кто договорился о поставке материалов до конца недели?",
    },
    {
        "id": 12, "name": "Татьяна Белова", "org": None,
        "text": "Татьяна Белова уведомила отдел закупок об изменении сроков поставки.",
        "qa": "Кем отдел закупок был уведомлён об изменении сроков поставки?",
    },
]

TASKS = [
    ("rewrite", "Перепиши текст ниже в более официальном деловом стиле, сохранив все факты."),
    ("summarize", "Кратко резюмируй текст ниже одним предложением."),
    ("qa", None),  # инструкция берётся из sentence["qa"]
]


def tokenize_sentence(item: dict) -> tuple[str, list[str]]:
    """Заменить ФИО (и организацию, если есть) на токены. Возвращает (текст, [токены])."""
    text = item["text"].replace(item["name"], "[PER_1]")
    tokens = ["[PER_1]"]
    if item["org"]:
        text = text.replace(item["org"], "[ORG_1]")
        tokens.append("[ORG_1]")
    return text, tokens


def build_prompt(instruction: str, tokens: list[str], text: str) -> str:
    tokens_str = ", ".join(tokens)
    reminder = (
        f"ВАЖНО: обозначения {tokens_str} должны остаться в твоём ответе БЕЗ ИЗМЕНЕНИЙ — "
        "не переводи их, не склоняй их САМИ буквы токена, не меняй регистр, не добавляй "
        "пробелы внутри них. Скопируй их ровно как в тексте (падеж окружающих слов "
        "менять можно, как того требует грамматика русского предложения)."
    )
    return f"{instruction}\n\n{reminder}\n\nТекст:\n{text}"


# ── определение падежа слота ────────────────────────────────────────────────────────────
# Основной сигнал — предлог непосредственно перед токеном (детерминированный, надёжный).
# Запасной — синтаксическая роль (Natasha) на фрагменте с подставленной именительной
# «пустышкой». ВАЖНО (см. R2_findings.md): морфологический Case-признак пустышки от Natasha
# для этой цели бесполезен — тэггер описывает словоформу, а не то, что "требуется" по
# контексту, и почти всегда вернёт Nom, т.к. пустышка буквально написана в именительном.
# Синтаксическая РОЛЬ (rel), в отличие от Case-признака, определяется структурой фразы и
# частично устойчива к неверному падежу пустышки — но не всегда (см. провалы в отчёте).

PREPOSITION_CASE = {
    "для": "gen", "у": "gen", "от": "gen", "ото": "gen", "до": "gen", "из": "gen",
    "изо": "gen", "без": "gen",
    "к": "dat", "ко": "dat", "по": "dat",
    "с": "ins", "со": "ins", "перед": "ins", "передо": "ins", "между": "ins", "за": "ins",
    "о": "loc", "об": "loc", "обо": "loc", "при": "loc",
}

REL_TO_CASE = {
    "nsubj": "nom", "nsubj:pass": "nom",
    "obj": "acc",
    "iobj": "dat",
    "nmod": "gen",
    "obl": "ins",  # без предлога obl почти всегда — беспредложный творительный (агенс/орудие)
}

_segmenter = Segmenter()
_morph_vocab = MorphVocab()
_embedding = NewsEmbedding()
_morph_tagger = NewsMorphTagger(_embedding)
_syntax_parser = NewsSyntaxParser(_embedding)

DUMMY_NOMINATIVE = "Иван Петров"


def _extract_preceding_word(text: str, pos: int) -> str:
    i = pos
    while i > 0 and text[i - 1] in " \t\n":
        i -= 1
    end = i
    while i > 0 and text[i - 1].isalpha():
        i -= 1
    return text[i:end]


def _case_via_natasha_syntax(text_with_dummy: str, dummy_start: int, dummy_end: int) -> tuple[str, str]:
    """Вернуть (падеж|'unknown', сигнал: 'rel:<label>'|'none')."""
    doc = Doc(text_with_dummy)
    doc.segment(_segmenter)
    doc.tag_morph(_morph_tagger)
    doc.parse_syntax(_syntax_parser)

    covering = [t for t in doc.tokens if t.start < dummy_end and t.stop > dummy_start]
    if not covering:
        return "unknown", "none"
    head = covering[0]  # первое слово ФИО (имя) обычно синтаксическая вершина группы в UD-разметке Natasha
    rel = head.rel
    if rel in REL_TO_CASE:
        return REL_TO_CASE[rel], f"rel:{rel}"
    # иногда вершина — второе слово (фамилия); проверим и его
    if len(covering) > 1 and covering[1].rel in REL_TO_CASE:
        return REL_TO_CASE[covering[1].rel], f"rel:{covering[1].rel}"
    return "unknown", f"rel:{rel}"


def determine_case(response: str, token_start: int, token_end: int) -> tuple[str, str]:
    """Вернуть (падеж, метод). падеж из {'nom','gen','dat','acc','ins','loc','unknown'}."""
    preceding = _extract_preceding_word(response, token_start).lower()
    if preceding in PREPOSITION_CASE:
        return PREPOSITION_CASE[preceding], f"предлог «{preceding}»"

    modified = response[:token_start] + DUMMY_NOMINATIVE + response[token_end:]
    case, signal = _case_via_natasha_syntax(modified, token_start, token_start + len(DUMMY_NOMINATIVE))
    return case, f"natasha:{signal}"


# ── склонение (R2b) ─────────────────────────────────────────────────────────────────────

PYMORPHY_CASE = {"gen": "gent", "dat": "datv", "acc": "accs", "ins": "ablt", "loc": "loct"}

_morph_analyzer = pymorphy3.MorphAnalyzer()


def _nominative_anchored_parse(word: str):
    """Взять тот разбор pymorphy, что помечен именительным падежом.

    БАГ, который это чинит: parse(word)[0] — самый вероятный разбор — для многих женских
    фамилий на -ова/-ева (Соколова, Новикова, Лебедева...) по умолчанию оказывается формой
    РОДИТЕЛЬНОГО падежа МУЖСКОЙ фамилии (Соколова = "нет Соколова"), а не именительным
    женской (Соколова = "она"), потому что эти написания омонимичны, а мужская форма в
    словаре частотнее. Мы ЗНАЕM, что базовая форма из vault — именительный (это то, что
    там лежит), поэтому явно ищем среди разборов вариант с Case=nomn.
    """
    for p in _morph_analyzer.parse(word):
        if "nomn" in p.tag:
            return p
    return _morph_analyzer.parse(word)[0]


def inflect_name(base_nominative: str, case: str) -> str:
    """Склонить (возможно многословное) ФИО в заданный падеж, слово за словом.

    Несклоняемые части (pymorphy не смог просклонять — часто иностранные фамилии) остаются
    как есть — лучше не исказить, чем сломать.
    """
    if case not in PYMORPHY_CASE:
        return base_nominative
    target = PYMORPHY_CASE[case]
    words = base_nominative.split(" ")
    result_words = []
    for w in words:
        parsed = _nominative_anchored_parse(w)
        inflected = parsed.inflect({target})
        new_word = inflected.word if inflected else w
        if w[:1].isupper():
            new_word = new_word[:1].upper() + new_word[1:]
        result_words.append(new_word)
    return " ".join(result_words)


# ── пайплайн ────────────────────────────────────────────────────────────────────────────


def find_token_occurrences(text: str, token: str) -> list[tuple[int, int]]:
    spans = []
    start = 0
    while True:
        idx = text.find(token, start)
        if idx == -1:
            break
        spans.append((idx, idx + len(token)))
        start = idx + len(token)
    return spans


def run_all() -> list[dict]:
    env = load_env(ENV_PATH)
    api_key, base_url, model = env.get("ZHIPU_API_KEY"), env.get("GLM_BASE_URL"), env.get("GLM_MODEL")
    if not api_key or not base_url or not model:
        raise SystemExit("В .env не хватает ZHIPU_API_KEY / GLM_BASE_URL / GLM_MODEL")

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    results: list[dict] = []
    total = len(SENTENCES) * len(TASKS)
    done = 0

    for item in SENTENCES:
        tokenized_text, tokens = tokenize_sentence(item)
        for task_key, instruction in TASKS:
            done += 1
            print(f"[{done}/{total}] sentence#{item['id']} × {task_key}...", flush=True)
            actual_instruction = item["qa"] if task_key == "qa" else instruction
            prompt = build_prompt(actual_instruction, tokens, tokenized_text)
            content, error = call_glm(prompt, api_key, base_url, model)

            occurrences = []
            if content:
                for start, end in find_token_occurrences(content, "[PER_1]"):
                    case, method = determine_case(content, start, end)
                    naive = item["name"]
                    morph = inflect_name(item["name"], case) if case != "unknown" else item["name"]
                    occurrences.append(
                        {
                            "case": case,
                            "method": method,
                            "naive_restored": naive,
                            "morph_restored": morph,
                            "context": content[max(0, start - 25) : start] + "«" + content[start:end] + "»" + content[end : end + 25],
                        }
                    )

            results.append(
                {
                    "sentence_id": item["id"],
                    "name": item["name"],
                    "org": item["org"],
                    "task": task_key,
                    "prompt": prompt,
                    "response": content,
                    "error": error,
                    "occurrences": occurrences,
                }
            )
            RAW_PATH.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")

    return results


# ── метрики ─────────────────────────────────────────────────────────────────────────────


def print_metrics(results: list[dict]) -> None:
    all_occ = [occ for r in results for occ in r["occurrences"]]
    total_requests = len(results)
    failed_requests = sum(1 for r in results if r["response"] is None)
    no_token_found = sum(1 for r in results if r["response"] is not None and not r["occurrences"])

    print(f"\nЗапросов: {total_requests}, провалено: {failed_requests}, "
          f"успешных без найденного [PER_1] в ответе: {no_token_found}")
    print(f"Всего найдено вхождений [PER_1] в ответах: {len(all_occ)}")

    non_nom = [o for o in all_occ if o["case"] != "nom" and o["case"] != "unknown"]
    unknown = [o for o in all_occ if o["case"] == "unknown"]
    print(f"\n## R2a — размер проблемы")
    if all_occ:
        rate = len(non_nom) / len(all_occ)
        print(f"Доля вхождений, где слот требует НЕ именительного падежа: {rate * 100:.0f}% "
              f"({len(non_nom)}/{len(all_occ)})")
    print(f"Падеж не определён (unknown): {len(unknown)}/{len(all_occ)}")

    by_task: dict[str, list[dict]] = {}
    for r in results:
        by_task.setdefault(r["task"], []).extend(r["occurrences"])
    print("\nПо задачам:")
    for task_key, occs in by_task.items():
        if not occs:
            print(f"  {task_key}: нет вхождений")
            continue
        nn = sum(1 for o in occs if o["case"] not in ("nom", "unknown"))
        print(f"  {task_key}: {nn}/{len(occs)} не именительный ({nn / len(occs) * 100:.0f}%)")

    case_counts: dict[str, int] = {}
    for o in all_occ:
        case_counts[o["case"]] = case_counts.get(o["case"], 0) + 1
    print("\nРаспределение падежей:", case_counts)


if __name__ == "__main__":
    data = run_all()
    print_metrics(data)
