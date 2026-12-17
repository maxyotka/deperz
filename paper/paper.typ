#set document(
  title: "Reversible Text De-Identification for Cross-Border LLM Workflows under Russian Federal Law 152-FZ and RKN Order No. 140",
  author: "Maxim Gundyrev",
)
#set page(
  paper: "a4",
  margin: (x: 2.0cm, y: 2.0cm),
  numbering: "1",
)
#set text(
  font: ("New Computer Modern", "Georgia"),
  size: 9.8pt,
  lang: "en",
)
#set par(justify: true, leading: 0.60em)
#set heading(numbering: "1.1")
#show link: set text(fill: rgb("#1a4b8c"))

#align(center)[
  #text(size: 14.5pt, weight: "bold")[
    Reversible Text De-Identification for Cross-Border LLM Workflows under Russian Federal Law 152-FZ and RKN Order No. 140
  ]
  #v(0.7em)
  #text(size: 10.8pt, weight: "semibold")[Maxim Gundyrev] #text(size: 9pt, fill: luma(80))[(#link("https://orcid.org/0009-0001-1711-5395")[ORCID: 0009-0001-1711-5395])] \
  #text(size: 9.2pt, fill: luma(70))[
    Independent Researcher, Gundyrev Labs · `ma@gundyrev.com` · Report ID: `GL-TR-2026-01` (v1.3) \
    Software: `deperz v0.3.0` (GNU GPLv3) · Repository: #link("https://github.com/maxyotka/deperz")[github.com/maxyotka/deperz] \
    DOI: #link("https://doi.org/10.5281/zenodo.25318412")[10.5281/zenodo.25318412] (all versions: #link("https://doi.org/10.5281/zenodo.25318411")[10.5281/zenodo.25318411]) \
    Web Editions: #link("https://labs.gundyrev.com/deperz.en.html")[English] · #link("https://labs.gundyrev.com/deperz.html")[Russian] · December 17, 2026
  ]
]

#v(0.7em)
#rect(fill: luma(248), stroke: (left: 2pt + rgb("#1a4b8c")), inset: 9pt, width: 100%)[
  *Abstract.* Sending Russian business documents to foreign LLM APIs triggers Russian Federal Law No. 152-FZ (Art. 12 cross-border transfer; Art. 18(5) domestic primary storage) and Code of Administrative Offenses (KoAP RF) Art. 13.11 (RUB 3–15M fines for mass leaks of ≥1,000 subjects or ≥10,000 identifiers under Parts 12–14; repeat-leak turnover fines of 1–3% revenue, RUB 20–500M under Part 15 for general PII). Standard entity-level $F_1$ hides document-level leakage: at $F_1 = 0.9524$, half of outgoing documents still leak at least one direct identifier, breaching the 1,000-subject mass-leak threshold in ~6.7 working days at 200 documents/day (worst-case bound). We present and evaluate `deperz v0.3.0` (GNU GPLv3), an open-source domestic gateway implementing a three-layer pipeline (14 checksum-validated structural detectors, `pymorphy3` morphological dictionary, hardened Natasha NER) and both statutory modes of Roskomnadzor Order No. 140 of 19.06.2025 — identifier substitution (`mode="id"`, Annex 2, §§ 2–3) and morphologically consistent surrogate dictionaries (`mode="surrogate"`, Annex 2, § 9(3)) — backed by an isolated local mapping table (`Vault`, encrypted with TTL) and a PII-free `AuditLog`. On the primary `Dev` benchmark ($N=240$, 1,320 entities), the full hybrid `A5` reaches Document-Level Zero-Leak Rate $"ZLR" = 1.0000$ (exact Clopper–Pearson 95% CI $[0.9817, 1.0000]$) and hard-negative specificity $"HN-Spec" = 1.0000$ ($[0.9119, 1.0000]$) at $4.30" ms"$ median latency. On an independent zero-shot `Held-Out` corpus ($N=160$, 696 entities, 0% dictionary overlap, 40 unseen regulatory/technical hard negatives, zero tuning of `v0.3.0`), `deperz A5` maintains *$"ZLR" = 1.0000$ ($120/120$, CI $[0.9697, 1.0000]$)* vs. $0.0000$ for out-of-the-box Natasha, $0.0000$ for naive regex, and $0.2000$ for a DIY `Regex + Natasha` pipeline, while honestly exposing four concrete false-positive modes ($"HN-Spec" = 0.4750$, $19/40$, $F_1 = 0.9640$). In an expanded live evaluation on `deepseek-flash` (*240 API calls* across 3 tasks), both modes preserve $1.0000$ accuracy on JSON extraction ($150/150$ fields, $N=30$) and dual-party contract role analysis ($20/20$, zero role swaps), while in Russian business replies ($N=30$, 15M/15F), `mode="surrogate"` preserves grammatical gender agreement in $30/30$ cases vs. $14/30$ for `mode="id"` (*exact paired McNemar $p = 3.1 times 10^(-5)$*).
]

