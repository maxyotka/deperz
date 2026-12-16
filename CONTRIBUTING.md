# Contributing to deperz

Thank you for your interest in contributing to `deperz`!

## Scope

`deperz` is licensed under **GNU GPLv3 or later** (`LICENSE`). Contributions are welcome in:
- Russian and multilingual PII structural detectors with deterministic checksum validation;
- Morphologically consistent surrogate generators;
- Compliance primitives for Russian Federal Law 152-FZ, RKN Order No. 140, and GDPR;
- Synthetic benchmark scenarios and adversarial test cases (**never submit real PII**).

## Development Setup

```bash
git clone https://github.com/maxyotka/deperz.git
cd deperz
pip install -e ".[all]" pytest hypothesis
python -m pytest -q
python research/benchmark_152fz.py --verify
```

## Security & Privacy Rules

1. **Zero real PII in PRs or issues.** All test fixtures and benchmark corpora must be synthetic.
2. **Fail-closed first.** New detectors must include both positive recall tests and hard-negative specificity tests (legal citations, version numbers, numeric ranges).
3. **Reversibility invariant.** Every new replacement rule must preserve `detokenize(tokenize(t)[0], vault) == t` on unchanged outputs.
