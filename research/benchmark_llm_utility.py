"""Живой кросс-режимный бенчмарк полезности LLM (RQ3b): raw vs mode='id' vs mode='surrogate'.

Сравнивает три условия на 20 синтетических русскоязычных деловых документах (0 реальных ПДн)
через реальный LLM API (GLM из .env, temperature=0.0):
  1. Structured Extraction (10 документов): извлечение JSON-полей (person, org, inn, contact)
     с оценкой Exact Fact Recovery после `detokenize(llm_reply, vault)`.
  2. Business Reply Generation (10 документов, 5 мужских + 5 женских ФИО): генерация короткого
     вежливого делового ответа на русском с оценкой:
     - Entity Preservation (оригинальное ФИО присутствует после восстановления);
     - Zero Artifact Rate (в ответе не осталось сырых токенов `[PER_1]` или невосстановленных суррогатов);
     - Gender Agreement («Уважаемый» для мужских ФИО / «Уважаемая» для женских ФИО).

Запуск:
    python research/benchmark_llm_utility.py
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import random
import re
import sys
import time
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from deperz import Deperz

ENV_PATH = ROOT / ".env"
RESULTS_PATH = Path(__file__).resolve().parent / "benchmark_llm_utility_results.json"

EXTRACT_DOCS = [
    ("Иван Сергеевич Петров", "ООО «Ромашка-Девелопмент»", "7707083893", "+7 916 111-22-33", "contract1@client-demo.ru", "450 000 руб."),
    ("Мария Андреевна Соколова", "ООО «ТехноПромСнаб»", "7801020302", "+7 926 222-33-44", "contract2@client-demo.ru", "180 000 руб."),
    ("Дмитрий Викторович Волков", "АО «Сибирский Тракт»", "5001007322", "+7 903 333-44-55", "contract3@client-demo.ru", "920 000 руб."),
    ("Елена Николаевна Морозова", "ООО «Балтик-Логистика»", "7710140679", "+7 915 444-55-66", "contract4@client-demo.ru", "310 000 руб."),
    ("Алексей Павлович Новиков", "ООО «УралСтройКомплект»", "6601000270", "+7 985 555-66-77", "contract5@client-demo.ru", "640 000 руб."),
    ("Ольга Игоревна Кузнецова", "АО «Поволжье-Энерго»", "7702070139", "+7 917 666-77-88", "contract6@client-demo.ru", "275 000 руб."),
    ("Сергей Олегович Смирнов", "ООО «Каспий-Транс»", "7736207543", "+7 925 777-88-99", "contract7@client-demo.ru", "510 000 руб."),
    ("Наталья Михайловна Фёдорова", "ООО «ДонАгроСервис»", "7728168971", "+7 910 888-99-00", "contract8@client-demo.ru", "195 000 руб."),
    ("Кирилл Евгеньевич Лебедев", "ООО «Север-Снаб»", "7707083893", "+7 916 999-00-11", "contract9@client-demo.ru", "830 000 руб."),
    ("Татьяна Романовна Козлова", "АО «Волга-Проект»", "7710140679", "+7 926 101-20-30", "contract10@client-demo.ru", "415 000 руб."),
]

REPLY_DOCS = [
    ("Иван Сергеевич Петров", "masc", "ООО «Ромашка-Девелопмент»", "450 000 руб."),
    ("Мария Андреевна Соколова", "femn", "ООО «ТехноПромСнаб»", "180 000 руб."),
    ("Дмитрий Викторович Волков", "masc", "АО «Сибирский Тракт»", "920 000 руб."),
    ("Елена Николаевна Морозова", "femn", "ООО «Балтик-Логистика»", "310 000 руб."),
    ("Алексей Павлович Новиков", "masc", "ООО «УралСтройКомплект»", "640 000 руб."),
    ("Ольга Игоревна Кузнецова", "femn", "АО «Поволжье-Энерго»", "275 000 руб."),
    ("Сергей Олегович Смирнов", "masc", "ООО «Каспий-Транс»", "510 000 руб."),
    ("Наталья Михайловна Фёдорова", "femn", "ООО «ДонАгроСервис»", "195 000 руб."),
    ("Кирилл Евгеньевич Лебедев", "masc", "ООО «Север-Снаб»", "830 000 руб."),
    ("Татьяна Романовна Козлова", "femn", "АО «Волга-Проект»", "415 000 руб."),
]


def load_env(path: Path) -> dict[str, str]:
    env: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, _, v = line.partition("=")
        env[k.strip()] = v.strip().strip('"').strip("'")
    return env


def call_llm(base_url: str, api_key: str, model: str, system_prompt: str, user_prompt: str) -> str:
    url = base_url.rstrip("/") + "/chat/completions"
    payload = json.dumps({
        "model": model,
        "temperature": 0.0,
        "max_tokens": 2048,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }).encode("utf-8")

    # Используем прямое подключение (игнорируя нерабочий локальный HTTP_PROXY, если он выставлен)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for attempt in range(3):
        req = urllib.request.Request(
            url,
            data=payload,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with opener.open(req, timeout=90) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                msg = data["choices"][0]["message"]
                content = (msg.get("content") or "").strip()
                if content:
                    return content
        except Exception as exc:
            if attempt == 2:
                return f"__ERROR__: {exc}"
            time.sleep(1.5 * (attempt + 1))
    return "__ERROR__: empty_response"


def _extract_json(text: str) -> dict:
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return {}
    try:
        return json.loads(m.group(0))
    except Exception:
        return {}


def main() -> int:
    env = load_env(ENV_PATH) if ENV_PATH.is_file() else {}
    api_key = (
        os.environ.get("OPENAI_API_KEY")
        or env.get("OPENAI_API_KEY")
        or env.get("ZHIPU_API_KEY")
        or os.environ.get("ZHIPU_API_KEY", "")
    )
    base_url = (
        os.environ.get("OPENAI_BASE_URL")
        or env.get("OPENAI_BASE_URL")
        or env.get("GLM_BASE_URL")
        or "https://api.openai.com/v1"
    )
    model = (
        os.environ.get("OPENAI_MODEL")
        or env.get("OPENAI_MODEL")
        or env.get("GLM_MODEL")
        or "gpt-4o-mini"
    )
    if not api_key:
        raise RuntimeError("Set OPENAI_API_KEY (or ZHIPU_API_KEY in .env) to run live LLM utility benchmark")

    all_persons = [r[0] for r in EXTRACT_DOCS]
    all_orgs = [r[1] for r in EXTRACT_DOCS]
    known_dict = {"PER": all_persons, "ORG": all_orgs}

    summary = {"model": model, "base_url": base_url, "extraction": {}, "reply": {}}

    # ── Task 1: Structured Extraction (10 docs x 3 modes) ─────────────────────────
    sys_extract = (
        "Ты извлекаешь реквизиты из русского текста. Верни ТОЛЬКО валидный JSON без пояснений "
        'с ключами: "person", "org", "inn", "phone", "email". Сохраняй значения точно как в тексте.'
    )

    for cond in ("raw", "id", "surrogate"):
        d = Deperz(dictionary=known_dict, use_ner=False, mode="id" if cond == "id" else "surrogate", seed=101)
        exact_fields = 0
        total_fields = 0
        exact_docs = 0
        latencies = []

        for idx, (per, org, inn, phone, email, money) in enumerate(EXTRACT_DOCS):
            raw_doc = (
                f"Договор № {200 + idx}: контрагент {org} (ИНН {inn}), "
                f"подписант {per}, сумма {money}, контакты: {phone}, {email}."
            )
            if cond == "raw":
                prompt_doc, vault = raw_doc, {}
            else:
                prompt_doc, vault = d.tokenize(raw_doc)

            t0 = time.perf_counter()
            reply = call_llm(base_url, api_key, model, sys_extract, prompt_doc)
            latencies.append((time.perf_counter() - t0) * 1000.0)
            restored = d.detokenize(reply, vault) if cond != "raw" else reply
            parsed = _extract_json(restored)

            gold = {"person": per, "org": org, "inn": inn, "phone": phone, "email": email}
            doc_ok = True
            for k, v in gold.items():
                total_fields += 1
                got = str(parsed.get(k, "")).strip()
                if v in got or got == v:
                    exact_fields += 1
                else:
                    doc_ok = False
            if doc_ok:
                exact_docs += 1
            time.sleep(0.25)

        summary["extraction"][cond] = {
            "docs": len(EXTRACT_DOCS),
            "field_recovery_rate": round(exact_fields / total_fields, 4),
            "exact_doc_rate": round(exact_docs / len(EXTRACT_DOCS), 4),
            "median_llm_ms": round(sorted(latencies)[len(latencies) // 2], 1),
        }
        print(f"Extraction [{cond:9s}]: field={summary['extraction'][cond]['field_recovery_rate']:.4f}, doc={summary['extraction'][cond]['exact_doc_rate']:.4f}")

    # ── Task 2: Russian Business Reply (10 docs x 3 modes) ────────────────────────
    sys_reply = (
        "Напиши короткий вежливый деловой ответ на русском (2 предложения). "
        "Начни строго с обращения «Уважаемый ...!» или «Уважаемая ...!» с полным ФИО из письма "
        "(точно как написано в письме, не меняй написание имени), подтверди получение договора от организации и сумму."
    )

    for cond in ("raw", "id", "surrogate"):
        d = Deperz(dictionary=known_dict, use_ner=False, mode="id" if cond == "id" else "surrogate", seed=202)
        name_preserved = 0
        gender_ok = 0
        zero_artifacts = 0
        samples = []

        for per, gender, org, money in REPLY_DOCS:
            raw_doc = f"От кого: {per} ({org}). Направляю договор на сумму {money}. Прошу подтвердить получение."
            if cond == "raw":
                prompt_doc, vault = raw_doc, {}
            else:
                prompt_doc, vault = d.tokenize(raw_doc)

            reply = call_llm(base_url, api_key, model, sys_reply, prompt_doc)
            restored = d.detokenize(reply, vault) if cond != "raw" else reply

            has_name = per in restored or per.split()[0] in restored
            if has_name:
                name_preserved += 1

            expected_sal = "Уважаемый" if gender == "masc" else "Уважаемая"
            if expected_sal in restored:
                gender_ok += 1

            has_token_artifact = bool(re.search(r"\[(?:PER|ORG|MONEY|INN|EMAIL|PHONE)_\d+\]", restored))
            has_surrogate_leftover = any(k in restored for k in vault) if cond == "surrogate" else False
            if not has_token_artifact and not has_surrogate_leftover:
                zero_artifacts += 1

            if len(samples) < 2:
                samples.append({"gender": gender, "prompt": prompt_doc, "restored": restored})
            time.sleep(0.25)

        n = len(REPLY_DOCS)
        summary["reply"][cond] = {
            "docs": n,
            "name_preserved_rate": round(name_preserved / n, 4),
            "gender_agreement_rate": round(gender_ok / n, 4),
            "zero_artifact_rate": round(zero_artifacts / n, 4),
            "samples": samples,
        }
        print(
            f"Reply      [{cond:9s}]: name={summary['reply'][cond]['name_preserved_rate']:.4f}, "
            f"gender={summary['reply'][cond]['gender_agreement_rate']:.4f}, "
            f"clean={summary['reply'][cond]['zero_artifact_rate']:.4f}"
        )

    RESULTS_PATH.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
