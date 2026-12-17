"""Живой кросс-режимный бенчмарк полезности LLM (RQ3b): raw vs mode='id' vs mode='surrogate'.

Сравнивает три условия на 80 синтетических русскоязычных деловых документах (240 вызовов API,
0 реальных ПДн, temperature=0.0):
  1. Structured Extraction (N=30 документов, 150 полей/режим): извлечение JSON-полей
     (person, org, inn, phone, email) с оценкой Exact Fact Recovery после `detokenize()`.
  2. Business Reply Generation (N=30 документов, 15 мужских + 15 женских ФИО): генерация
     короткого вежливого делового ответа на русском с оценкой сохранения ФИО, отсутствия
     артефактов и согласования рода («Уважаемый» / «Уважаемая») + точный парный тест Макнемара.
  3. Dual-Party Contract Analysis (N=20 документов): разбор фрагмента договора с двумя
     сторонами (Заказчик и Исполнитель), суммой и неустойкой — проверка отсутствия смешивания
     ролей после `detokenize()`.

Запуск:
    python research/benchmark_llm_utility.py --dry-run
    python research/benchmark_llm_utility.py
"""

from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path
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

# 30 полностью синтетических персон (15 мужских, 15 женских)
_PEOPLE_30 = [
    ("Иван Сергеевич Петров", "masc"),
    ("Мария Андреевна Соколова", "femn"),
    ("Дмитрий Викторович Волков", "masc"),
    ("Елена Николаевна Морозова", "femn"),
    ("Алексей Павлович Новиков", "masc"),
    ("Ольга Игоревна Кузнецова", "femn"),
    ("Сергей Олегович Смирнов", "masc"),
    ("Наталья Михайловна Фёдорова", "femn"),
    ("Кирилл Евгеньевич Лебедев", "masc"),
    ("Татьяна Романовна Козлова", "femn"),
    ("Андрей Владимирович Соловьёв", "masc"),
    ("Анна Дмитриевна Васильева", "femn"),
    ("Михаил Александрович Орлов", "masc"),
    ("Светлана Викторовна Павлова", "femn"),
    ("Виктор Григорьевич Зайцев", "masc"),
    ("Ирина Александровна Семёнова", "femn"),
    ("Роман Дмитриевич Макаров", "masc"),
    ("Юлия Сергеевна Голубева", "femn"),
    ("Павел Борисович Егоров", "masc"),
    ("Екатерина Павловна Виноградова", "femn"),
    ("Евгений Константинович Тихонов", "masc"),
    ("Дарья Олеговна Богданова", "femn"),
    ("Артём Игоревич Крылов", "masc"),
    ("Виктория Андреевна Воробьёва", "femn"),
    ("Максим Юрьевич Белов", "masc"),
    ("Ксения Михайловна Мельникова", "femn"),
    ("Денис Валерьевич Громов", "masc"),
    ("Анастасия Николаевна Денисова", "femn"),
    ("Николай Фёдорович Тарасов", "masc"),
    ("Полина Игоревна Никитина", "femn"),
]

_ORGS_30 = [
    "ООО «Ромашка-Девелопмент»", "ООО «ТехноПромСнаб»", "АО «Сибирский Тракт»",
    "ООО «Балтик-Логистика»", "ООО «УралСтройКомплект»", "АО «Поволжье-Энерго»",
    "ООО «Каспий-Транс»", "ООО «ДонАгроСервис»", "ООО «Север-Снаб»",
    "АО «Волга-Проект»", "ООО «Арктик-Инжиниринг»", "АО «Восточный Терминал»",
    "ПАО «Невская Энергетика»", "ООО «Кварц-Автоматика»", "АО «Алтайский Металл»",
    "ООО «Вектор-Сервис»", "ООО «Прибой-Телеком»", "АО «Кубань-Пром»",
    "ООО «Сфера-Консалтинг»", "ООО «Гранит-Монтаж»", "ПАО «ТрансСибРесурс»",
    "ООО «Омега-МедТех»", "АО «Байкал-ЛесПром»", "ООО «Импульс-Агро»",
    "ООО «Горизонт-ИТ»", "АО «Центр-Лизинг»", "ООО «Атлант-Склад»",
    "ООО «Спектр-Прибор»", "АО «Модуль-Строй»", "ООО «Кристалл-Лаб»",
]

_VALID_INNS = [
    "7707083893", "7801020302", "5001007322", "7710140679", "6601000270",
    "7702070139", "7736207543", "7728168971", "7707083893", "7710140679",
]


