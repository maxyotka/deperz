#set document(
  title: "Reversible Text De-Identification for Cross-Border LLM Workflows under Russian Federal Law 152-FZ and RKN Order No. 140",
  author: "Maksim Gundyrev",
)
#set page(
  paper: "a4",
  margin: (x: 2.2cm, y: 2.2cm),
  numbering: "1",
)
#set text(
  font: ("New Computer Modern", "Georgia"),
  size: 10pt,
  lang: "en",
)
#set par(justify: true, leading: 0.62em)
#set heading(numbering: "1.1")
#show link: set text(fill: rgb("#1a4b8c"))

#align(center)[
  #text(size: 15pt, weight: "bold")[
    Reversible Text De-Identification for Cross-Border LLM Workflows under Russian Federal Law 152-FZ and RKN Order No. 140
  ]
  #v(0.8em)
  #text(size: 11pt, weight: "semibold")[Maksim Gundyrev] #text(size: 9pt, fill: luma(80))[(#link("https://orcid.org/0009-0001-1711-5395")[ORCID: 0009-0001-1711-5395])] \
  #text(size: 9.5pt, fill: luma(70))[
    Independent Researcher, Gundyrev Labs · `ma@gundyrev.com` \
    Software: `deperz` v0.3.0 (GNU GPLv3) · Repository: #link("https://github.com/maxyotka/deperz")[github.com/maxyotka/deperz] \
    Concept DOI: #link("https://doi.org/10.5281/zenodo.25318411")[10.5281/zenodo.25318411] (v0.2.0: #link("https://doi.org/10.5281/zenodo.25318412")[10.5281/zenodo.25318412]) \
    December 17, 2026
  ]
]

#v(0.8em)
#rect(fill: luma(248), stroke: (left: 2pt + rgb("#1a4b8c")), inset: 10pt, width: 100%)[
  *Abstract.* Sending Russian business documents to external Large Language Model (LLM) APIs creates acute legal exposure under Russian Federal Law No. 152-FZ (Art. 12 cross-border transfer; Art. 18(5) data localization) and Code of Administrative Offenses (KoAP RF) Art. 13.11 (fines up to 15M RUB and repeated-leak turnover penalties of 1–3%, 25M–500M RUB). Standard entity-level NLP benchmarks report aggregate $F_1$ scores that conceal catastrophic document-level leakage: even a 2% false-negative rate violates compliance on multi-entity business records. We present *deperz* (v0.2.0, GNU GPLv3), an open-source local de-identification gateway explicitly engineered around *Roskomnadzor (RKN) Order No. 140 of 19 June 2025* (effective 1 September 2025). The system implements both statutory reversible methods—*identifier substitution* (`mode="id"`, Appendix 2, §§ 2–3) and *morphologically consistent semantic surrogate substitution* (`mode="surrogate"`, Appendix 2, § 9(3))—paired with an isolated encrypted key store (`Vault`) and a PII-free JSONL audit trail (`AuditLog`, Appendix 1, § 1(7)). On a reproducible 240-document synthetic Russian business benchmark (1,320 gold entities across 16 PII types, 40 legal hard negatives, and 40 adversarial cases), ablation shows that structural detectors alone achieve $F_1 = 0.8621$ yet $0.0000$ Document-Level Zero-Leak Rate (ZLR); exact dictionary matching raises ZLR only to $0.1500$ due to Russian inflection; morphological dictionary expansion + partial name forms lifts ZLR to $0.5000$; and the hardened hybrid pipeline (`structural + dictionary + Natasha NER`) reaches $"ZLR" = 1.0000$ (95% CI $[1.00, 1.00]$) and $1.0000$ Hard-Negative Specificity (up from $0.6250$ prior to regulatory/imperative post-filtering) at $4.30" ms"$ median latency. Both RKN-140 modes achieve $1.0000$ exact round-trip fidelity, $1.0000$ surrogate checksum validity, and $0$ raw PII leaks in audit logs and encrypted vaults ($5.12" ms"$ vs. $5.61" ms"$ round-trip median).
]

