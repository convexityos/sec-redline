from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from sec_redline import (  # noqa: E402
    __version__,
    compare_filings,
    compute_section_delta,
    diff_sections,
    extract_sections,
    html_to_clean_text,
    lay_out,
    section_text,
)
from sec_redline.cli import main as cli_main  # noqa: E402

SAMPLE_10K_PRIOR = """
0000320193
http://fasb.org/us-gaap/2025
2025-09-27
false
UNITED STATES
SECURITIES AND EXCHANGE COMMISSION
Washington, D.C. 20549
FORM 10-K

Table of Contents
Item 1. Business 1
Item 1A. Risk Factors 4
Item 3. Legal Proceedings 18
Item 7. Management's Discussion and Analysis 22
Item 8. Financial Statements 40

Item 1. Business
Acme Corp designs industrial sensors and analytics software for manufacturing plants.
We sell direct to enterprise customers across North America and Europe.
Acme Corp | 2025 Form 10-K | 1

Item 1A. Risk Factors
Our supply chain relies on specialized semiconductor foundries in East Asia.
Foreign currency fluctuations may adversely affect our quarterly operating margins.
Table of Contents
Acme Corp | 2025 Form 10-K | 4
We maintain broad property insurance coverage to mitigate operational risk.
Cybersecurity incidents could disrupt our cloud monitoring platform.

Item 3. Legal Proceedings
None.
Acme Corp | 2025 Form 10-K | 18

Item 7. Management's Discussion and Analysis
Revenue increased 14% year over year driven by enterprise recurring revenue growth.
Gross margin improved to 64% due to higher software mix and manufacturing efficiency.
Acme Corp | 2025 Form 10-K | 22

Item 8. Financial Statements
Consolidated statements of operations show net income of $420 million and positive cash flow.
"""

SAMPLE_10K_CURRENT = """
UNITED STATES
SECURITIES AND EXCHANGE COMMISSION
Washington, D.C. 20549
FORM 10-K

Table of Contents
Item 1. Business 1
Item 1A. Risk Factors 5
Item 3. Legal Proceedings 19
Item 7. Management's Discussion and Analysis 24
Item 8. Financial Statements 43

Item 1. Business
Acme Corp designs industrial sensors and analytics software for manufacturing plants.
We sell direct to enterprise customers across North America, Europe, and Japan.
Acme Corp | 2026 Form 10-K | 1

Item 1A. Risk Factors
Our supply chain relies on specialized semiconductor foundries in East Asia and faces new tariff exposure.
Foreign currency fluctuations may adversely affect our quarterly operating margins.
New export control sanctions and geopolitical tariffs could cause severe supply disruption and tariff cost risk.
Table of Contents
Acme Corp | 2026 Form 10-K | 5
We maintain broad property insurance coverage to mitigate operational risk.
Cybersecurity incidents could disrupt our cloud monitoring platform.

Item 3. Legal Proceedings
In March 2026, a patent infringement lawsuit was filed against the company in Delaware.
Acme Corp | 2026 Form 10-K | 19

Item 7. Management's Discussion and Analysis
Revenue decreased 3% year over year due to customer slowdown and margin compression.
Gross margin declined to 59% due to tariff pressure and supply constraint headwinds.
Acme Corp | 2026 Form 10-K | 24

Item 8. Financial Statements
Consolidated statements of operations show net income of $310 million and positive cash flow.
"""

SAMPLE_10Q_PRIOR = """
FORM 10-Q
Table of Contents
PART I. FINANCIAL INFORMATION
Item 1. Financial Statements 2
Item 2. Management's Discussion and Analysis 12
PART II. OTHER INFORMATION
Item 1. Legal Proceedings 24
Item 1A. Risk Factors 25
Item 2. Unregistered Sales of Equity Securities 26

PART I. FINANCIAL INFORMATION
Item 1. Financial Statements
Condensed consolidated balance sheets report $180 million in cash and equivalents.

Item 2. Management's Discussion and Analysis
Quarterly revenue grew 11% from higher enterprise demand across North America.
See Item 2.03 of our Form 8-K filed May 1 for credit facility terms.

PART II. OTHER INFORMATION
Item 1. Legal Proceedings
No material legal proceedings were pending as of quarter end.

Item 1A. Risk Factors
There have been no material changes to our risk factors from the prior 10-K.

Item 2. Unregistered Sales of Equity Securities
We repurchased 1.2 million shares under our buyback authorization.
"""

