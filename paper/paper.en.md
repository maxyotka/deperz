# Reversible Text De-Identification for Cross-Border LLM Workflows under Russian Federal Law 152-FZ and RKN Order No. 140

**Author:** Maxim Gundyrev (`Independent Researcher, Gundyrev Labs`, `ma@gundyrev.com`)  
**ORCID:** `0009-0001-1711-5395`  
**Date:** December 16, 2026 (Expanded Edition v1.3, December 17, 2026: Zero-Shot Held-Out, External Baselines, 240 Live LLM Calls)  
**Software Version:** `deperz v0.3.0` (GNU GPLv3) · Report ID: `GL-TR-2026-01`  
**DOI:** `10.5281/zenodo.25318412` (all versions: `10.5281/zenodo.25318411`)  
**Code & Benchmarks:** <https://github.com/maxyotka/deperz>  
**Web Editions:** [English](https://labs.gundyrev.com/deperz.en.html) · [Русский](https://labs.gundyrev.com/deperz.html) · [Peer Review Log](REVIEW_LOG.md)

---

## Abstract

Sending Russian business documents to foreign LLM APIs triggers Russian Federal Law No. 152-FZ (Art. 12 cross-border transfer, Art. 18(5) domestic primary storage) and Code of Administrative Offenses (KoAP RF) Art. 13.11 (RUB 3–15M fines for mass leaks of ≥1,000 subjects or ≥10,000 identifiers under Parts 12–14; repeat-leak turnover fines of 1–3% revenue, RUB 20–500M under Part 15 for general PII). Standard entity-level F1 masks document-level leakage: at F1 = 0.9524, half of outgoing documents still leak at least one direct identifier, breaching the 1,000-subject mass-leak threshold in ~6.7 working days at 200 documents/day.

We present and evaluate `deperz v0.3.0` (GNU GPLv3), an open-source domestic gateway implementing a three-layer pipeline (14 checksum-validated structural detectors, `pymorphy3` morphological dictionary, hardened Natasha NER) and both lawful modes of Roskomnadzor Order No. 140 of 19.06.2025 — identifier substitution (`mode="id"`, Annex 2, ¶¶ 2–3) and morphologically consistent surrogate dictionaries (`mode="surrogate"`, Annex 2, ¶ 9(3)) — backed by an isolated local mapping table (`Vault` — temporary encrypted "replacement → original" dictionary with TTL) and a PII-free `AuditLog`.

On the primary `Dev` benchmark (240 documents, 1,320 entities), the full hybrid `A5` achieves Document-Level Zero-Leak Rate `ZLR = 1.0000` (exact Clopper–Pearson 95% CI `[0.9817, 1.0000]`) and hard-negative specificity `HN-Spec = 1.0000` (`[0.9119, 1.0000]`) at 4.30 ms median latency. On an independent zero-shot `Held-Out` corpus (160 unseen documents, 696 entities, 0% dictionary overlap, 40 new regulatory/technical hard negatives, with zero tuning of `v0.3.0`), `deperz A5` maintains **`ZLR = 1.0000` (`120/120`, CI `[0.9697, 1.0000]`)**, decisively outperforming out-of-the-box Natasha (`0.0000`), naive regex (`0.0000`), and a DIY `Regex + Natasha` baseline (`0.2000`, `HN-Spec = 0.4000`). Simultaneously, the held-out set exposes the exact generalization limit of `v0.3.0`'s manual stop-lists: `HN-Spec` drops from `1.0000` to `0.4750` (`19/40`, `F1 = 0.9640`) across four concrete false-positive failure modes. In an expanded live evaluation on `deepseek-flash` (**240 API calls** across 3 tasks), both modes preserve `1.0000` accuracy on JSON extraction (`150/150` fields, `N=30`) and dual-party contract role analysis (`20/20`, zero role swaps), while in Russian business replies (`N=30`, 15M/15F), `mode="surrogate"` preserves grammatical gender agreement in `30/30` cases vs `14/30` for `mode="id"` (**exact paired McNemar $p = 3.1 \times 10^{-5}$**).

---

## 1. Introduction & Research Questions

Organizations operating in Russia use external LLM APIs for contract review, HR processing, and customer support. These documents mix checksum-protected identifiers (INN, KPP, OGRN, SNILS, passport, bank account) with inflected Russian personal names and counterparty titles.

Conventional text anonymization benchmarks evaluate entity-level Precision, Recall, and F1 [Lison et al., 2021; Pilán et al., 2022]. For legal compliance, this metric is deceptive: if a document contains $k$ entities and each is caught with recall $r$, the probability of leaking at least one identifier is $1 - r^k$. At $r = 0.90$ and $k = 6$, nearly half of outgoing documents leak ($46.9\%$). Conversely, unconstrained NER corrupts regulatory references (`FSTEC`, `SP 1.13130.2020`, `RKN Order No. 140`), degrading prompt utility.

Research questions:
- **RQ1 (Legal Invariants & KoAP Risk):** How do 152-FZ and Roskomnadzor Order No. 140 map to verifiable software invariants, how fast does incomplete masking breach the 1,000-subject threshold under KoAP Art. 13.11, and where do technical guarantees end?
- **RQ2 (Ablation, External Baselines & Zero-Shot Held-Out):** How do `deperz` and typical external/DIY baselines (raw Natasha, naive regex without checksums, DIY `Regex + Natasha`) perform on both the `Dev` corpus (`N=240`) and an independent zero-shot `Held-Out` corpus (`N=160`)?
- **RQ3 (Identifiers vs. Surrogates in Live LLMs):** How do `mode="id"` (`[PER_1]`) and `mode="surrogate"` compare in latency, `Vault` size, and downstream quality on `deepseek-flash` (240 live calls across JSON extraction, Russian business replies, and dual-party contracts)?

### Contributions
1. **A 152-FZ / RKN Order No. 140 Compliance Matrix** and a quantitative KoAP Art. 13.11 (Parts 12–15) risk accumulation model linking document-level `ZLR` to time-to-breach of the 1,000-subject mass-leak threshold.
2. **A two-stage reproducible evaluation** (`Dev N=240` + independent zero-shot `Held-Out N=160` with 0% dictionary overlap and 40 new hard negatives) against external/naive baselines, with a root-cause breakdown of `v0.3.0`'s real false positives.
3. **A statistically powered live LLM evaluation on `deepseek-flash` (240 API calls)** across three applied tasks, proving the advantage of `mode="surrogate"` for Russian gender agreement ($30/30$ vs $14/30$, exact McNemar $p = 3.1 \times 10^{-5}$) with zero degradation on JSON extraction and dual-party contract roles.

---

## 2. Legal Context, Compliance Matrix & Threat Model

### 2.1 Why a Domestic Reversible Gateway Solves the Practical 152-FZ Barrier

Our central engineering-legal thesis is that **a domestic reversible gateway inside Russia solves the practical 152-FZ barrier for using foreign LLMs** when four verifiable invariants hold:
1. **Domestic primary storage (152-FZ Art. 18(5), strengthened by 23-FZ of 28.02.2025):** raw documents and the local mapping table (`Vault` — temporary "replacement → original" dictionary) are created, held, and expired strictly on the operator's Russian infrastructure.
2. **Lawful transformation under Roskomnadzor Order No. 140** (19.06.2025, Ministry of Justice Reg. No. 83110, effective 01.09.2025): outbound prompts use either identifier substitution (`mode="id"`, Annex 2, ¶¶ 2–3) or unrelated same-category surrogates (`mode="surrogate"`, Annex 2, ¶ 9(3)).
3. **Recipient-side non-identifiability (152-FZ Art. 3(1) & 3(9); analogous to GDPR Recital 26):** the foreign LLM provider receives zero direct identifiers and has no access to the isolated `Vault`, making subject identification impossible on the recipient side.
4. **Key separation & PII-free audit (RKN Order No. 140, Annex 1, § 1 ¶¶ 6–7):** `Vault` is separated from outbound traffic, while `AuditLog` records only SHA-256 input hashes, entity counts, and method codes (`raw_pii_in_log = 0`).

*Compliance caveat:* under a strict conservative reading of 152-FZ Art. 3(9), the operator retains "additional information" (`Vault`) during the session lifecycle. High-risk organizations should codify gateway operation in an internal policy and, where conservative legal counsel advises, file an Art. 12 cross-border notification.

### 2.2 Compliance Matrix: Legal Norm → `deperz` Mechanism → Verification → Boundary

| Legal Norm | Requirement | `deperz v0.3.0` Mechanism | Automated Check | Operator Boundary |
| --- | --- | --- | --- | --- |
| **152-FZ, Art. 18(5)** | Primary collection & storage of PII in Russia | Gateway & `Vault` run locally inside Russia; external API sees only anonymized text | `ZLR = 1.0000` (verifies outbound non-leakage) | Operator infrastructure invariant: hosting in a Russian DC / on-prem |
| **152-FZ, Art. 3(1), 3(9), Art. 12** | Recipient cannot identify subjects | 16 direct PII classes replaced pre-egress; `Vault` never leaves perimeter | Per-entity absence check on outbound prompts | Internal anonymization policy; quasi-identifier review; Art. 12 filing if required by risk profile |
| **RKN No. 140, Annex 1 § 1 ¶ 6** | Separate storage of anonymized data and mapping key | Isolated `Vault` with TTL (`VaultExpiredError`) & encrypted serialization | `Vault` TTL unit tests + `0` raw PII in ciphertext | External KMS / certified SKZI (FSB No. 378 / FSTEC No. 21) for attested ISPDn |
| **RKN No. 140, Annex 1 § 1 ¶ 7** | Logging of anonymization operations | `AuditLog` (JSONL): timestamp, SHA-256 hash, type counts, method code | `raw_pii_in_log = 0` across all 240 runs | Log retention & access-control policy |
| **RKN No. 140, Annex 2 ¶¶ 2–3, 9(3)** | Approved anonymization methods | `mode="id"` (`rkn140_app2_p2_identifiers`) & `mode="surrogate"` (`rkn140_app2_p9_3_semantic_surrogates`) | Exact round-trip `240/240`; surrogate checksums `200/200` | Mode selection per workflow |
| **KoAP RF, Art. 13.11 Parts 12–15** | Prevent mass leaks (≥1,000 subjects; RUB 20–500M repeat turnover fine) | Three-layer detection (checksums + morphology + NER) | Document-level `ZLR` on Dev & Held-Out | Continuous drift monitoring on new document genres |

### 2.3 Quantitative Threshold Model under KoAP RF Art. 13.11 (Parts 12–15)

Under **KoAP RF Art. 13.11** (ed. 03.11.2026, incl. 420-FZ of 30.11.2024), Parts 12–14 impose **RUB 3–15M** fines for unlawful transfer of **≥1,000 subjects** (or ≥10,000 identifiers), while **Part 15** imposes turnover fines of 1–3% revenue (**RUB 20–500M**) for repeat leaks of general PII. Crucially, special-category PII (Part 16, RUB 10–15M) and biometric PII (Part 17, RUB 15–20M) have **no 1,000-subject floor** — a single leaked record suffices, and `deperz` does not detect free-text special-category attributes (e.g., medical diagnoses in HR notes). The table below provides a **worst-case bound** for general PII assuming 0% cross-document subject deduplication, exposure of all $1.5$ natural-person subjects per leaking document, and regulator aggregation into a single incident (`research/benchmark_heldout_and_baselines.py`):

| Document `ZLR` | Leaking Doc Rate (`1 - ZLR`) | Expected Docs to 1,000 Subjects | Working Days @ 50 docs/day | Working Days @ 200 docs/day |
| ---: | ---: | ---: | ---: | ---: |
| `0.50` (`A3`, F1 = 0.95) | 50.0% | **1,334** | 26.7 days (~1.2 mo) | **6.7 days** |
| `0.90` | 10.0% | 6,667 | 133.3 days (~6 mo) | 33.3 days |
| `0.95` | 5.0% | 13,334 | 266.7 days (~1 yr) | 66.7 days |
| `0.98` | 2.0% | 33,334 | 666.7 days | 166.7 days |
| `0.99` | 1.0% | 66,667 | 1,333.3 days | 333.3 days |
| `0.995` | 0.5% | 133,334 | 2,666.7 days | 666.7 days |

An entity F1 of `0.9524` (`ZLR = 0.50`) breaches the 1,000-subject statutory threshold in under two working weeks at 200 documents/day.

### 2.4 Threat Model & Related Work

- **In scope:** passive external LLM providers and API request logs — preventing egress of 16 direct PII classes into outbound prompts and local `AuditLog`.
- **Out of scope:** (1) *indirect prompt injections* in untrusted inputs, which can not only corrupt tags but also turn `detokenize()` into a PII-expansion oracle in automated replies; (2) *cross-document linkability* when reusing a `Vault` across sessions; (3) *quasi-identifiers* (rare role + project + date combinations without names); (4) *RAM compromise & certified SKZI* (built-in `PBKDF2-HMAC-SHA256` + SHA-256 keystream + Encrypt-then-MAC provides dependency-free local isolation, not FSB Order No. 378 certification).
- **Related work:** Lison et al. (2021) and TAB (Pilán et al., 2022) demonstrated that NER misses contextual identifiers and entity-F1 understates disclosure risk. Microsoft Presidio (2024) targets English workflows and lacks Russian checksum validators (INN 10/12, OGRN, SNILS), Cyrillic homoglyph normalization, `pymorphy3`-inflected surrogates, and RKN Order No. 140 primitives.

---

## 3. Methodology & Experimental Setup

### 3.1 Architecture (`deperz v0.3.0`)
1. **Layer 1 — Structural detectors (14 classes):** INN (10/12-digit checksum), KPP, OGRN (13/15-digit mod 11/13), SNILS (mod 101), Russian passport, 20-digit bank account, Luhn payment cards, phones, emails (with Cyrillic homoglyph normalization), IPv4, license plates, DOB, postal addresses, monetary amounts.
2. **Layer 2 — Morphological dictionary:** `pymorphy3` case inflection for known `PER`/`ORG` plus partial initial forms (`И. С. Петровым`).
3. **Layer 3 — Hardened Natasha NER:** `pkg_resources` shim for `setuptools>=81`, regulatory stop-list (`ФСТЭК`, `СП`, `ГОСТ`, `РКН`, `ПБ`), and sentence-initial imperative filter.
4. **Compliance layer:** `mode="id"`, `mode="surrogate"` (gender/case-consistent via `pymorphy3`, checksum-valid synthetic IDs, RFC 2606/5737 domains/IPs), TTL-enforced `Vault`, and `AuditLog`.

### 3.2 Datasets, Baselines & Live LLM Protocol
1. **`Dev` Corpus (`research/benchmark_152fz.py`, `seed=20261216`):** 240 synthetic documents (1,320 entities, 0 real PII) across 6 genres (40 each). Known dictionary covers 50% of the pool (5/10 persons, 4/8 orgs).
2. **Independent Zero-Shot `Held-Out` Corpus (`research/benchmark_heldout_and_baselines.py`, `seed=20261217`):** 160 completely unseen documents (696 entities, 0 real PII) — 30 new persons (including hyphenated `Смирнов-Сокольский`, indeclinable `Шевченко`/`Коваленко`, short `Ким`), 20 new companies, **0% dictionary overlap** with `Dev`, 5 genres × 24 PII docs (120) + **40 brand-new regulatory/technical hard negatives** (including 10/11-digit order/ticket IDs failing INN/SNILS checksums and unseen agencies: `ФНС России`, `ЦБ РФ`, `Минфин`, `Роспотребнадзор`). `deperz v0.3.0` was evaluated strictly zero-shot with zero rule edits.
3. **External & Naive Baselines:** `B1` raw `Natasha` (`NewsNERTagger` out-of-the-box); `B2` naive regex without checksums; `B3` DIY `Naive Regex + Raw Natasha`.
4. **Live LLM Benchmark (`research/benchmark_llm_utility.py`, `deepseek-flash`, `temperature=0.0`, 240 API calls):** `raw` vs `mode="id"` vs `mode="surrogate"` on: (1) JSON extraction (`N=30`, 150 fields/mode); (2) Russian business replies (`N=30`, 15M/15F, exact paired McNemar test); (3) dual-party contract analysis (`N=20`, Client + Contractor + amount + penalty, verifying zero role swaps).

All proportions report **exact Clopper–Pearson 95% confidence intervals**.

---

## 4. Results & Error Analysis

### 4.1 Detector Ablation on `Dev` (`N=240`)

| Configuration | Precision | Recall | F1 | Doc ZLR (95% CI) | HN-Spec (95% CI) | p50 ms |
| --- | ---: | ---: | ---: | --- | --- | ---: |
| A1: structural only | 1.0000 | 0.7576 | 0.8621 | 0.0000 `[0.0000, 0.0183]` | 1.0000 `[0.9119, 1.0000]` | 0.21 |
| A2: structural + exact dict | 1.0000 | 0.8485 | 0.9180 | 0.1500 `[0.1036, 0.2072]` | 1.0000 `[0.9119, 1.0000]` | 0.26 |
| A3: structural + morph dict + initials | 1.0000 | 0.9091 | 0.9524 | 0.5000 `[0.4287, 0.5713]` | 1.0000 `[0.9119, 1.0000]` | 0.34 |
| A4*: structural + NER (pre-hardening, hist.)† | 0.9851 | 1.0000 | 0.9925 | 1.0000 `[0.9817, 1.0000]` | 0.6250 `[0.4580, 0.7727]` | 4.83 |
| A4: structural + hardened NER | 1.0000 | 1.0000 | 1.0000 | 1.0000 `[0.9817, 1.0000]` | 1.0000 `[0.9119, 1.0000]` | 4.13 |
| **A5: full hybrid (recommended)** | **1.0000** | **1.0000** | **1.0000** | **1.0000 `[0.9817, 1.0000]`** | **1.0000 `[0.9119, 1.0000]`** | **4.30** |

*†Note:* `A4*` is the historical pre-hardening measurement; `benchmark_152fz.py --verify` reproduces `A1–A5`.

### 4.2 Zero-Shot `Held-Out` (`N=160`) & External Baselines

| System | Precision | Recall | F1 | Doc ZLR (`k/120`, 95% CI) | HN-Spec (`k/40`, 95% CI) | p50 ms |
| --- | ---: | ---: | ---: | --- | --- | ---: |
| B1: Raw Natasha NER (out-of-the-box) | 0.7934 | 0.2759 | 0.4094 | 0.0000 (`0/120`, `[0.0000, 0.0303]`) | 0.5000 (`20/40`, `[0.3380, 0.6620]`) | 7.07 |
| B2: Naive Regex (no checksums) | 0.9767 | 0.4828 | 0.6462 | 0.0000 (`0/120`, `[0.0000, 0.0303]`) | 0.8500 (`34/40`, `[0.7016, 0.9429]`) | 0.07 |
| B3: Naive Regex + Raw Natasha (DIY) | 0.9010 | 0.7586 | 0.8237 | 0.2000 (`24/120`, `[0.1325, 0.2828]`) | 0.4000 (`16/40`, `[0.2486, 0.5667]`) | 7.46 |
| A3: deperz no NER (0% dict overlap) | 0.9844 | 0.7241 | 0.8344 | 0.0000 (`0/120`, `[0.0000, 0.0303]`) | 0.8500 (`34/40`, `[0.7016, 0.9429]`) | 0.91 |
| A4: deperz structural + hardened NER | 0.9305 | **1.0000** | 0.9640 | **1.0000** (`120/120`, `[0.9697, 1.0000]`) | 0.4750 (`19/40`, `[0.3151, 0.6387]`) | 8.26 |
| **A5: deperz full hybrid** | **0.9305** | **1.0000** | **0.9640** | **1.0000** (`120/120`, `[0.9697, 1.0000]`) | **0.4750** (`19/40`, `[0.3151, 0.6387]`) | **7.38** |

**Key findings from zero-shot Held-Out:**
1. **Zero-leak protection generalizes (`ZLR = 1.0000`):** across 120 unseen documents with 0% dictionary overlap, hyphenated/indeclinable surnames, and Cyrillic homoglyphs, `deperz A5` caught all `696/696` entities, whereas DIY `B3` leaked PII in 80% of documents (`ZLR = 0.2000`).
2. **Root-cause error analysis (`52 FP`, `HN-Spec` drops `1.0000 → 0.4750`):** the held-out set cleanly exposes `v0.3.0`'s stop-list overfitting across exactly four failure modes:
   - *Unseen public agencies* (`Правительства`, `Роспотребнадзора`, `ФНС`, `Минфина`, `ЦБ`, `КС`);
   - *Unseen sentence-initial imperatives* (`Сформируй` → `PER`, `Укажи` → `PER`, `Оформи дефектную ведомость` → `ORG`);
   - *Bare 10–11-digit technical IDs* (`9999999991`, `12345678901`, `4400112233`, `88776655443`): INN/SNILS checksums rejected them, but the `PHONE` detector matched bare 10–11 digits without `+7`/`8` or phone context (also causing `HN-Spec = 0.8500` in `A3`);
   - *Pre-existing `[PER_1]` tokens* in 24 adversarial docs: Natasha tagged inner `PER_1` as `ORG`.

While these errors do not leak PII (`FN = 0`), they degrade prompt utility on regulatory prose: replacing `ФНС` or `ЦБ` with a fake company in `mode="surrogate"` silently alters prompt semantics, and tagging literal `[PER_1]` as `ORG` risks nested token collisions during `detokenize()`. These four classes define the exact `v0.4` roadmap.

### 4.3 RKN Order No. 140 Mode Comparison (Local Round-Trip, `N=240`)

| Metric | `mode="id"` (¶¶ 2–3) | `mode="surrogate"` (¶ 9(3)) |
| --- | --- | --- |
| RKN No. 140 method code | `rkn140_app2_p2_identifiers` | `rkn140_app2_p9_3_semantic_surrogates` |
| Exact round-trip recovery | 1.0000 (240/240) | 1.0000 (240/240) |
| Surrogate checksum validity | — | 1.0000 (200/200) |
| Raw PII in `AuditLog` / encrypted `Vault` | 0 / 0 | 0 / 0 |
| Round-trip latency p50 / p95 | 5.12 ms / 9.17 ms | 5.61 ms / 8.77 ms |
| Median `Vault` size | 542 B | 746 B (+204 B / +37.6%) |

### 4.4 Expanded Live LLM Utility Experiment (`deepseek-flash`, 240 API Calls)

| Task & Metric | `raw` (baseline) | `mode="id"` | `mode="surrogate"` |
| --- | ---: | ---: | ---: |
| **Task 1. JSON Extraction (`N=30`, 150 fields):** field accuracy | 1.0000 (150/150) | 1.0000 (150/150) | 1.0000 (150/150) |
| Task 1: exact document match (95% CI) | 1.0000 `[0.8843, 1.0000]` | 1.0000 `[0.8843, 1.0000]` | 1.0000 `[0.8843, 1.0000]` |
| Task 1: median API latency | 1548.7 ms | 1649.9 ms | 1590.7 ms |
| **Task 2. Business Reply (`N=30`, 15M/15F):** name preserved | 0.9667 (29/30) | 0.9667 (29/30) | **1.0000 (30/30)** |
| **Task 2: gender agreement (95% CI)** | **1.0000** (`30/30`, `[0.8843, 1.0000]`) | **0.4667** (`14/30`, `[0.2834, 0.6567]`) | **1.0000** (`30/30`, `[0.8843, 1.0000]`) |
| Task 2: zero restoration artifacts | 1.0000 (30/30) | 1.0000 (30/30) | 1.0000 (30/30) |
| **Task 3. Dual-Party Contract (`N=20`):** zero role swaps (95% CI) | 1.0000 (`20/20`, `[0.8316, 1.0000]`) | 1.0000 (`20/20`, `[0.8316, 1.0000]`) | 1.0000 (`20/20`, `[0.8316, 1.0000]`) |
| Task 3: amount & penalty accuracy / zero artifacts | 1.0000 / 1.0000 | 1.0000 / 1.0000 | 1.0000 / 1.0000 |
| Task 3: median API latency | 1989.6 ms | 1624.7 ms | 2177.6 ms |

**Statistical test (Task 2):** across 30 paired letters (15 male, 15 female), `mode="surrogate"` beats `mode="id"` on **16 discordant pairs vs 0** (**exact two-sided paired McNemar $p = 3.1 \times 10^{-5}$, $p < 0.001$**). Opaque `[PER_1]` hides grammatical gender, causing `deepseek-flash` to default to masculine salutations on all female senders, while `mode="surrogate"` preserves natural Russian agreement in `30/30` cases without hurting JSON extraction (`150/150`) or dual-party contract role separation (`20/20`).

---

## 5. Threats to Validity

1. **Confirmed Dev stop-list overfitting:** `Held-Out` directly quantified the drop in `HN-Spec` (`1.0000 → 0.4750`) on unseen regulatory texts while confirming `ZLR = 1.0000`.
2. **Synthetic corpora & obfuscation:** both corpora (400 docs total) are synthetic (0 real PII). Separate stress tests (`R4`, 36 cases) still flag spaced-out names (`и в а н`) and dot-separated phones (`8.916.000.11.22`).
3. **Single LLM family & short inputs:** while expanded to 240 calls and 3 tasks, live tests used `deepseek-flash` on concise business excerpts; multi-family and long-document testing is slated for `v0.4`.
4. **Legal & cryptographic boundaries:** reversible anonymization remains subject to 152-FZ Art. 3(9)/Art. 12 compliance governance, and built-in `Vault` encryption does not replace FSB Order No. 378 certified SKZI.

---

## 6. Conclusions & Reproducibility

- **RQ1:** RKN Order No. 140 and 152-FZ Art. 18(5) map cleanly to `mode="id"`, `mode="surrogate"`, TTL-enforced `Vault`, and PII-free `AuditLog`; our KoAP Art. 13.11 model shows that `ZLR = 0.50` breaches the 1,000-subject mass-leak threshold in 1,334 documents (~6.7 working days at 200 docs/day).
- **RQ2:** on zero-shot `Held-Out` (`N=160`), `deperz A5` achieves `ZLR = 1.0000` (`120/120`) vs `0.0000` (raw Natasha) and `0.2000` (DIY `Regex + Natasha`), while exposing four concrete false-positive classes (`HN-Spec = 0.4750`) for `v0.4`.
- **RQ3:** across 240 live `deepseek-flash` calls, both modes preserve `1.0000` on JSON (`N=30`) and dual-party contracts (`N=20`), while `mode="surrogate"` significantly outperforms `mode="id"` on Russian gender agreement (`30/30` vs `14/30`, McNemar $p = 3.1 \times 10^{-5}$) for +204 B median `Vault` overhead.

**Reproduction (`https://github.com/maxyotka/deperz`):**
```bash
python -m pytest -q
python research/benchmark_152fz.py --verify
python research/benchmark_heldout_and_baselines.py
python research/benchmark_llm_utility.py --dry-run
```

---

## References

1. Russian Federation. *Federal Law No. 152-FZ "On Personal Data"* (ed. 26.07.2026, incl. 23-FZ of 28.02.2025). `actual.pravo.gov.ru`.
2. Roskomnadzor. *Order No. 140 of 19.06.2025 on Personal Data Anonymization Requirements and Methods* (Ministry of Justice Reg. No. 83110, effective 01.09.2025).
3. Russian Federation. *Code of Administrative Offenses (KoAP RF), Art. 13.11* (ed. 03.11.2026, incl. 420-FZ of 30.11.2024). `actual.pravo.gov.ru`.
4. European Parliament and Council. *Regulation (EU) 2016/679 (GDPR)*, Art. 4(5), Recital 26, Arts. 25, 32. OJ L 119, 2016.
5. P. Lison, I. Pilán, D. Sánchez, M. Batet, L. Øvrelid. *Anonymisation Models for Text Data: State of the Art, Challenges and Future Directions*. ACL 2021, pp. 4188–4203. DOI: `10.18653/v1/2021.acl-long.323`.
6. I. Pilán, P. Lison, L. Øvrelid, A. Papadopoulou, D. Sánchez, M. Batet. *The Text Anonymization Benchmark (TAB): A Dedicated Corpus and Evaluation Framework for Text Anonymization*. Computational Linguistics, 48(4):1053–1101, 2022. DOI: `10.1162/coli_a_00458`.
7. Microsoft. *Microsoft Presidio: Data Protection and De-Identification SDK*. 2024. `https://github.com/microsoft/presidio`.
8. A. Kukushkin. *Natasha: A Library for Russian Natural Language Processing*. 2020. `https://github.com/natasha/natasha`.
9. M. Korobov. *Morphological Analyzer and Generator for Russian and Ukrainian Languages*. AIST 2015, pp. 320–332. DOI: `10.1007/978-3-319-26123-2_31`.