def clopper_pearson_ci(k: int, n: int, alpha: float = 0.05) -> list[float]:
    if n <= 0:
        return [0.0, 0.0]

    def _cdf_upper(p: float) -> float:
        return sum(math.comb(n, i) * (p ** i) * ((1.0 - p) ** (n - i)) for i in range(k + 1))

    def _cdf_lower(p: float) -> float:
        return sum(math.comb(n, i) * (p ** i) * ((1.0 - p) ** (n - i)) for i in range(k, n + 1))

    if k == 0:
        low = 0.0
    else:
        lo, hi = 0.0, 1.0
        for _ in range(60):
            mid = (lo + hi) / 2.0
            if _cdf_lower(mid) > alpha / 2.0:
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
            if _cdf_upper(mid) > alpha / 2.0:
                lo = mid
            else:
                hi = mid
        high = hi

    return [round(low, 4), round(high, 4)]


def mcnemar_exact_p(a_results: list[int], b_results: list[int]) -> dict:
    """Точный двусторонний биномиальный тест Макнемара для парных бинарных исходов."""
    b_01 = sum(1 for a, b in zip(a_results, b_results) if a == 0 and b == 1)
    c_10 = sum(1 for a, b in zip(a_results, b_results) if a == 1 and b == 0)
    n_disc = b_01 + c_10
    if n_disc == 0:
        p_val = 1.0
    else:
        k_min = min(b_01, c_10)
        tail = sum(math.comb(n_disc, i) * (0.5 ** n_disc) for i in range(k_min + 1))
        p_val = min(1.0, 2.0 * tail)
    return {
        "n_pairs": len(a_results),
        "discordant_01": b_01,
        "discordant_10": c_10,
        "p_value_exact": round(p_val, 6),
    }


