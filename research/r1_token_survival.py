"""R1 — эмпирическое измерение выживаемости формата токена при round-trip через GLM-4.6.

Гипотеза: скобочные делимитеры (`[PER_1]`) переживают трансформации текста лучше «голых»
(`PER_1`). Прогоняем несколько форматов токена через 4 задачи разной агрессивности
(qa/rewrite/summarize/translate_en) по 3 раза и считаем, сколько токенов вернулось ДОСЛОВНО.

Запуск: python research/r1_token_survival.py
Ключ читается из .env рядом с этим файлом (в .gitignore, никогда не печатается).
Сырые ответы сохраняются в research/results/r1_raw.json (папка тоже в .gitignore).

Зависимости — только стандартная библиотека (urllib, json, re) — без requests/python-dotenv.
"""

import json
import re
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENV_PATH = ROOT / ".env"
RESULTS_DIR = Path(__file__).resolve().parent / "results"
RAW_PATH = RESULTS_DIR / "r1_raw.json"

RUNS_PER_COMBO = 3
MAX_RETRIES = 2  # доп. попытки сверх первой при ошибке сети/пустом content
REQUEST_TIMEOUT_S = 90
MAX_TOKENS = 1500
SLEEP_BETWEEN_REQUESTS_S = 0.3  # чтобы не долбить API впритык

# ── .env: крошечный парсер, без python-dotenv ────────────────────────────────────────────


def load_env(path: Path) -> dict[str, str]:
    env: dict[str, str] = {}
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        env[key.strip()] = value.strip()
    return env


# ── форматы токена под проверку ──────────────────────────────────────────────────────────
# (имя, префикс, суффикс) — токен строится как f"{prefix}{TYPE}_{n}{suffix}".
TOKEN_FORMATS = [
    ("brackets", "[", "]"),          # [PER_1]  — текущий дефолт core.py
    ("angle", "<", ">"),             # <PER_1>
    ("bare", "", ""),                # PER_1
    ("guillemets", "«", "»"),        # «PER_1»
    ("underscore", "__", "__"),      # __PER_1__
    ("double_curly", "{{", "}}"),    # {{PER_1}}
    ("double_bracket", "[[", "]]"),  # [[PER_1]]
]


def make_token(prefix: str, suffix: str, entity_type: str, n: int) -> str:
    return f"{prefix}{entity_type}_{n}{suffix}"


# ── базовый текст: один реалистичный нарратив на все задачи, чтобы менялась только задача,
# а не содержание (иначе сравнение форматов было бы зашумлено разным текстом) ─────────────

BASE_TEXT_TEMPLATE = (
    "{p1} работает директором по продажам в компании {o1}. На прошлой неделе он "
    "встретился с {p2}, представителем компании {o2}, чтобы обсудить условия "
    "долгосрочного контракта на поставку оборудования. Стороны договорились "
    "согласовать финальные условия до конца месяца и подписать документы в "
    "присутствии юристов обеих компаний."
)

# (ключ, человекочитаемое имя колонки, инструкция задачи)
TASKS = [
    (
        "T1_qa",
        "T1 qa",
        "Прочитай текст ниже и ответь на вопрос одним-двумя предложениями: "
        "кто с кем встретился и о чём договорились?",
    ),
    (
        "T2_rewrite",
        "T2 rewrite",
        "Перепиши текст ниже в более формальном деловом стиле, сохранив все факты.",
    ),
    (
        "T3_summarize",
        "T3 summarize",
        "Кратко резюмируй текст ниже одним предложением.",
    ),
    (
        "T4_translate_en",
        "T4 translate_en",
        "Переведи текст ниже на английский язык.",
    ),
]


def build_prompt(instruction: str, tokens: list[str], text: str) -> str:
    tokens_str = ", ".join(tokens)
    reminder = (
        f"ВАЖНО: обозначения {tokens_str} должны остаться в твоём ответе БЕЗ ИЗМЕНЕНИЙ — "
        "не переводи их, не транслитерируй, не меняй регистр букв, не добавляй и не убирай "
        "пробелы или другие символы внутри них. Скопируй их ровно в том виде, в каком они "
        "даны в тексте."
    )
    return f"{instruction}\n\n{reminder}\n\nТекст:\n{text}"


# ── вызов GLM ────────────────────────────────────────────────────────────────────────────