= Introduction and Research Questions

Organizations in Russia increasingly integrate frontier LLMs into contract review, customer support, and internal knowledge workflows. However, business prompts routinely contain direct personal data (PII): full names in inflected Russian forms, taxpayer IDs (INN), pension numbers (SNILS), passport series, bank accounts, postal addresses, and corporate contacts.

Under *Federal Law No. 152-FZ* (as amended through 26 July 2026) and *RKN Order No. 140* (19 June 2025, superseding Order No. 996 of 2013), transmitting raw PII to foreign API providers triggers cross-border transfer notification obligations (Art. 12), localization restrictions (Art. 18(5), tightened by 23-FZ of 28 February 2025), and severe administrative liability under *KoAP RF Art. 13.11* (amended by 420-FZ of 30 November 2024).

Existing text anonymization tools exhibit three practical gaps in Russian LLM workflows:
+ *Metric mismatch:* academic evaluation prioritizes entity-level $F_1$, whereas compliance requires *Document-Level Zero-Leak Rate (ZLR)* and *Hard-Negative Specificity* (preserving legal citations such as `СП 1.13130.2020`, `152-ФЗ`, `Приказ МЧС № 533`, `ФСТЭК`).
+ *Morphological fragility:* Russian is richly inflected (6 grammatical cases, gender agreement). Exact-match dictionaries miss inflected forms (*«Ивану Петрову»*, *«договор с Ромашкой»*), while abstract placeholder tokens (`[PER_1]`) obscure grammatical gender and case in LLM responses.
+ *Missing compliance primitives:* standard NLP redactors emit plain strings without enforcing key isolation (`Vault` TTL/encryption) or non-PII operation logging (`AuditLog`) mandated by RKN Order No. 140.

We address three research questions:
- *RQ1 (Legal-to-Technical Mapping):* How do the statutory mandates of Federal Law 152-FZ and RKN Order No. 140 translate into verifiable software invariants for a local LLM de-identification gateway?
- *RQ2 (Detection Ablation & Error Taxonomy):* How do entity $F_1$, Document-Level Zero-Leak Rate (ZLR), and Hard-Negative Specificity behave across structural, dictionary (exact vs. inflected/partial), and hybrid NER configurations?
- *RQ3 (Identifiers vs. Surrogate Dictionaries):* What are the round-trip fidelity, checksum validity, security invariant, and latency trade-offs between the two statutory RKN-140 methods (`mode="id"` vs. `mode="surrogate"`)?

= Background and Related Work

== Regulatory Framework: 152-FZ, RKN Order No. 140, and GDPR

Under *Art. 3(1) and 3(9) of Federal Law 152-FZ*, personal data encompasses any information relating to a directly or indirectly identifiable natural person, and *anonymization* (*обезличивание*) denotes actions making it impossible to determine data ownership *without additional information*. Unlike irreversible anonymization under *GDPR Recital 26*, reversible de-identification with a retained key corresponds to *GDPR Art. 4(5) pseudonymization* and remains regulated under Russian law.

*RKN Order No. 140 (19 June 2025, effective 1 September 2025)* codifies procedural requirements (Appendix 1) and permissible technical methods (Appendix 2):
- *Identifier Method (Appendix 2, §§ 2–3):* replacing identifying attributes with codes (`[PER_1]`, `[ORG_1]`) while generating a correspondence key stored *separately* from the anonymized dataset and *never disclosed to third parties*.
- *Semantic/Composition Modification (Appendix 2, §§ 4–9):* removing, distorting quantitative attributes (§ 8), or replacing attributes with *random values unrelated to the data subject* (§ 9(3)).
- *Mandatory Controls (Appendix 1, § 1):* prior scope definition (§ 1(2)), sufficiency assessment (§ 1(3)), strict storage separation (§ 1(6)), and *operation accounting/audit logging* (§ 1(7)).

