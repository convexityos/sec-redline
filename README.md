# sec-redline

[![CI](https://github.com/convexityos/sec-redline/actions/workflows/ci.yml/badge.svg)](https://github.com/convexityos/sec-redline/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/sec-redline?style=flat-square)](https://pypi.org/project/sec-redline/)
[![Release](https://img.shields.io/github/v/release/convexityos/sec-redline?style=flat-square)](https://github.com/convexityos/sec-redline/releases)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg?style=flat-square)](LICENSE)

**Deterministic, zero-LLM, zero-dependency Python library and CLI for SEC 10-K and 10-Q section isolation, sentence-level redlining, and keyword-delta scoring.**

Extracted from [Convexity](https://convexityos.com)'s production filing corpus engine. Pure Python 3.10+ stdlib (no LLM, no API key, no external dependencies).

## Why `sec-redline`?

Comparing consecutive SEC filings looks easy until real EDGAR documents break naive diff scripts:

1. **10-Q Part I vs Part II Item restarts:** A 10-Q reuses Item numbers in Part II (`Part I, Item 2` is MD&A; `Part II, Item 2` is Share Repurchases; `Part I, Item 1` is Financial Statements; `Part II, Item 1` is Legal Proceedings). Naive Item regexes silently compare the wrong sections.
2. **Table-of-contents false positives:** If a filing's body heading is irregular, naive extractors match the TOC line (`Item 1A. Risk Factors 38`) and diff page numbers. `sec-redline` rejects TOC spans and fails closed with `section_located: False`.
3. **Inline 8-K item citations:** A 10-Q mentioning `Item 2.03 of our Form 8-K` will not hijack `Item 2`.
4. **Page-break & running-footer noise:** Two consecutive filings never break pages in the same places. `sec-redline` detects repeating running footers (`Company Inc. | 2026 Form 10-K | 21`), drops `Table of Contents` links and bare page numbers, and reflows broken paragraphs before diffing.
5. **Inline XBRL hidden headers:** Automatically skips leading `ix:header` machine data up to the `SECURITIES AND EXCHANGE COMMISSION` cover page.
6. **Modified sentence pairing:** Uses bounded `SequenceMatcher` similarity pairing with upper-bound pruning so lightly edited risk factors appear as `modified` (`before`, `after`, `similarity`) instead of noisy remove+add blocks.

## Install

```bash
pip install sec-redline
```

Or run directly from a clone with zero dependencies:

```bash
git clone https://github.com/convexityos/sec-redline.git
cd sec-redline
python3 -m unittest discover -s tests -v
```

## Quick start (Python)

Accepts either raw EDGAR HTML/iXBRL or plain text:

```python
from pathlib import Path
from sec_redline import compare_filings

prior = Path("aapl_2025_10k.htm").read_text(encoding="utf-8")
current = Path("aapl_2026_10k.htm").read_text(encoding="utf-8")

result = compare_filings(prior, current, form_type="10-K")

print(result["totals"])
# {'added': 14, 'removed': 6, 'modified': 19, 'unchanged': 412}

for sec in result["sections"]:
    print(sec["section_label"], sec["section_located"], sec["counts"])
    for mod in sec["modified"][:3]:
        print("  BEFORE:", mod["before"])
        print("  AFTER: ", mod["after"])
```

## Quick start (CLI)

```bash
# Sentence-level redline + keyword materiality delta
sec-redline diff prior_10k.htm current_10k.htm --form 10-K

# Structured JSON output for pipelines and AI agents
sec-redline diff prior_10q.htm current_10q.htm --form 10-Q --json

# Inspect isolated Item sections on a single filing
sec-redline sections current_10q.htm --form 10-Q
```

## Supported Forms & Sections

- **10-K (`10-K`, `10-K/A`, `10-KT`):** `Item 1A` (Risk Factors), `Item 7` (MD&A), `Item 1` (Business Description), `Item 8` (Financial Statements), `Item 3` (Legal Proceedings).
- **10-Q (`10-Q`, `10-Q/A`, `10-QT`):** `Part II, Item 1A` (Risk Factors), `Part I, Item 2` (MD&A), `Part I, Item 1` (Financial Statements), `Part II, Item 1` (Legal Proceedings).
- **Other forms (8-K, S-1, etc.):** Refused fail-closed with `comparable: False` instead of mislabeling sections.

## Need hosted, point-in-time EDGAR filings & provenance?

`sec-redline` runs completely offline on files you bring yourself. If you want continuously synced SEC filings, bitemporal XBRL restatements, earnings transcripts, and cited MCP tools with `data_as_of` provenance, see [Convexity](https://convexityos.com) and [`convexityos/convexity-api`](https://github.com/convexityos/convexity-api).

## License

Apache License 2.0. See [LICENSE](LICENSE).