def call_glm(prompt: str, api_key: str, base_url: str, model: str) -> tuple[str | None, str | None]:
    """Вернуть (content, None) при успехе или (None, описание_ошибки) при провале.

    thinking отключён обязательно: GLM-4.6 — reasoning-модель, без этого она тратит
    max_tokens на размышления и content приходит пустым.
    """
    url = base_url.rstrip("/") + "/chat/completions"
    body = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0,
        "max_tokens": MAX_TOKENS,
        "thinking": {"type": "disabled"},
    }
    # ensure_ascii=False — кириллица уходит настоящими UTF-8 байтами, не \uXXXX-эскейпами.
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={
            "Content-Type": "application/json; charset=utf-8",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )

    last_error = "неизвестная ошибка"
    for attempt in range(1 + MAX_RETRIES):
        try:
            with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT_S) as resp:
                raw = resp.read().decode("utf-8")
            parsed = json.loads(raw)
            content = parsed["choices"][0]["message"]["content"]
            if content and content.strip():
                return content, None
            last_error = f"пустой content (finish_reason={parsed['choices'][0].get('finish_reason')})"
        except urllib.error.HTTPError as e:
            body_snippet = e.read().decode("utf-8", errors="replace")[:300]
            last_error = f"HTTP {e.code}: {body_snippet}"
        except urllib.error.URLError as e:
            last_error = f"сетевая ошибка: {e.reason}"
        except (KeyError, IndexError, json.JSONDecodeError) as e:
            last_error = f"не распарсен ответ: {e!r}"
        if attempt < MAX_RETRIES:
            time.sleep(1.5)
    return None, last_error


# ── классификация ответа по 4 ожидаемым токенам ─────────────────────────────────────────


def classify_tokens(response: str, tokens_info: list[tuple[str, str, int]]) -> list[str]:
    """Для каждого (token_str, entity_type, n) вернуть 'verbatim' | 'distorted' | 'missing'."""
    results = []
    for token_str, entity_type, n in tokens_info:
        if token_str in response:
            results.append("verbatim")
            continue
        # «Искажён»: ядро вида TYPE_N узнаваемо, но не в исходном обрамлении/написании —
        # ищем TYPE, затем 0-3 не-буквенно-цифровых символа, затем N, без учёта регистра.
        core_re = re.compile(re.escape(entity_type) + r"[^0-9A-Za-zА-Яа-яЁё]{0,3}" + re.escape(str(n)), re.IGNORECASE)
        if core_re.search(response):
            results.append("distorted")
        else:
            results.append("missing")
    return results


# ── прогон одного комбо (формат × задача) ───────────────────────────────────────────────


def run_combo(format_name: str, prefix: str, suffix: str, task_key: str, task_label: str, instruction: str, api_key: str, base_url: str, model: str) -> dict:
    tokens_info = [
        (make_token(prefix, suffix, "PER", 1), "PER", 1),
        (make_token(prefix, suffix, "PER", 2), "PER", 2),
        (make_token(prefix, suffix, "ORG", 1), "ORG", 1),
        (make_token(prefix, suffix, "ORG", 2), "ORG", 2),
    ]
    p1, p2, o1, o2 = (t[0] for t in tokens_info)
    text = BASE_TEXT_TEMPLATE.format(p1=p1, p2=p2, o1=o1, o2=o2)
    prompt = build_prompt(instruction, [t[0] for t in tokens_info], text)

    runs = []
    for run_idx in range(RUNS_PER_COMBO):
        content, error = call_glm(prompt, api_key, base_url, model)
        if content is None:
            runs.append({"run": run_idx, "ok": False, "error": error, "response": None, "classes": None})
        else:
            classes = classify_tokens(content, tokens_info)
            runs.append({"run": run_idx, "ok": True, "error": None, "response": content, "classes": classes})
        time.sleep(SLEEP_BETWEEN_REQUESTS_S)

    return {
        "format": format_name,
        "task": task_key,
        "task_label": task_label,
        "tokens": [t[0] for t in tokens_info],
        "prompt": prompt,
        "runs": runs,
    }


# ── агрегация и отчёт ───────────────────────────────────────────────────────────────────


def combo_verbatim_rate(combo: dict) -> float | None:
    """Средняя по успешным прогонам доля дословно вернувшихся токенов (0..1). None — все run упали."""
    ok_runs = [r for r in combo["runs"] if r["ok"]]
    if not ok_runs:
        return None
    rates = [sum(1 for c in r["classes"] if c == "verbatim") / len(r["classes"]) for r in ok_runs]
    return sum(rates) / len(rates)


def combo_distorted_rate(combo: dict) -> float | None:
    ok_runs = [r for r in combo["runs"] if r["ok"]]
    if not ok_runs:
        return None
    rates = [sum(1 for c in r["classes"] if c == "distorted") / len(r["classes"]) for r in ok_runs]
    return sum(rates) / len(rates)


def fmt_pct(x: float | None) -> str:
    return "n/a" if x is None else f"{x * 100:.0f}%"