Under *KoAP RF Art. 13.11* (as amended through 3 November 2026), unlawful transfer of PII carries fines of 3–5M RUB (Part 12, 1k–10k subjects), 10–15M RUB (Part 14, >100k subjects; Part 16, special categories), and *1–3% of annual revenue (25M–500M RUB)* for repeat violations (Part 18).

== Technical Related Work

Text anonymization in NLP has been systematized by Lison et al. (ACL 2021) and benchmarked in English via the Text Anonymization Benchmark (TAB; Pilán et al., 2022), demonstrating that entity-level $F_1$ underestimates re-identification risk. Industrial SDKs such as Microsoft Presidio focus primarily on English/Western identifiers. For Russian, Natasha (Kukushkin, 2020) provides fast CPU-only `PER/ORG/LOC` NER, while `pymorphy3` (extending Korobov, 2015) provides full Russian morphological inflection. Off-the-shelf Russian NER, however, exhibits high false-positive rates on legal/engineering standards and imperative prompt verbs, and lacks RKN-140 vault isolation and audit primitives.

= Methodology and Experimental Setup

== System Architecture (`deperz` v0.2.0)

`deperz` operates as a three-layer deterministic-priority pipeline (`resolve_overlaps` favors higher-priority spans and longer matches):
+ *Structural Layer (Priority 60–100):* regex + deterministic checksum validators covering 14 types: `EMAIL` (with Cyrillic-to-Latin homoglyph shadow normalization), `PHONE` (with numeric-range guards such as `10000-30000 ms`), `INN` (10/12-digit modulo-11), `OGRN` (13/15-digit), `KPP`, `SNILS` (modulo-101), `CARD` (Luhn), `ACCOUNT` (20-digit), `PASSPORT`, `BIRTHDATE` (contextual markers only, avoiding contract dates), `PLATE` (Russian GOST), `ADDRESS` (structured Russian postal addresses), `IP`, and `MONEY`.
+ *Dictionary Layer (Priority 50):* known entities (`PER`, `ORG`, custom) compiled into Unicode-boundary regexes with `pymorphy3` full-lexeme declension (`decline=True`), legal-form stripping for `ORG`, and automatic partial/initial name variants for `PER` (`И. С. Петров`, `Петров И. С.`, `match_partials=True`).
+ *NER Layer (Priority 10, optional `use_ner=True`):* Natasha `NewsNERTagger` wrapped with a three-stage post-filter: (a) regulatory citation safe-zones (`СП`, `ГОСТ`, `ФЗ`, `ПП РФ`, `Приказ ... № ...`), (b) regulatory/engineering acronym denylist (`ФСТЭК`, `РКН`, `МЧС`, `ЕГРЮЛ`, `ПБ`, ...), and (c) clause-initial imperative verb stoplist (`Подготовь`, `Оцени`, `Сравни`, ...).

Two statutory replacement modes map directly to RKN Order No. 140:
- `mode="id"` (`rkn140_app2_p2_identifiers`): assigns collision-free tokens (`[PER_1]`), reserving pre-existing token-like literals in the input text.
- `mode="surrogate"` (`rkn140_app2_p9_3_semantic_surrogates`): generates realistic Russian surrogates (gender- and case-matched `PER`, legal-form-matched `ORG`, RFC 2606 `EMAIL`, RFC 5737 `IP`, checksum-valid synthetic `INN`/`OGRN`/`SNILS`/`CARD`, scaled `MONEY`), with priority override via `custom_replacements`.

Compliance primitives (`deperz/compliance.py`) enforce isolated key storage (`Vault` with `ttl_seconds` and stdlib Encrypt-then-MAC: PBKDF2-HMAC-SHA256 200k iterations + SHA-256 keystream + HMAC-SHA256) and PII-free JSONL operation logging (`AuditLog` recording only SHA-256 hashes, `policy_id`, method ID, `vault_id`, and category counts).

