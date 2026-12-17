# deperz

[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.25318412.svg)](https://doi.org/10.5281/zenodo.25318412)
[![ORCID](https://img.shields.io/badge/ORCID-0009--0001--1711--5395-A6CE39?logo=orcid&logoColor=white)](https://orcid.org/0009-0001-1711-5395)

**Reversible PII de-identification for cross-border LLM workflows under Russian Federal Law 152-FZ and Roskomnadzor (RKN) Order No. 140.**

`deperz` is a local, deterministic-first privacy gateway library and CLI for Russian and mixed business text. Before sending prompts to external LLM APIs, `deperz` replaces personal data (PII) using either of the two legal anonymization methods defined in **RKN Order No. 140 (19 June 2025, effective 1 September 2025)**:

1. **Identifier substitution (`mode="id"`, Appendix 2, §§ 2–3):** replaces PII with stable tokens (`[PER_1]`, `[ORG_1]`, `[INN_1]`, …).
2. **Morphologically consistent surrogate dictionary (`mode="surrogate"`, Appendix 2, § 9(3)):** replaces PII with realistic synthetic Russian surrogates (preserving gender, structure, and grammatical case via `pymorphy3`, and generating checksum-valid synthetic INN, OGRN, SNILS, and Luhn payment cards) plus optional user-supplied `custom_replacements`.

The correspondence key (**`Vault`**) stays inside the operator's perimeter (with optional TTL and authenticated encryption) and is never transmitted to third parties. Every `tokenize` / `detokenize` call can be logged to an append-only JSONL **`AuditLog`** containing only cryptographic hashes and category counts — **zero raw PII** (Appendix 1, § 1(7) of RKN Order No. 140).

Licensed under **GNU GPLv3 or later** ([LICENSE](LICENSE)).

---

## Installation

```bash
pip install deperz          # structural detectors (regex + checksums) + Vault + AuditLog + CLI
pip install "deperz[ner]"   # + Natasha NER (PER / ORG / LOC)
pip install "deperz[morph]" # + pymorphy3 (Russian declension in dictionary & surrogate/detokenize)
pip install "deperz[all]"   # full recommended stack
```

---

## Quickstart

### 1. Surrogate Dictionary Mode (RKN Order No. 140, § 9(3)) + Isolated Vault + Audit Log

```python
from deperz import AuditLog, Deperz

audit = AuditLog("audit.jsonl")
gateway = Deperz(
    dictionary={"PER": ["Иван Сергеевич Петров"], "ORG": ["ООО «Ромашка»"]},
    use_ner=True,
    mode="surrogate",
    audit_log=audit,
    policy_id="rkn140-prod-v1",
    ttl_seconds=3600,
)

raw = "Направьте договор Ивану Сергеевичу Петрову в ООО «Ромашка» (ИНН 7707083893, +7 916 000-11-22)."
anonymized, vault, record = gateway.tokenize_vault(raw)

# Keep `vault` strictly inside your perimeter (optional authenticated encryption):
encrypted_vault = vault.encrypt("your-vault-passphrase")

# Send ONLY `anonymized` to an external LLM API, then restore the response locally:
restored = gateway.detokenize(anonymized, vault)
assert restored == raw
```

### 2. Identifier Mode (`mode="id"`, RKN Order No. 140, §§ 2–3)

```python
from deperz import Deperz

d = Deperz(dictionary={"ORG": ["ООО Ромашка-Девелопмент"]}, mode="id")
tokenized, vault = d.tokenize("Пишите на petrov@romashka.ru по ООО Ромашка-Девелопмент.")
# tokenized -> "Пишите на [EMAIL_1] по [ORG_1]."
restored = d.detokenize(tokenized, vault)
```

### 3. Command-Line Interface

```bash
deperz tokenize -i prompt.txt -o safe_prompt.txt --vault vault.dpzv \
  --mode surrogate --use-ner --passphrase "secret" --audit-log audit.jsonl

deperz detokenize -i llm_reply.txt -o final_reply.txt --vault vault.dpzv \
  --passphrase "secret" --audit-log audit.jsonl
```

---

## Supported PII Categories (16 Types)

| Layer | Categories | Notes |
| --- | --- | --- |
| **Structural** (always on) | `EMAIL`, `PHONE`, `INN` (10/12), `OGRN` (13/15), `KPP`, `SNILS`, `CARD` (Luhn), `ACCOUNT` (20-digit), `PASSPORT`, `BIRTHDATE` (contextual), `PLATE` (RU GOST), `ADDRESS` (structured RU), `IP`, `MONEY` | Checksum validation (`INN`, `OGRN`, `SNILS`, `Luhn`), Cyrillic email homoglyph normalization, numeric range guards |
| **Dictionary** (`dictionary=...`) | Any custom entity types (`PER`, `ORG`, …) | Russian declension (`decline=True`), partial name forms (`И. С. Петров`, `match_partials=True`), legal-form stripping for `ORG` |
| **NER** (`use_ner=True`) | `PER`, `ORG`, `LOC` | Natasha NER with legal/regulatory safe-zones (`СП`, `ГОСТ`, `152-ФЗ`, `Приказ МЧС/РКН`, `ФСТЭК`) and imperative stoplist |

---

## Reproducible Benchmark & Research Paper

All experiments are fully reproducible from this repository on a synthetic 240-document Russian business corpus (0 real PII, fixed seed `20261216`):

```bash
python -m pytest -q
python research/benchmark_152fz.py --verify
```

- Full paper (English): [`paper/paper.en.md`](paper/paper.en.md) · LaTeX source: [`paper/paper.tex`](paper/paper.tex) · BibTeX: [`paper/references.bib`](paper/references.bib)
- Full paper (Russian): [`paper/paper.ru.md`](paper/paper.ru.md)
- Interactive web version: [labs.gundyrev.com/deperz.html](https://labs.gundyrev.com/deperz.html)
- Benchmark results JSON: [`research/benchmark_152fz_results.json`](research/benchmark_152fz_results.json)

---

## Legal Disclaimer & Scope

`deperz` provides technical controls aligned with **Federal Law No. 152-FZ** and **Roskomnadzor Order No. 140 (19 June 2025)**: reversible identifier/surrogate substitution, isolated encrypted key storage (`Vault`), and PII-free operation logging (`AuditLog`). Technical de-identification does not replace an operator's organizational duties (internal regulations, primary localization in Russia under Art. 18(5) of 152-FZ, and contextual quasi-identifier review).

## Citation

See [`CITATION.cff`](CITATION.cff) or [`paper/references.bib`](paper/references.bib).

## License

GNU General Public License v3.0 or later — see [`LICENSE`](LICENSE).