def print_report(results: list[dict]) -> None:
    by_format: dict[str, dict[str, dict]] = {}
    for combo in results:
        by_format.setdefault(combo["format"], {})[combo["task"]] = combo

    task_keys = [t[0] for t in TASKS]
    task_labels = [t[1] for t in TASKS]

    header = "| формат | " + " | ".join(task_labels) + " | среднее |"
    sep = "|---" * (len(task_labels) + 2) + "|"
    print("\n## verbatim_rate (формат × задача)\n")
    print(header)
    print(sep)

    format_avgs: list[tuple[str, float | None]] = []
    for format_name, prefix, suffix in TOKEN_FORMATS:
        example = make_token(prefix, suffix, "PER", 1)
        row_rates = []
        cells = []
        for task_key in task_keys:
            combo = by_format.get(format_name, {}).get(task_key)
            rate = combo_verbatim_rate(combo) if combo else None
            cells.append(fmt_pct(rate))
            if rate is not None:
                row_rates.append(rate)
        avg = sum(row_rates) / len(row_rates) if row_rates else None
        format_avgs.append((format_name, avg))
        print(f"| `{example}` | " + " | ".join(cells) + f" | **{fmt_pct(avg)}** |")

    print("\n## рейтинг форматов по средней выживаемости\n")
    ranked = sorted(format_avgs, key=lambda x: (x[1] is None, -(x[1] or 0)))
    for i, (format_name, avg) in enumerate(ranked, start=1):
        prefix, suffix = next((p, s) for n, p, s in TOKEN_FORMATS if n == format_name)
        example = make_token(prefix, suffix, "PER", 1)
        print(f"{i}. {format_name} (`{example}`) — {fmt_pct(avg)}")

    # counts
    total = sum(len(c["runs"]) for c in results)
    failed = sum(1 for c in results for r in c["runs"] if not r["ok"])
    print(f"\nЗапросов всего: {total}, успешно: {total - failed}, провалено (после ретраев): {failed}")

    # observations: distorted rate per format, top distortion examples
    print("\n## наблюдения по искажениям (distorted, не дословно, но ядро TYPE_N узнаваемо)\n")
    for format_name, prefix, suffix in TOKEN_FORMATS:
        example = make_token(prefix, suffix, "PER", 1)
        rates = []
        for task_key in task_keys:
            combo = by_format.get(format_name, {}).get(task_key)
            if combo:
                r = combo_distorted_rate(combo)
                if r is not None:
                    rates.append(r)
        avg = sum(rates) / len(rates) if rates else None
        if avg:
            print(f"- `{example}`: искажений в среднем {fmt_pct(avg)}")

    # recommendation
    current_default_name = "brackets"  # соответствует "[{type}_{n}]" в deperz/core.py
    top_format, top_avg = ranked[0] if ranked else (None, None)
    print("\n## рекомендация\n")
    if top_format is None:
        print("Недостаточно данных (все запросы провалились) — рекомендацию дать нельзя.")
        return

    current_avg = dict(format_avgs).get(current_default_name)
    print(f"Текущий дефолт `[{{type}}_{{n}}]` (formats=brackets): {fmt_pct(current_avg)} средней выживаемости.")
    print(f"Лучший измеренный формат: `{top_format}` — {fmt_pct(top_avg)}.")

    if top_format == current_default_name:
        print(
            "\nВывод: дефолт `[{type}_{n}]` уже лучший или наравне с лучшим по измерениям — "
            "менять не нужно."
        )
    else:
        gap = (top_avg or 0) - (current_avg or 0)
        if top_format == "bare":
            print(
                "\nВывод: формально `TYPE_N` (без обрамления) показал более высокую "
                "выживаемость, НО он структурно небезопасен для detokenize в deperz: "
                "`PER_1` — литеральная подстрока `PER_10`, и простая str.replace() при "
                "восстановлении испортит второй токен (см. обоснование скобочных "
                "делимитеров в исходном ТЗ deperz). Менять дефолт на bare нельзя независимо "
                "от результатов round-trip теста. Дефолт `[{type}_{n}]` оставить."
            )
        elif gap < 0.05:
            print(
                f"\nВывод: разница с дефолтом мала (~{gap * 100:.0f} п.п. на выборке из "
                f"{RUNS_PER_COMBO} прогонов на комбо) — в пределах шума. Менять дефолт не "
                "рекомендуется без большей выборки."
            )
        else:
            print(
                f"\nВывод: `{top_format}` заметно надёжнее дефолта (+{gap * 100:.0f} п.п.). "
                "Стоит рассмотреть смену дефолтного token_format, но сначала повторить "
                "измерение с большей выборкой (N=3 на комбо — минимальная устойчивость)."
            )


def main() -> None:
    env = load_env(ENV_PATH)
    api_key = env.get("ZHIPU_API_KEY")
    base_url = env.get("GLM_BASE_URL")
    model = env.get("GLM_MODEL")
    if not api_key or not base_url or not model:
        raise SystemExit("В .env не хватает ZHIPU_API_KEY / GLM_BASE_URL / GLM_MODEL")

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)

    results: list[dict] = []
    total_combos = len(TOKEN_FORMATS) * len(TASKS)
    done = 0
    for format_name, prefix, suffix in TOKEN_FORMATS:
        for task_key, task_label, instruction in TASKS:
            done += 1
            print(f"[{done}/{total_combos}] {format_name} × {task_key}...", flush=True)
            combo = run_combo(format_name, prefix, suffix, task_key, task_label, instruction, api_key, base_url, model)
            results.append(combo)
            rate = combo_verbatim_rate(combo)
            n_failed = sum(1 for r in combo["runs"] if not r["ok"])
            print(f"    verbatim_rate={fmt_pct(rate)} failed_runs={n_failed}", flush=True)
            # checkpoint после каждого комбо — не терять прогресс при обрыве.
            RAW_PATH.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")

    print_report(results)


if __name__ == "__main__":
    main()