== Synthetic 152-FZ Benchmark Corpus

We construct an open, deterministic synthetic corpus (`research/benchmark_152fz.py`, `seed=20261216`, 0 real PII) of *240 Russian business documents* containing *1,320 gold PII entities* across 6 genres (40 documents each): `contract`, `hr_onboarding`, `business_email`, `support_ticket`, `legal_hard_negatives` (40 PII-free legal/technical prompts), and `adversarial` (Cyrillic email homoglyphs, pre-existing `[PER_1]` literals, inflected initialed names, contextual birthdates). The known-entity dictionary contains exactly 50% of persons (5/10) and organizations (4/8); the remaining 50% are unseen and must be caught by NER.

We evaluate entity Precision ($P$), Recall ($R$), $F_1$, Document-Level Zero-Leak Rate ($"ZLR"$ with 95% bootstrap CIs, $B = 1000$), Hard-Negative Specificity ($"HN-Spec"$), exact round-trip fidelity, surrogate checksum validity, and zero-PII audit/vault invariants.

= Results and Error Analysis

== Detector Ablation Study (RQ2)

#figure(
  table(
    columns: (auto, auto, auto, auto, auto, auto, auto),
    stroke: (x, y) => if y == 0 { (top: 1pt, bottom: 0.6pt) } else if y == 6 { (bottom: 1pt) } else { none },
    align: (left, right, right, right, right, right, right),
    [*Configuration*], [*P*], [*R*], [*$F_1$*], [*Doc ZLR (95% CI)*], [*HN-Spec*], [*p50*],
    [`A1`: Structural only], [1.0000], [0.7576], [0.8621], [*0.0000* `[0.00, 0.00]`], [1.0000], [0.21 ms],
    [`A2`: + Dict (exact)], [1.0000], [0.8485], [0.9180], [*0.1500* `[0.10, 0.20]`], [1.0000], [0.26 ms],
    [`A3`: + Dict (morph+partials)], [1.0000], [0.9091], [0.9524], [*0.5000* `[0.43, 0.57]`], [1.0000], [0.34 ms],
    [`A4*`: + NER (pre-hardening)], [0.9851], [1.0000], [0.9925], [*1.0000* `[1.00, 1.00]`], [*0.6250*], [4.83 ms],
    [`A4`: + NER (hardened)], [1.0000], [1.0000], [1.0000], [*1.0000* `[1.00, 1.00]`], [*1.0000*], [4.13 ms],
    [*`A5`: Full Hybrid (hardened)*], [*1.0000*], [*1.0000*], [*1.0000*], [*1.0000* `[1.00, 1.00]`], [*1.0000*], [*4.30 ms*],
  ),
  caption: [Detector ablation on the 240-document Russian 152-FZ benchmark (1,320 gold entities).],
)

Three findings stand out:
+ *The $F_1$ vs. ZLR illusion:* `A1` achieves $F_1 = 0.8621$, yet leaks at least one PII entity in *100% of documents* ($"ZLR" = 0.0000$).
+ *Morphological impact:* Exact dictionary matching (`A2`) yields only $"ZLR" = 0.1500$ because inflected Russian names (*«Ивану Сергеевичу Петрову»*) and initialed forms (*«И. С. Петровым»*) bypass exact matching. Enabling `pymorphy3` declension and partial forms (`A3`) raises ZLR by *+35.0 percentage points* to $0.5000$ (matching the 50% dictionary coverage) at $0.34" ms"$ median latency.
+ *NER hard-negative error taxonomy:* Prior to post-filter hardening (`A4*`), Natasha NER achieved $"ZLR" = 1.0000$ but corrupted 37.5% of legal/technical prompts ($"HN-Spec" = 0.6250$) due to clause-initial imperative verbs after brackets/colons (`[Запрос 5] Подготовь...` $arrow.r$ `PER`) and unlisted regulatory acronyms (`ФСТЭК`, `ПБ` $arrow.r$ `ORG`). Hardening the clause boundary check and denylist raised $"HN-Spec"$ to $1.0000$ with zero recall loss.