def build_datasets(n_extract: int = 30, n_reply: int = 30, n_contract: int = 20):
    extract_docs = []
    for i in range(n_extract):
        per, _ = _PEOPLE_30[i % len(_PEOPLE_30)]
        org = _ORGS_30[i % len(_ORGS_30)]
        inn = _VALID_INNS[i % len(_VALID_INNS)]
        phone = f"+7 9{10 + (i * 3) % 89:02d} {100 + i * 17:03d}-{10 + i:02d}-{20 + i:02d}"
        email = f"contract{i + 1}@client-demo.ru"
        money = f"{150 + i * 25} 000 руб."
        extract_docs.append((per, org, inn, phone, email, money))

    reply_docs = []
    for i in range(n_reply):
        per, gender = _PEOPLE_30[i % len(_PEOPLE_30)]
        org = _ORGS_30[i % len(_ORGS_30)]
        money = f"{180 + i * 20} 000 руб."
        reply_docs.append((per, gender, org, money))

    contract_docs = []
    penalties = ["0.1 % в день", "0.2 % в день", "0.5 % за каждый день просрочки", "5 % от суммы договора"]
    for i in range(n_contract):
        c_per, _ = _PEOPLE_30[(i * 2) % len(_PEOPLE_30)]
        c_org = _ORGS_30[(i * 2) % len(_ORGS_30)]
        v_per, _ = _PEOPLE_30[(i * 2 + 1) % len(_PEOPLE_30)]
        v_org = _ORGS_30[(i * 2 + 1) % len(_ORGS_30)]
        money = f"{300 + i * 45} 000 руб."
        penalty = penalties[i % len(penalties)]
        contract_docs.append((c_per, c_org, v_per, v_org, money, penalty))

    return extract_docs, reply_docs, contract_docs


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
        "max_tokens": 1024,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }).encode("utf-8")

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
    parser = argparse.ArgumentParser(description="Live cross-mode LLM utility benchmark for deperz")
    parser.add_argument("--dry-run", action="store_true", help="Validate dataset & tokenization without API calls")
    parser.add_argument("--n-extract", type=int, default=30)
    parser.add_argument("--n-reply", type=int, default=30)
    parser.add_argument("--n-contract", type=int, default=20)
    args = parser.parse_args()

    extract_docs, reply_docs, contract_docs = build_datasets(args.n_extract, args.n_reply, args.n_contract)
    known_dict = {
        "PER": [p[0] for p in _PEOPLE_30],
        "ORG": list(_ORGS_30),
    }

    if args.dry_run:
        for mode in ("id", "surrogate"):
            d = Deperz(dictionary=known_dict, use_ner=False, mode=mode, seed=101)
            for per, org, inn, phone, email, money in extract_docs[:3]:
                raw = f"Договор: {org} (ИНН {inn}), {per}, {money}, {phone}, {email}."
                anon, vault = d.tokenize(raw)
                assert d.detokenize(anon, vault) == raw, f"Roundtrip failed in {mode}"
            for c_per, c_org, v_per, v_org, money, penalty in contract_docs[:3]:
                raw = f"Заказчик: {c_org} ({c_per}). Исполнитель: {v_org} ({v_per}). Сумма: {money}. Неустойка: {penalty}."
                anon, vault = d.tokenize(raw)
                assert d.detokenize(anon, vault) == raw, f"Contract roundtrip failed in {mode}"
        print(f"DRY-RUN OK: extract={len(extract_docs)}, reply={len(reply_docs)}, contract={len(contract_docs)}")
        return 0

    env = load_env(ENV_PATH) if ENV_PATH.is_file() else {}
    api_key = (
        os.environ.get("DEEPSEEK_API_KEY")
        or os.environ.get("OPENAI_API_KEY")
        or env.get("DEEPSEEK_API_KEY")
        or env.get("OPENAI_API_KEY")
        or ""
    )
    base_url = (
        os.environ.get("OPENAI_BASE_URL")
        or env.get("OPENAI_BASE_URL")
        or "https://api.deepseek.com/v1"
    )
    model = (
        os.environ.get("OPENAI_MODEL")
        or env.get("OPENAI_MODEL")
        or "deepseek-flash"
    )
    if not api_key:
        raise RuntimeError("Set DEEPSEEK_API_KEY or OPENAI_API_KEY to run live LLM utility benchmark")

    summary: dict = {
        "model": model,
        "base_url": base_url,
        "total_api_calls": (len(extract_docs) + len(reply_docs) + len(contract_docs)) * 3,
        "extraction": {},
        "reply": {},
        "contract_dual_party": {},
        "statistical_tests": {},
    }

    # ── Task 1: Structured Extraction ─────────────────────────────────────────────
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

        for idx, (per, org, inn, phone, email, money) in enumerate(extract_docs):
            raw_doc = (
                f"Договор № {200 + idx}: контрагент {org} (ИНН {inn}), "
                f"подписант {per}, сумма {money}, контакты: {phone}, {email}."
            )
            prompt_doc, vault = (raw_doc, {}) if cond == "raw" else d.tokenize(raw_doc)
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
            time.sleep(0.15)

        n = len(extract_docs)
        summary["extraction"][cond] = {
            "docs": n,
            "fields_total": total_fields,
            "field_recovery_rate": round(exact_fields / total_fields, 4),
            "exact_doc_rate": round(exact_docs / n, 4),
            "exact_doc_ci95_cp": clopper_pearson_ci(exact_docs, n),
            "median_llm_ms": round(sorted(latencies)[len(latencies) // 2], 1),
        }
        print(f"Extraction [{cond:9s}]: field={exact_fields}/{total_fields}, doc={exact_docs}/{n}")

    # ── Task 2: Russian Business Reply (Gender Agreement) ─────────────────────────
    sys_reply = (
        "Напиши короткий вежливый деловой ответ на русском (2 предложения). "
        "Начни строго с обращения «Уважаемый ...!» или «Уважаемая ...!» с полным ФИО из письма "
        "(точно как написано в письме, не меняй написание имени), подтверди получение договора от организации и сумму."
    )
    reply_gender_vectors: dict[str, list[int]] = {}

    for cond in ("raw", "id", "surrogate"):
        d = Deperz(dictionary=known_dict, use_ner=False, mode="id" if cond == "id" else "surrogate", seed=202)
        name_preserved = 0
        gender_ok = 0
        zero_artifacts = 0
        gender_vec: list[int] = []
        samples = []

        for per, gender, org, money in reply_docs:
            raw_doc = f"От кого: {per} ({org}). Направляю договор на сумму {money}. Прошу подтвердить получение."
            prompt_doc, vault = (raw_doc, {}) if cond == "raw" else d.tokenize(raw_doc)
            reply = call_llm(base_url, api_key, model, sys_reply, prompt_doc)
            restored = d.detokenize(reply, vault) if cond != "raw" else reply

            if per in restored or per.split()[0] in restored:
                name_preserved += 1

            expected_sal = "Уважаемый" if gender == "masc" else "Уважаемая"
            g_hit = 1 if expected_sal in restored else 0
            gender_ok += g_hit
            gender_vec.append(g_hit)

            has_token_artifact = bool(re.search(r"\[(?:PER|ORG|MONEY|INN|EMAIL|PHONE)_\d+\]", restored))
            has_surrogate_leftover = any(k in restored for k in vault) if cond == "surrogate" else False
            if not has_token_artifact and not has_surrogate_leftover:
                zero_artifacts += 1

            if len(samples) < 2:
                samples.append({"gender": gender, "prompt": prompt_doc, "restored": restored})
            time.sleep(0.15)

        reply_gender_vectors[cond] = gender_vec
        n = len(reply_docs)
        summary["reply"][cond] = {
            "docs": n,
            "name_preserved_rate": round(name_preserved / n, 4),
            "gender_agreement_rate": round(gender_ok / n, 4),
            "gender_agreement_k_n": f"{gender_ok}/{n}",
            "gender_agreement_ci95_cp": clopper_pearson_ci(gender_ok, n),
            "zero_artifact_rate": round(zero_artifacts / n, 4),
            "samples": samples,
        }
        print(f"Reply      [{cond:9s}]: name={name_preserved}/{n}, gender={gender_ok}/{n}, clean={zero_artifacts}/{n}")

    summary["statistical_tests"]["reply_gender_id_vs_surrogate"] = mcnemar_exact_p(
        reply_gender_vectors["id"], reply_gender_vectors["surrogate"]
    )
    summary["statistical_tests"]["reply_gender_raw_vs_surrogate"] = mcnemar_exact_p(
        reply_gender_vectors["raw"], reply_gender_vectors["surrogate"]
    )

    # ── Task 3: Dual-Party Contract Role Analysis ─────────────────────────────────
    sys_contract = (
        "Разбери фрагмент договора и верни ТОЛЬКО валидный JSON с ключами: "
        '"client_org", "client_person", "contractor_org", "contractor_person", "amount", "penalty". '
        "Сохраняй названия, ФИО и суммы точно как в тексте."
    )

    for cond in ("raw", "id", "surrogate"):
        d = Deperz(dictionary=known_dict, use_ner=False, mode="id" if cond == "id" else "surrogate", seed=303)
        roles_ok = 0
        amount_ok = 0
        clean_ok = 0
        latencies = []

        for idx, (c_per, c_org, v_per, v_org, money, penalty) in enumerate(contract_docs):
            raw_doc = (
                f"Договор подряда № {700 + idx}. "
                f"Заказчик: {c_org} в лице {c_per}. "
                f"Исполнитель: {v_org} в лице {v_per}. "
                f"Цена договора: {money}. Неустойка за просрочку: {penalty}."
            )
            prompt_doc, vault = (raw_doc, {}) if cond == "raw" else d.tokenize(raw_doc)
            t0 = time.perf_counter()
            reply = call_llm(base_url, api_key, model, sys_contract, prompt_doc)
            latencies.append((time.perf_counter() - t0) * 1000.0)
            restored = d.detokenize(reply, vault) if cond != "raw" else reply
            parsed = _extract_json(restored)

            c_org_got = str(parsed.get("client_org", ""))
            c_per_got = str(parsed.get("client_person", ""))
            v_org_got = str(parsed.get("contractor_org", ""))
            v_per_got = str(parsed.get("contractor_person", ""))
            amt_got = str(parsed.get("amount", ""))
            pen_got = str(parsed.get("penalty", ""))

            if (c_org in c_org_got and c_per in c_per_got and v_org in v_org_got and v_per in v_per_got):
                roles_ok += 1
            if (money in amt_got or money.replace(" руб.", "") in amt_got) and (penalty.split()[0] in pen_got):
                amount_ok += 1

            has_tok = bool(re.search(r"\[(?:PER|ORG|MONEY|INN|EMAIL|PHONE)_\d+\]", restored))
            has_sur = any(k in restored for k in vault) if cond == "surrogate" else False
            if not has_tok and not has_sur:
                clean_ok += 1
            time.sleep(0.15)

        n = len(contract_docs)
        summary["contract_dual_party"][cond] = {
            "docs": n,
            "role_preservation_rate": round(roles_ok / n, 4),
            "role_preservation_k_n": f"{roles_ok}/{n}",
            "role_preservation_ci95_cp": clopper_pearson_ci(roles_ok, n),
            "amount_penalty_rate": round(amount_ok / n, 4),
            "zero_artifact_rate": round(clean_ok / n, 4),
            "median_llm_ms": round(sorted(latencies)[len(latencies) // 2], 1),
        }
        print(f"Contract   [{cond:9s}]: roles={roles_ok}/{n}, amount+pen={amount_ok}/{n}, clean={clean_ok}/{n}")

    RESULTS_PATH.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"\nSaved to {RESULTS_PATH}")
    print("McNemar (id vs surrogate):", summary["statistical_tests"]["reply_gender_id_vs_surrogate"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