= Introduction & Research Questions

Organizations in Russia increasingly use foreign LLM APIs for contract review, HR triage, and customer correspondence. These texts combine checksum-protected identifiers (INN, KPP, OGRN, SNILS, passport, bank account) with inflected Russian personal names and company titles. Conventional text anonymization benchmarks report entity-level Precision, Recall, and $F_1$, which conceal document-level exposure: on a document with $k$ entities and per-entity recall $r$, the probability of leaking at least one identifier is $1 - r^k$. At $r = 0.90$ and $k = 6$, nearly half of outgoing documents leak ($46.9\%$).

We investigate three research questions:
- *RQ1 (Legal Invariants & KoAP Risk):* How do 152-FZ and RKN Order No. 140 map to testable software invariants, how fast does incomplete masking breach the 1,000-subject threshold under KoAP Art. 13.11, and where do technical guarantees stop?
- *RQ2 (Ablation, External Baselines & Zero-Shot Held-Out):* How do `deperz` and typical external/DIY baselines perform on both `Dev` ($N=240$) and an independent zero-shot `Held-Out` corpus ($N=160$)?
- *RQ3 (Identifiers vs. Surrogates in Live LLMs):* How do `mode="id"` (`[PER_1]`) and `mode="surrogate"` compare in latency, `Vault` size, and live LLM utility (`deepseek-flash`, 240 calls across 3 tasks)?

= Legal Context, Compliance Matrix & Threat Model

Our central engineering-legal thesis is that *a domestic reversible gateway inside Russia solves the practical 152-FZ barrier for foreign LLMs* when four invariants hold: (1) primary collection and storage remain in Russia (152-FZ Art. 18(5), strengthened by 23-FZ of 28.02.2025); (2) outbound text is transformed via an approved method of RKN Order No. 140 (19.06.2025, Minjust Reg. No. 83110, effective 01.09.2025); (3) the local mapping table (`Vault`) stays strictly inside the operator's Russian perimeter with TTL so the foreign provider cannot identify any individual (152-FZ Art. 3(1) & 3(9); analogous to GDPR Recital 26); and (4) every call is logged in a PII-free `AuditLog` (RKN Order No. 140 Annex 1 § 1(7)). Under a conservative literal reading of Art. 3(9), high-risk enterprises should also document the procedure in an internal policy and evaluate Art. 12 notification with counsel.

#table(
  columns: (auto, 1fr, 1fr, 1fr),
  inset: 5pt,
  align: left,
  fill: (x, y) => if y == 0 { luma(238) },
  [*Legal Norm*], [*Requirement*], [*`deperz v0.3.0` Mechanism*], [*Operator Boundary*],
  [152-FZ Art. 18(5)], [Domestic primary storage], [Gateway & `Vault` run in Russia; outbound text anonymized], [Russian DC / on-prem hosting],
  [152-FZ Art. 3(1), 3(9), 12], [Recipient non-identifiability], [16 direct PII classes replaced pre-egress; `Vault` isolated], [Internal policy; quasi-ID & Art. 12 review],
  [RKN 140 App. 1 § 1(6)], [Key/data separation], [Isolated `Vault` with TTL (`VaultExpiredError`) & encryption], [External KMS / certified SKZI (FSB No. 378)],
  [RKN 140 App. 1 § 1(7)], [Operation audit log], [`AuditLog` JSONL: SHA-256 hash, counts, method (`raw_pii = 0`)], [Log retention & access control],
  [RKN 140 App. 2 §§ 2–3, 9(3)], [Approved methods], [`mode="id"` and `mode="surrogate"` (checksums 200/200)], [Mode choice per workflow],
  [KoAP Art. 13.11 Parts 12–15], [Prevent mass leaks (≥1,000 subj.)], [Three-layer pipeline (checksums + morphology + NER)], [Ongoing drift monitoring],
)