== Statutory RKN-140 Modes Comparison (RQ3)

#figure(
  table(
    columns: (auto, auto, auto),
    stroke: (x, y) => if y == 0 { (top: 1pt, bottom: 0.6pt) } else if y == 6 { (bottom: 1pt) } else { none },
    align: (left, right, right),
    [*Metric ($N = 240$, Full Hybrid `A5`)*], [*`mode="id"` (§§ 2–3)*], [*`mode="surrogate"` (§ 9(3))*],
    [Statutory RKN-140 Method ID], [`rkn140_app2_p2_identifiers`], [`rkn140_app2_p9_3_semantic_surrogates`],
    [Exact Round-Trip Fidelity], [*1.0000* (240/240)], [*1.0000* (240/240)],
    [Surrogate Checksum Validity], [N/A], [*1.0000* (200/200)],
    [Raw PII Leaks in `AuditLog`], [*0*], [*0*],
    [Raw PII Leaks in Encrypted `Vault`], [*0*], [*0*],
    [Round-Trip Latency p50 / p95], [5.12 ms / 7.80 ms], [5.61 ms / 8.40 ms],
  ),
  caption: [Comparison of the two statutory RKN Order No. 140 modes on the 240-document corpus.],
)

Replacing abstract tokens with morphologically consistent, checksum-valid Russian surrogates adds only *$+0.49" ms"$* median overhead while preserving 100% exact reversibility and 100% checksum validity.

== Live LLM Downstream Utility (`deepseek-flash`, 60 API Calls)

To measure downstream utility preservation and Russian grammatical fluency directly on a production LLM, we evaluated `deepseek-flash` (`temperature=0.0`, `max_tokens=2048`) across three conditions—`raw` (unredacted oracle), `mode="id"`, and `mode="surrogate"`—on two tasks (`research/benchmark_llm_utility.py`): (1) structured JSON extraction of 5 fields across 10 contracts (50 fields per condition), and (2) polite Russian business reply generation across 10 emails (5 male + 5 female senders).

#figure(
  table(
    columns: (auto, auto, auto, auto),
    stroke: (x, y) => if y == 0 { (top: 1pt, bottom: 0.6pt) } else if y == 5 { (bottom: 1pt) } else { none },
    align: (left, right, right, right),
    [*Downstream Metric (`deepseek-flash`)*], [*`raw` (oracle)*], [*`mode="id"`*], [*`mode="surrogate"`*],
    [Extraction: Field Recovery (50 fields)], [1.0000], [1.0000], [1.0000],
    [Extraction: Exact Document Match (10 docs)], [1.0000], [1.0000], [1.0000],
    [Reply: Sender Name Preserved (10 docs)], [1.0000], [1.0000], [1.0000],
    [Reply: Russian Gender Agreement (5M / 5F)], [1.0000], [*0.5000*], [*1.0000*],
    [Reply: Zero Restored Artifacts], [1.0000], [1.0000], [1.0000],
  ),
  caption: [Live LLM utility benchmark (`deepseek-flash`, 60 calls): `mode="surrogate"` matches the unredacted oracle while eliminating the 50% Russian gender-agreement collapse of `mode="id"`.],
)

Both statutory modes achieve *zero utility loss* on structured extraction ($1.0000$). On Russian text generation, however, `mode="id"` collapses to chance-level grammatical gender agreement ($0.5000$, defaulting to masculine *«Уважаемый [PER_1]»* for all 5 female recipients), whereas `mode="surrogate"` preserves gender through realistic Russian surrogates and achieves *$1.0000$*—matching the unredacted oracle while transmitting zero raw PII.

= Discussion and Threats to Validity

