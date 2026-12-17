# Reversible Text De-Identification for Cross-Border LLM Workflows under Russian Federal Law 152-FZ and RKN Order No. 140

**Author:** Maksim Gundyrev (Independent Researcher, Gundyrev Labs) · ORCID: [0009-0001-1711-5395](https://orcid.org/0009-0001-1711-5395)  
**Date:** December 16, 2026  
**Version:** 1.0 (Software: `deperz` v0.2.0, GNU GPLv3)  
**DOI:** [10.5281/zenodo.25318412](https://doi.org/10.5281/zenodo.25318412) (All versions: [10.5281/zenodo.25318411](https://doi.org/10.5281/zenodo.25318411))  
**Repository:** [github.com/maxyotka/deperz](https://github.com/maxyotka/deperz)  
**Interactive Companion:** [labs.gundyrev.com/deperz.html](https://labs.gundyrev.com/deperz.html)

---

## Abstract

Sending Russian business documents to external Large Language Model (LLM) APIs creates acute legal exposure under Russian Federal Law No. 152-FZ (cross-border transfer, Art. 12; data localization, Art. 18(5)) and Code of Administrative Offenses Art. 13.11 (fines up to 15M RUB and repeated-leak turnover penalties of 1–3%, 25M–500M RUB). Standard entity-level NLP benchmarks report aggregate F1 scores that conceal catastrophic document-level leakage: even a 2% false-negative rate violates compliance on multi-entity business records. We present **deperz**, an open-source (GPLv3) local de-identification gateway explicitly engineered around **Roskomnadzor (RKN) Order No. 140 of 19 June 2025** (effective 1 September 2025). The system implements both statutory reversible methods—*identifier substitution* (`mode="id"`, Appendix 2, §§ 2–3) and *morphologically consistent semantic surrogate substitution* (`mode="surrogate"`, Appendix 2, § 9(3))—paired with an isolated encrypted key store (`Vault`) and a PII-free JSONL audit trail (`AuditLog`, Appendix 1, § 1(7)). On a reproducible 240-document synthetic Russian business benchmark (1,320 gold entities across 16 PII types, 40 legal hard negatives, and 40 adversarial cases), ablation shows that structural detectors alone achieve `F1 = 0.8621` yet `0.0000` Document-Level Zero-Leak Rate (ZLR); adding exact dictionary matching raises ZLR only to `0.1500` due to Russian inflection; morphological dictionary expansion + partial name forms lifts ZLR to `0.5000`; and the hardened hybrid pipeline (`structural + dictionary + Natasha NER`) reaches `ZLR = 1.0000` (95% CI `[1.00, 1.00]`) and `1.0000` Hard-Negative Specificity (up from `0.6250` prior to regulatory/imperative post-filtering) at `4.30 ms` median latency. Both RKN-140 modes achieve `1.0000` exact round-trip fidelity, `1.0000` surrogate checksum validity, and `0` raw PII leaks in audit logs and encrypted vaults (`5.12 ms` vs. `5.61 ms` round-trip median). We explicitly delineate remaining threats to validity, including contextual quasi-identifiers and unmodeled obfuscation vectors.

---

## 1. Introduction & Research Questions

Organizations in Russia increasingly integrate frontier LLMs (OpenAI, Anthropic, Google, Zhipu) into contract review, customer support, and internal knowledge workflows. However, business prompts routinely contain direct personal data (PII): full names in inflected Russian forms, taxpayer IDs (INN), pension numbers (SNILS), passport series, bank accounts, postal addresses, and corporate contacts.

Under **Federal Law No. 152-FZ** (as amended through 26 July 2026) and **RKN Order No. 140** (19 June 2025, superseding Order No. 996 of 2013), transmitting raw PII to foreign API providers triggers cross-border transfer notification obligations (Art. 12), localization restrictions (Art. 18(5), tightened by 23-FZ of 28 February 2025), and severe administrative liability under **KoAP RF Art. 13.11** (amended by 420-FZ of 30 November 2024).

Existing text anonymization tools face three practical gaps in Russian LLM workflows:
1. **Metric mismatch:** academic evaluation prioritizes token/entity F1, whereas regulatory compliance requires **Document-Level Zero-Leak Rate (ZLR)** and **Hard-Negative Specificity** (preserving legal citations such as `СП 1.13130.2020`, `152-ФЗ`, `Приказ МЧС № 533`).
2. **Morphological fragility:** Russian is richly inflected (6 grammatical cases, gender agreement). Exact-match dictionaries miss inflected forms (*«Ивану Петрову»*, *«договор с Ромашкой»*), while naive placeholder tokens (`[PER_1]`) degrade grammatical fluency in LLM outputs.
3. **Compliance primitives:** most NLP redactors output plain strings without enforcing key isolation (`Vault` TTL/encryption) or non-PII operation logging (`AuditLog`) required by RKN Order No. 140.

We address three research questions:
- **RQ1 (Legal-to-Technical Mapping):** How do the statutory mandates of Federal Law 152-FZ and RKN Order No. 140 translate into verifiable software invariants for an LLM de-identification gateway?
- **RQ2 (Detection Ablation & Failure Modes):** How do entity-level F1, Document-Level Zero-Leak Rate (ZLR), and Hard-Negative Specificity behave across structural, dictionary (exact vs. inflected/partial), and hybrid NER configurations on Russian business documents?
- **RQ3 (Identifiers vs. Surrogate Dictionaries):** What are the round-trip fidelity, checksum validity, security invariant, and latency trade-offs between the two statutory RKN-140 methods (`mode="id"` vs. `mode="surrogate"`)?

**Contributions:**
1. A formal mapping between RKN Order No. 140 (2025) requirements and executable invariants implemented in `deperz` v0.2.0 (GNU GPLv3).
2. A morphologically consistent Russian surrogate dictionary generator (`mode="surrogate"`) preserving gender, name structure, grammatical case, and valid official checksums (INN, OGRN, SNILS, Luhn).
3. An open, zero-PII synthetic 240-document Russian benchmark (`research/benchmark_152fz.py`) with bootstrap confidence intervals, hard regulatory negatives, and adversarial leakage vectors.

---

## 2. Background & Related Work

### 2.1 Regulatory Framework: 152-FZ, RKN Order No. 140, and GDPR

Under **Art. 3(1) and 3(9) of Federal Law 152-FZ**, personal data encompasses any information relating to a directly or indirectly identifiable natural person, and *anonymization* (*обезличивание*) is defined as actions making it impossible to determine data ownership *without additional information*. Crucially, unlike irreversible anonymization under **GDPR Recital 26**, reversible de-identification with a retained key corresponds to **GDPR Art. 4(5) pseudonymization** and remains legally classified as *personal data obtained via anonymization* in Russian law.

**RKN Order No. 140 (19 June 2025, effective 1 September 2025)** codifies both procedural requirements (Appendix 1) and permissible technical methods (Appendix 2):
- **Identifier Method (Appendix 2, §§ 2–3):** replacing identifying attributes with codes/designations (`[PER_1]`, `[ORG_1]`) while generating a correspondence key stored **separately** from the anonymized dataset and **never disclosed to third parties**.
- **Semantic/Composition Modification (Appendix 2, §§ 4–9):** removing, distorting (e.g., scaling quantitative attributes, § 8), or replacing attributes with **random values unrelated to the data subject** (§ 9(3)).
- **Mandatory Controls (Appendix 1, § 1):** prior scope definition (§ 1(2)), sufficiency assessment (§ 1(3)), strict storage separation (§ 1(6)), and **operation accounting/audit logging** (§ 1(7)).

Under **KoAP RF Art. 13.11** (as amended through 3 November 2026), unlawful transfer of PII carries fines of 3–5M RUB (Part 12, 1k–10k subjects), 10–15M RUB (Part 14, >100k subjects; Part 16, special categories), and **1–3% of annual revenue (25M–500M RUB)** for repeat violations (Part 18).

### 2.2 Technical Related Work

Text anonymization in NLP has been systematized by Lison et al. (2021) and benchmarked in English via the Text Anonymization Benchmark (TAB; Pilán et al., 2022), which highlights the gap between entity-level F1 and re-identification risk. Industrial SDKs such as **Microsoft Presidio** provide extensible regex + NER pipelines primarily tuned for English/Western identifiers. For Russian NLP, **Natasha** (Kukushkin, 2020) offers fast CPU-only `PER/ORG/LOC` NER, while **pymorphy3** (extending Korobov, 2015) provides full Russian morphological inflection. However, off-the-shelf Russian NER suffers from high false-positive rates on legal/engineering standards (`СП`, `ГОСТ`, `ПП РФ`, `ФСТЭК`) and imperative prompt verbs (`Подготовь`, `Оцени`), and lacks built-in RKN-140 vault isolation and audit primitives.

---

## 3. Methodology & Experimental Setup

### 3.1 System Architecture (`deperz` v0.2.0)

`deperz` operates as a three-layer deterministic-priority pipeline (`resolve_overlaps` favors higher-priority spans and longer matches):
1. **Structural Layer (Priority 60–100):** regex + deterministic checksum validators covering 14 types: `EMAIL` (including Cyrillic-to-Latin homoglyph shadow normalization), `PHONE` (with numeric-range guards such as `10000-30000 ms`), `INN` (10/12-digit modulo-11), `OGRN` (13/15-digit), `KPP`, `SNILS` (modulo-101), `CARD` (Luhn), `ACCOUNT` (20-digit), `PASSPORT`, `BIRTHDATE` (contextual markers only, avoiding contract dates), `PLATE` (Russian GOST `АВЕКМНОРСТУХ`), `ADDRESS` (structured Russian postal addresses), `IP`, and `MONEY`.
2. **Dictionary Layer (Priority 50):** known entities (`PER`, `ORG`, custom) compiled into Unicode-boundary regexes with `pymorphy3` full-lexeme declension (`decline=True`), legal-form stripping for `ORG`, and automatic partial/initial name variants for `PER` (`И. С. Петров`, `Петров И. С.`, `match_partials=True`).
3. **NER Layer (Priority 10, optional `use_ner=True`):** Natasha `NewsNERTagger` wrapped with a three-stage post-filter: (a) regulatory citation safe-zones (`СП`, `ГОСТ`, `ФЗ`, `ПП РФ`, `Приказ ... № ...`), (b) single-token regulatory/engineering abbreviation denylist (`ФСТЭК`, `РКН`, `МЧС`, `ЕГРЮЛ`, `ПБ`, …), and (c) clause-initial imperative verb stoplist (`Подготовь`, `Оцени`, `Сравни`, …).

Two statutory replacement modes map directly to RKN Order No. 140:
- `mode="id"` (`rkn140_app2_p2_identifiers`): assigns collision-free tokens (`[PER_1]`), reserving any pre-existing token-like literals in the input text.
- `mode="surrogate"` (`rkn140_app2_p9_3_semantic_surrogates`): generates realistic Russian surrogates (gender- and case-matched `PER`, legal-form-matched `ORG`, RFC 2606 `EMAIL`, RFC 5737 `IP`, checksum-valid synthetic `INN`/`OGRN`/`SNILS`/`CARD`, scaled `MONEY`), with priority override via `custom_replacements`.

Compliance primitives (`deperz/compliance.py`):
- **`Vault`**: stores `mapping`, `entity_types`, `method`, `vault_id`, `created_at`, and `ttl_seconds`; enforces `VaultExpiredError` on expiration; supports stdlib-only Encrypt-then-MAC (`PBKDF2-HMAC-SHA256` 200k iterations + SHA-256 keystream + `HMAC-SHA256`).
- **`AuditLog`**: writes append-only JSONL `AuditRecord` entries containing `event_id`, `timestamp_utc`, `operation`, `policy_id`, `rkn140_method`, `vault_id`, `input_sha256`, `output_sha256`, and `entity_counts` — strictly zero raw PII.

### 3.2 Benchmark Corpus & Evaluation Protocol

We construct a fully open, deterministic synthetic corpus (`research/benchmark_152fz.py`, `seed=20261216`) of **240 Russian business documents** containing **1,320 gold PII entities** across 6 genres (40 documents each):
1. `contract` — supply agreements (`ORG`, `INN-10`, `KPP`, `OGRN-13`, `ACCOUNT`, `PER`, `MONEY`, `PHONE`, `EMAIL`).
2. `hr_onboarding` — employee forms (`PER`, `BIRTHDATE`, `PASSPORT`, `SNILS`, `INN-12`, `ADDRESS`, `CARD`, `PHONE`).
3. `business_email` — inflected business correspondence (`PER` in dative, `ORG`, `EMAIL`, `PHONE`, `MONEY`, `IP`).
4. `support_ticket` — customer tickets (`PER`, `ADDRESS`, `PLATE`, `PHONE`, `EMAIL`).
5. `legal_hard_negatives` — 40 PII-free legal/technical prompts citing `СП 1.13130.2020`, `152-ФЗ`, `Приказ РКН № 140`, `Приказ МЧС № 533`, `ФСТЭК`, `КоАП РФ`, `ГОСТ Р 50577`, and numeric ranges.
6. `adversarial` — 40 documents combining Cyrillic email homoglyphs (`\u0430` in domain), pre-existing `[PER_1]` literals, inflected initialed names (`И. С. Петровым`), and birthdates (`г.р.`).

To simulate realistic corporate deployment, the known-entity dictionary contains exactly **50%** of persons (5/10) and organizations (4/8); the remaining 50% are unseen and must be caught by NER.

### 3.3 Metrics

- **Entity Precision ($P$), Recall ($R$), $F_1$:** computed across all 1,320 gold entities.
- **Document-Level Zero-Leak Rate ($\text{ZLR}$):** fraction of PII-bearing documents ($N = 200$) with **zero** leaked gold entities, reported with 95% bootstrap confidence intervals ($B = 1{,}000$).
- **Hard-Negative Specificity ($\text{HN-Spec}$):** fraction of PII-free legal/technical documents ($N = 40$) returning an empty `Vault`.
- **Round-Trip Fidelity:** fraction of all 240 documents satisfying `detokenize(tokenize(t)) == t`.
- **Compliance Invariants:** surrogate checksum validity rate, raw PII count in `AuditLog`, and raw PII count in encrypted `Vault` blobs.

---

## 4. Results & Error Analysis

### 4.1 Detector Ablation Study (RQ2)

| Configuration | Entity P | Entity R | Entity F1 | Doc ZLR (95% CI) | HN-Spec | Median Latency |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `A1`: Structural only | 1.0000 | 0.7576 | 0.8621 | **0.0000** `[0.00, 0.00]` | 1.0000 | 0.21 ms |
| `A2`: Structural + Dict (exact) | 1.0000 | 0.8485 | 0.9180 | **0.1500** `[0.10, 0.20]` | 1.0000 | 0.26 ms |
| `A3`: Structural + Dict (morph + partials) | 1.0000 | 0.9091 | 0.9524 | **0.5000** `[0.43, 0.57]` | 1.0000 | 0.34 ms |
| `A4*`: Structural + NER (pre-hardening) | 0.9851 | 1.0000 | 0.9925 | **1.0000** `[1.00, 1.00]` | **0.6250** | 4.83 ms |
| `A4`: Structural + NER (hardened) | 1.0000 | 1.0000 | 1.0000 | **1.0000** `[1.00, 1.00]` | **1.0000** | 4.13 ms |
| `A5`: Full Hybrid (hardened) | **1.0000** | **1.0000** | **1.0000** | **1.0000** `[1.00, 1.00]` | **1.0000** | **4.30 ms** |

**Key findings:**
1. **The F1 vs. ZLR Illusion:** `A1` achieves an apparently respectable `F1 = 0.8621`, yet leaks at least one PII entity in **100% of documents** (`ZLR = 0.0000`). Under 152-FZ / KoAP Art. 13.11, `A1` fails completely.
2. **Impact of Russian Morphology:** Adding an exact dictionary (`A2`) raises entity recall to `0.8485`, but `ZLR` reaches only `0.1500` because inflected names (`Ивану Сергеевичу Петрову`) and initialed forms (`И. С. Петровым`) bypass exact matching. Enabling `pymorphy3` declension and partial forms (`A3`) lifts `ZLR` by **+35.0 percentage points** to `0.5000` (matching the exact 50% dictionary coverage) at `0.34 ms` median latency.
3. **NER Hard-Negative Taxonomy:** Before post-filter hardening (`A4*`), Natasha NER achieved `ZLR = 1.0000` but corrupted **37.5% of legal/technical prompts** (`HN-Spec = 0.6250`). Error inspection revealed two systematic classes:
   - *Clause-initial imperative verbs after brackets/colons:* `[Запрос 5] Подготовь...` → `PER`, `[Запрос 7] Оцени...` → `PER` (because `_is_sentence_start` previously checked only `.!?\n`).
   - *Unlisted regulatory/domain acronyms:* `ФСТЭК` → `ORG`, `ПБ` → `ORG`.
   Extending the boundary check and regulatory denylist lifted `HN-Spec` from `0.6250` to `1.0000` with zero recall loss.

### 4.2 Statutory RKN-140 Modes Comparison (RQ3)

| Metric (N = 240 docs, Full Hybrid `A5`) | `mode="id"` (§§ 2–3) | `mode="surrogate"` (§ 9(3)) |
| --- | ---: | ---: |
| Statutory RKN-140 Method ID | `rkn140_app2_p2_identifiers` | `rkn140_app2_p9_3_semantic_surrogates` |
| Exact Round-Trip Fidelity | **1.0000** (240/240) | **1.0000** (240/240) |
| Surrogate Checksum Validity (INN/OGRN/SNILS/Card) | N/A | **1.0000** (200/200) |
| Raw PII Leaks in `AuditLog` (JSONL) | **0** | **0** |
| Raw PII Leaks in Encrypted `Vault` | **0** | **0** |
| Round-Trip Latency p50 / p95 | 5.12 ms / 7.80 ms | 5.61 ms / 8.40 ms |
| Median Vault Size | 560 bytes | 620 bytes |

Replacing abstract tokens with morphologically consistent, checksum-valid Russian surrogates adds only **+0.49 ms** median latency while preserving 100% exact reversibility and 100% checksum compliance.

### 4.3 Live LLM Downstream Utility (`deepseek-flash`, 60 API Calls)

We evaluated `deepseek-flash` (`temperature=0.0`, `max_tokens=2048`) across `raw` (unredacted oracle), `mode="id"`, and `mode="surrogate"` (`research/benchmark_llm_utility.py`) on (1) structured JSON extraction (10 contracts × 5 fields = 50 fields per condition) and (2) Russian business reply generation (5 male + 5 female senders):

| Downstream Metric (`deepseek-flash`) | `raw` (oracle) | `mode="id"` | `mode="surrogate"` |
| --- | ---: | ---: | ---: |
| Extraction: Field Recovery (50 fields) | 1.0000 | 1.0000 | 1.0000 |
| Extraction: Exact Document Match (10 docs) | 1.0000 | 1.0000 | 1.0000 |
| Reply: Sender Name Preserved (10 docs) | 1.0000 | 1.0000 | 1.0000 |
| Reply: Russian Gender Agreement (5M / 5F) | 1.0000 | **0.5000** | **1.0000** |
| Reply: Zero Restored Artifacts | 1.0000 | 1.0000 | 1.0000 |

Both modes incur **zero utility loss** on structured extraction (`1.0000`). On Russian generation, `mode="id"` collapses to chance-level gender agreement (`0.5000`, defaulting to masculine *«Уважаемый [PER_1]»* on all 5 female senders), whereas `mode="surrogate"` preserves gender and matches the unredacted oracle (`1.0000`).

---

## 5. Discussion & Threats to Validity

1. **External Validity (Synthetic vs. Wild Corpora):** Achieving `1.0000` on our 240-document synthetic benchmark demonstrates architectural correctness, **not** an absolute zero-leak guarantee on arbitrary real-world text. In our separate adversarial stress audit (`research/R4_adversarial_findings.md`, 36 crafted vectors), three vectors remain deliberately open: letter-spaced names (`и в а н  п е т р о в`), dot-delimited phone numbers (`8.916.000.11.22`, excluded to avoid corrupting clause numbers like `п. 4.2.1`), and mixed-script inside Cyrillic words.
2. **Construct Validity (Quasi-Identifiers):** Under Art. 3(1) of 152-FZ, an individual may remain *indirectly identifiable* via rare combinations of non-PII attributes (e.g., *«CFO of the only aluminum plant in city X appointed on date Y»*). Local entity-level gateways eliminate direct identifiers; residual contextual re-identification requires organizational review or generalization (RKN Order No. 140, Appendix 2, § 12).
3. **LLM Downstream Utility:** While prior experiments (`research/R1_findings.md`, 84 GLM-4.6 responses across 7 token formats; `research/R2_findings.md`, morphological restore) quantified token survival and prepositional declension, a large-scale multi-LLM downstream task utility benchmark comparing `mode="id"` vs. `mode="surrogate"` across frontier models (GPT, Claude, Gemini, Qwen) is left for future work.
4. **Legal Scope:** Technical de-identification with an isolated `Vault` and PII-free `AuditLog` fulfills the technical layer of RKN Order No. 140 and prevents raw PII from leaving the operator's perimeter, but does not replace mandatory organizational controls (internal operator acts under Appendix 1, § 2, or primary collection localization in Russia under Art. 18(5) of 152-FZ).

---

## 6. Conclusion & Reproducibility

We demonstrated that bridging Russian personal data regulation (152-FZ, RKN Order No. 140) and LLM engineering requires shifting from entity-level F1 to **Document-Level Zero-Leak Rate**, **Hard-Negative Specificity**, and **verifiable compliance invariants** (key isolation, TTL, PII-free auditing). `deperz` v0.2.0 implements both statutory RKN-140 reversible methods under GNU GPLv3, adding under `0.5 ms` overhead for morphologically consistent, checksum-valid surrogate dictionaries over plain identifier tokens.

**Reproducibility:** All tests (89 unit, CLI, compliance, and Hypothesis property tests) and benchmark tables are reproducible offline from the public repository with zero real PII:

```bash
git clone https://github.com/maxyotka/deperz.git
cd deperz
pip install -e ".[all]" pytest hypothesis
python -m pytest -q
python research/benchmark_152fz.py --verify
```

---

## References

1. Russian Federation. *Federal Law No. 152-FZ of 27 July 2006 "On Personal Data"* (as amended through 26 July 2026, incl. 23-FZ of 28 February 2025). Official Portal `actual.pravo.gov.ru`.
2. Roskomnadzor. *Order No. 140 of 19 June 2025 "On Approval of Requirements for Anonymization of Personal Data and Methods of Anonymization of Personal Data"* (effective 1 September 2025; supersedes Order No. 996 of 2013). `eoNumber=0001202508010002`.
3. Russian Federation. *Code of Administrative Offenses (KoAP RF), Article 13.11* (as amended through 3 November 2026, incl. 420-FZ of 30 November 2024). Official Portal `actual.pravo.gov.ru`.
4. European Parliament and Council. *Regulation (EU) 2016/679 (GDPR)*, Art. 4(5), Recital 26, Art. 25, 32. 2016.
5. Lison, P., Pilán, I., Sánchez, D., Batet, M., & Øvrelid, L. *Anonymisation Models for Text Data: State of the Art, Challenges and Future Directions*. ACL 2021, pp. 4188–4203. DOI: `10.18653/v1/2021.acl-long.323`.
6. Pilán, I., Lison, P., Øvrelid, L., Papadopoulou, A., Sánchez, D., & Batet, M. *The Text Anonymization Benchmark (TAB)*. Computational Linguistics, 48(4):1053–1101, 2022. DOI: `10.1162/coli_a_00458`.
7. Microsoft. *Presidio: Context-Aware Data Protection and De-Identification SDK*. `github.com/microsoft/presidio`.
8. Kukushkin, A. *Natasha: A Library for Russian Natural Language Processing*. 2020. `github.com/natasha/natasha`.
9. Korobov, M. *Morphological Analyzer and Generator for Russian and Ukrainian Languages*. AIST 2015, pp. 320–332. DOI: `10.1007/978-3-319-26123-2_31`.