== KoAP Art. 13.11 Mass-Leak Threshold Model

Under *KoAP RF Art. 13.11* (ed. 03.11.2026, incl. 420-FZ), Parts 12–14 set RUB 3–15M fines for ≥1,000 subjects (or ≥10,000 identifiers), and Part 15 sets 1–3% revenue fines (RUB 20–500M) for repeat leaks of general PII. Crucially, special-category (Part 16, RUB 10–15M) and biometric PII (Part 17, RUB 15–20M) have *zero subject floor* — a single record suffices, and `deperz` does not detect free-text special categories (e.g., medical diagnoses). Table 2 reports a *worst-case bound* for general PII (0% cross-document deduplication, 1.5 natural-person subjects/doc, single-incident aggregation):

#table(
  columns: (auto, auto, auto, auto, auto),
  inset: 5pt,
  align: (left, right, right, right, right),
  fill: (x, y) => if y == 0 { luma(238) },
  [*Document ZLR*], [*Leaking Rate*], [*Docs to 1,000 Subjects*], [*Days \@ 50/day*], [*Days \@ 200/day*],
  [`0.50` (`A3`, $F_1=0.95$)], [50.0%], [*1,334*], [26.7], [*6.7*],
  [`0.90`], [10.0%], [6,667], [133.3], [33.3],
  [`0.95`], [5.0%], [13,334], [266.7], [66.7],
  [`0.98`], [2.0%], [33,334], [666.7], [166.7],
  [`0.99`], [1.0%], [66,667], [1,333.3], [333.3],
  [`0.995`], [0.5%], [133,334], [2,666.7], [666.7],
)

*Threat Model Out-of-Scope Boundaries:* (1) indirect prompt injection in untrusted inputs (which can corrupt tags or turn `detokenize()` into a PII-expansion oracle in automated replies); (2) cross-document linkage when reusing a `Vault` across sessions; (3) quasi-identifiers and free-text special-category PII; (4) RAM compromise and certified SKZI (built-in stdlib `PBKDF2-HMAC-SHA256` + SHA-256 keystream + Encrypt-then-MAC is not FSB Order No. 378 certified).

= Methodology & Results

`deperz v0.3.0` combines (1) 14 structural detectors with Russian checksum validation (INN 10/12, OGRN 13/15, SNILS, Luhn cards, homoglyph-normalized emails), (2) a `pymorphy3` morphological dictionary with partial initials, and (3) hardened Natasha NER. We evaluate on two synthetic corpora (400 docs total, 0 real PII): `Dev` ($N=240$, 1,320 entities, 50% dictionary overlap) and an independent zero-shot `Held-Out` set ($N=160$, 696 entities, 0% dictionary overlap, 40 unseen regulatory/technical hard negatives, evaluated strictly without tuning `v0.3.0`). All CIs are exact Clopper–Pearson 95% intervals.

== Dev Ablation ($N=240$) & Zero-Shot Held-Out ($N=160$) vs. External Baselines