SAMPLE_10Q_CURRENT = """
FORM 10-Q
Table of Contents
PART I. FINANCIAL INFORMATION
Item 1. Financial Statements 2
Item 2. Management's Discussion and Analysis 12
PART II. OTHER INFORMATION
Item 1. Legal Proceedings 24
Item 1A. Risk Factors 25
Item 2. Unregistered Sales of Equity Securities 26

PART I. FINANCIAL INFORMATION
Item 1. Financial Statements
Condensed consolidated balance sheets report $210 million in cash and equivalents.

Item 2. Management's Discussion and Analysis
Quarterly revenue grew 6% as enterprise demand moderated in Europe.
See Item 2.03 of our Form 8-K filed August 2 for updated credit facility terms.

PART II. OTHER INFORMATION
Item 1. Legal Proceedings
A class action lawsuit alleging pricing violations was filed in July.

Item 1A. Risk Factors
Escalating tariff policies and export controls may adversely affect gross margins.

Item 2. Unregistered Sales of Equity Securities
We repurchased 0.8 million shares under our buyback authorization.
"""


class TestSecRedline(unittest.TestCase):
    def test_version_present(self) -> None:
        self.assertEqual(__version__, "0.1.0")

    def test_10k_redline_isolates_sections_drops_footers_and_pairs_modifications(self) -> None:
        result = compare_filings(SAMPLE_10K_PRIOR, SAMPLE_10K_CURRENT, form_type="10-K")
        self.assertTrue(result["comparable"])
        self.assertEqual(result["form_family"], "10-K")
        by_key = {s["section"]: s for s in result["sections"]}

        rf = by_key["risk_factors"]
        self.assertTrue(rf["section_located"])
        # Running footers & Table of Contents must NOT show up as added/removed noise
        all_rf_text = " ".join(
            rf["added"] + rf["removed"] + [m["after"] for m in rf["modified"]]
        )
        self.assertNotIn("Table of Contents", all_rf_text)
        self.assertNotIn("2025 Form 10-K", all_rf_text)
        self.assertNotIn("2026 Form 10-K", all_rf_text)
        # Lightly edited supply chain sentence should pair as modified
        self.assertTrue(
            any("tariff exposure" in m["after"] for m in rf["modified"]),
            f"Expected modified supply chain sentence, got: {rf}",
        )
        # Brand new sanctions/tariff sentence should appear as added
        self.assertTrue(any("export control sanctions" in s for s in rf["added"]))

        # Legal proceedings went from "None." to a patent infringement lawsuit
        lp = by_key["legal_proceedings"]
        self.assertTrue(lp["section_located"])
        self.assertTrue(any("patent infringement lawsuit" in s for s in lp["added"]))

        # Keyword delta should detect deterioration in MD&A and Risk Factors
        delta_summary = result["keyword_delta"]["summary"]
        self.assertLess(delta_summary["aggregate_delta_score"], 0.0)
        self.assertIn(delta_summary["overall_materiality"], ("MEDIUM", "HIGH"))

    def test_10q_part_disambiguation_and_8k_citation_guard(self) -> None:
        sections = extract_sections(SAMPLE_10Q_CURRENT, form_type="10-Q")
        self.assertIn("cash and equivalents", sections["financial_statements"] or "")
        self.assertNotIn("class action", sections["financial_statements"] or "")
        self.assertIn("class action lawsuit", sections["legal_proceedings"] or "")
        self.assertIn("Quarterly revenue grew 6%", sections["mda"] or "")
        # Item 2.03 citation inside MD&A must NOT truncate MD&A or hijack Item 2
        self.assertIn("credit facility terms", sections["mda"] or "")
        # Part II Item 2 (share repurchases) must NOT be mixed into MD&A
        self.assertNotIn("repurchased 0.8 million shares", sections["mda"] or "")

        diff = compare_filings(SAMPLE_10Q_PRIOR, SAMPLE_10Q_CURRENT, form_type="10-Q")
        self.assertTrue(diff["comparable"])
        self.assertEqual(diff["form_family"], "10-Q")
        by_key = {s["section"]: s for s in diff["sections"]}
        self.assertEqual(by_key["mda"]["section_label"], "MD&A (Part I, Item 2)")
        self.assertEqual(by_key["legal_proceedings"]["section_label"], "Legal Proceedings (Part II, Item 1)")
        self.assertTrue(by_key["legal_proceedings"]["section_located"])
        self.assertTrue(any("class action" in s for s in by_key["legal_proceedings"]["added"]))

    def test_fail_closed_on_unsupported_form_and_missing_section(self) -> None:
        bad = compare_filings(SAMPLE_10K_PRIOR, SAMPLE_10K_CURRENT, form_type="8-K")
        self.assertFalse(bad["comparable"])
        self.assertEqual(bad["sections"], [])

        toc_only = "Table of Contents\nItem 1A. Risk Factors 4\nItem 7. MD&A 22\n"
        self.assertIsNone(section_text(toc_only, "Item 1A"))
        partial = diff_sections(toc_only, SAMPLE_10K_CURRENT, form_type="10-K")
        for s in partial:
            self.assertFalse(s["section_located"])
            self.assertEqual(s["added"], [])

    def test_html_extraction_and_ixbrl_header_skip(self) -> None:
        long_risk = (
            "Tariff&nbsp;exposure increased materially in fiscal 2026 across our "
            "semiconductor and precision assembly supply chain, creating sustained "
            "margin uncertainty and potential shipment delays for enterprise hardware orders."
        )
        long_mda = (
            "Revenue grew 9% year over year driven by recurring enterprise analytics "
            "subscriptions and higher service attach rates across North America, "
            "partially offset by elevated tariff and component logistics expenses."
        )
        html_doc = (
            "<html><head><style>body{color:black}</style></head><body>"
            "<div>0000320193</div><div>2026-09-27</div>"
            "<div>UNITED STATES</div><div>SECURITIES AND EXCHANGE COMMISSION</div>"
            f"<div>Item 1A. Risk Factors</div><p>{long_risk}</p>"
            f"<div>Item 7. MD&amp;A</div><p>{long_mda}</p>"
            "</body></html>"
        )
        clean = html_to_clean_text(html_doc)
        self.assertNotIn("color:black", clean)
        self.assertIn("Tariff exposure increased materially in fiscal 2026", clean)
        blocks = lay_out(clean)
        self.assertTrue(len(blocks) >= 2)
        all_rendered = " ".join(b["text"] for sec in blocks for b in sec["blocks"])
        self.assertNotIn("0000320193", all_rendered)
        # Delta works identically on clean text
        deltas = compute_section_delta(SAMPLE_10K_PRIOR, SAMPLE_10K_CURRENT, "10-K")
        self.assertEqual(len(deltas), 5)

    def test_cli_diff_and_sections_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p1 = Path(tmp) / "prior.txt"
            p2 = Path(tmp) / "current.txt"
            p1.write_text(SAMPLE_10K_PRIOR, encoding="utf-8")
            p2.write_text(SAMPLE_10K_CURRENT, encoding="utf-8")

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli_main(["diff", str(p1), str(p2), "--form", "10-K", "--json"])
            self.assertEqual(rc, 0)
            payload = json.loads(buf.getvalue())
            self.assertTrue(payload["comparable"])
            self.assertGreater(payload["totals"]["added"], 0)

            buf2 = io.StringIO()
            with redirect_stdout(buf2):
                rc2 = cli_main(["sections", str(p2), "--form", "10-K", "--json"])
            self.assertEqual(rc2, 0)
            sec_payload = json.loads(buf2.getvalue())
            self.assertEqual(sec_payload["form_family"], "10-K")
            self.assertTrue(all(row["located"] for row in sec_payload["sections"]))


if __name__ == "__main__":
    unittest.main()