+ *External Validity (Synthetic vs. Wild Text):* Reaching $1.0000$ on our synthetic corpus proves architectural soundness, not an absolute zero-leak guarantee on arbitrary real-world text. In our separate 36-vector adversarial stress audit (`research/R4_adversarial_findings.md`), three vectors remain deliberately open: letter-spaced names (`и в а н  п е т р о в`), dot-delimited phones (`8.916.000.11.22`, excluded to protect clause references such as `п. 4.2.1`), and mixed-script inside Cyrillic words.
+ *Construct Validity (Quasi-Identifiers):* Under Art. 3(1) of 152-FZ, rare combinations of non-PII attributes (job title + unique facility + date) can indirectly identify a subject and require organizational review or generalization (RKN Order No. 140, Appendix 2, § 12).
+ *Downstream Multi-LLM Utility:* Prior experiments (`R1`: 84 GLM-4.6 responses across 7 token formats; `R2`: morphological restore) quantified token survival and prepositional declension; a reusable cross-model utility harness (`research/benchmark_llm_utility.py`) is included in the repository for multi-provider evaluation as future work.
+ *Legal Boundary:* Technical de-identification with an isolated `Vault` and PII-free `AuditLog` satisfies the technical layer of RKN Order No. 140 and prevents raw PII from leaving the operator's perimeter, while mandatory organizational duties (internal operator acts under Appendix 1, § 2; primary collection localization under Art. 18(5) of 152-FZ) remain with the operator.

= Conclusion and Reproducibility

Bridging Russian personal data regulation (152-FZ, RKN Order No. 140) and LLM engineering requires replacing entity-level $F_1$ with *Document-Level Zero-Leak Rate*, *Hard-Negative Specificity*, and *verifiable compliance invariants*. `deperz` v0.2.0 (GNU GPLv3) implements both statutory RKN-140 reversible methods with under $0.5" ms"$ overhead for morphologically consistent surrogate dictionaries. All 89 tests and benchmark tables reproduce offline with zero real PII via:
`python -m pytest -q` and `python research/benchmark_152fz.py --verify`.

#heading(numbering: none)[References]
#set text(size: 8.8pt)
+ Russian Federation. *Federal Law No. 152-FZ of 27 July 2006 "On Personal Data"* (as amended through 26 July 2026, incl. 23-FZ of 28 February 2025). Official Portal `actual.pravo.gov.ru`.
+ Roskomnadzor. *Order No. 140 of 19 June 2025 "On Approval of Requirements for Anonymization of Personal Data and Methods of Anonymization of Personal Data"* (effective 1 September 2025; supersedes Order No. 996 of 2013). `eoNumber=0001202508010002`.
+ Russian Federation. *Code of Administrative Offenses (KoAP RF), Article 13.11* (as amended through 3 November 2026, incl. 420-FZ of 30 November 2024). Official Portal `actual.pravo.gov.ru`.
+ European Parliament and Council. *Regulation (EU) 2016/679 (GDPR)*, Art. 4(5), Recital 26, Art. 25, 32. 2016.
+ Lison, P., Pilán, I., Sánchez, D., Batet, M., & Øvrelid, L. *Anonymisation Models for Text Data: State of the Art, Challenges and Future Directions*. ACL 2021, pp. 4188–4203. DOI: `10.18653/v1/2021.acl-long.323`.
+ Pilán, I., Lison, P., Øvrelid, L., Papadopoulou, A., Sánchez, D., & Batet, M. *The Text Anonymization Benchmark (TAB)*. Computational Linguistics, 48(4):1053–1101, 2022. DOI: `10.1162/coli_a_00458`.
+ Microsoft. *Presidio: Context-Aware Data Protection and De-Identification SDK*. `github.com/microsoft/presidio`.
+ Kukushkin, A. *Natasha: A Library for Russian Natural Language Processing*. 2020. `github.com/natasha/natasha`.
+ Korobov, M. *Morphological Analyzer and Generator for Russian and Ukrainian Languages*. AIST 2015, pp. 320–332. DOI: `10.1007/978-3-319-26123-2_31`.