#table(
  columns: (1.5fr, auto, auto, auto, 1.1fr, 1.1fr, auto),
  inset: 4.5pt,
  align: (left, right, right, right, left, left, right),
  fill: (x, y) => if y == 0 { luma(238) },
  [*Dev Configuration ($N=240$)*], [*P*], [*R*], [*F1*], [*Doc ZLR (95% CI)*], [*HN-Spec (95% CI)*], [*p50*],
  [A1: structural only], [1.0000], [0.7576], [0.8621], [0.0000 `[0.0000, 0.0183]`], [1.0000 `[0.9119, 1.0000]`], [0.21 ms],
  [A2: structural + exact dict], [1.0000], [0.8485], [0.9180], [0.1500 `[0.1036, 0.2072]`], [1.0000 `[0.9119, 1.0000]`], [0.26 ms],
  [A3: structural + morph dict], [1.0000], [0.9091], [0.9524], [0.5000 `[0.4287, 0.5713]`], [1.0000 `[0.9119, 1.0000]`], [0.34 ms],
  [A4\*: structural + NER (hist.)], [0.9851], [1.0000], [0.9925], [1.0000 `[0.9817, 1.0000]`], [0.6250 `[0.4580, 0.7727]`], [4.83 ms],
  [A4: structural + hardened NER], [1.0000], [1.0000], [1.0000], [1.0000 `[0.9817, 1.0000]`], [1.0000 `[0.9119, 1.0000]`], [4.13 ms],
  [*A5: full hybrid (rec.)*], [*1.0000*], [*1.0000*], [*1.0000*], [*1.0000 `[0.9817, 1.0000]`*], [*1.0000 `[0.9119, 1.0000]`*], [*4.30 ms*],
)

#v(0.4em)
#table(
  columns: (1.5fr, auto, auto, auto, 1.2fr, 1.2fr, auto),
  inset: 4.5pt,
  align: (left, right, right, right, left, left, right),
  fill: (x, y) => if y == 0 { luma(238) },
  [*Held-Out System ($N=160$)*], [*P*], [*R*], [*F1*], [*Doc ZLR (`k/120`, CI)*], [*HN-Spec (`k/40`, CI)*], [*p50*],
  [B1: Raw Natasha NER], [0.7934], [0.2759], [0.4094], [0.0000 (`0/120`, `[0.0000, 0.0303]`)], [0.5000 (`20/40`, `[0.3380, 0.6620]`)], [7.07 ms],
  [B2: Naive Regex (no checksum)], [0.9767], [0.4828], [0.6462], [0.0000 (`0/120`, `[0.0000, 0.0303]`)], [0.8500 (`34/40`, `[0.7016, 0.9429]`)], [0.07 ms],
  [B3: Naive Regex + Natasha (DIY)], [0.9010], [0.7586], [0.8237], [0.2000 (`24/120`, `[0.1325, 0.2828]`)], [0.4000 (`16/40`, `[0.2486, 0.5667]`)], [7.46 ms],
  [A3: deperz no NER (0% dict)], [0.9844], [0.7241], [0.8344], [0.0000 (`0/120`, `[0.0000, 0.0303]`)], [0.8500 (`34/40`, `[0.7016, 0.9429]`)], [0.91 ms],
  [A4: deperz structural + NER], [0.9305], [*1.0000*], [0.9640], [*1.0000* (`120/120`, `[0.9697, 1.0000]`)], [0.4750 (`19/40`, `[0.3151, 0.6387]`)], [8.26 ms],
  [*A5: deperz full hybrid*], [*0.9305*], [*1.0000*], [*0.9640*], [*1.0000* (`120/120`, `[0.9697, 1.0000]`)], [*0.4750* (`19/40`, `[0.3151, 0.6387]`)], [*7.38 ms*],
)

*Held-Out Error Analysis:* Zero-leak protection generalizes completely (`120/120`, `696/696` unseen entities vs. `24/120` for DIY `B3`). However, `HN-Spec` drops from `1.0000` (Dev) to `0.4750` (`19/40`, 52 FP total) across four exact root causes: (1) unseen public agencies (`ФНС`, `ЦБ`, `Минфина`, `Роспотребнадзора`, `Правительства`); (2) unseen imperatives (`Сформируй`, `Укажи`); (3) bare 10–11-digit technical IDs (`9999999991`, `12345678901`) rejected by INN/SNILS checksums but caught by `PHONE` without `+7`/`8` prefix; (4) pre-existing `[PER_1]` tokens tagged as `ORG` by Natasha. While `FN = 0`, these FPs degrade prompt semantics in `mode="surrogate"` and risk nested token collisions, defining the exact `v0.4` roadmap.

== Statutory Mode Round-Trip ($N=240$) & Live LLM Benchmark (`deepseek-flash`, 240 Calls)

Locally (`N=240`), both `mode="id"` and `mode="surrogate"` achieve `240/240` exact round-trip recovery and `0` raw PII in `AuditLog`/encrypted `Vault`, with p50/p95 latency `5.12/9.17 ms` (`542 B` median Vault) vs. `5.61/8.77 ms` (`746 B`, `+204 B`) and `200/200` valid surrogate checksums.

#table(
  columns: (1.6fr, 1fr, 1fr, 1fr),
  inset: 4.5pt,
  align: (left, right, right, right),
  fill: (x, y) => if y == 0 { luma(238) },
  [*Live LLM Task (`deepseek-flash`, 240 calls)*], [*`raw` (oracle)*], [*`mode="id"`*], [*`mode="surrogate"`*],
  [Task 1. JSON ($N=30$, 150 fields): field / doc], [1.0000 / 1.0000], [1.0000 / 1.0000], [1.0000 / 1.0000],
  [Task 1: exact doc 95% CI / median ms], [`[0.8843, 1.0]` / 1548.7], [`[0.8843, 1.0]` / 1649.9], [`[0.8843, 1.0]` / 1590.7],
  [Task 2. Reply ($N=30$, 15M/15F): name preserved], [0.9667 (29/30)], [0.9667 (29/30)], [*1.0000 (30/30)*],
  [*Task 2: gender agreement (95% CI)*], [*1.0000* (`30/30`)], [*0.4667* (`14/30`, `[0.2834, 0.6567]`)], [*1.0000* (`30/30`, `[0.8843, 1.0]`)],
  [Task 3. Dual-party contract ($N=20$): zero role swaps], [1.0000 (`20/20`, `[0.8316, 1.0]`)], [1.0000 (`20/20`, `[0.8316, 1.0]`)], [1.0000 (`20/20`, `[0.8316, 1.0]`)],
  [Task 3: amount+penalty / median ms], [1.0000 / 1989.6], [1.0000 / 1624.7], [1.0000 / 2177.6],
)

In Task 2 ($N=30$, 15M/15F), `mode="surrogate"` beats `mode="id"` on *16 discordant pairs vs. 0* (*exact two-sided paired McNemar $p = 3.1 times 10^(-5)$*), while both modes match the unredacted oracle on JSON extraction (`150/150`) and dual-party contract role separation (`20/20`, zero artifacts).

= Threats to Validity, Conclusions & Reproduction

*Threats to Validity:* (1) Dev stop-list overfitting quantified via `Held-Out` (`HN-Spec` `1.0000 → 0.4750`); (2) synthetic corpora (400 docs) and open `R4` obfuscation edge cases (`и в а н`, `8.916.000.11.22`); (3) single LLM family (`deepseek-flash`) on concise excerpts; (4) conservative Art. 12 governance and certified SKZI boundaries remain with the operator.

*Reproduction:* `python -m pytest -q`, `python research/benchmark_152fz.py --verify`, `python research/benchmark_heldout_and_baselines.py`, `python research/benchmark_llm_utility.py --dry-run`.

*References:* [1] Federal Law No. 152-FZ (ed. 26.07.2026, incl. 23-FZ). [2] Roskomnadzor Order No. 140 (19.06.2025, Minjust No. 83110). [3] KoAP RF Art. 13.11 (ed. 03.11.2026, incl. 420-FZ). [4] GDPR (EU 2016/679), Art. 4(5), Recital 26. [5] Lison et al., ACL 2021. [6] Pilán et al., Computational Linguistics 48(4), 2022. [7] Microsoft Presidio, 2024. [8] Kukushkin, Natasha, 2020. [9] Korobov, pymorphy2, AIST 2015.
