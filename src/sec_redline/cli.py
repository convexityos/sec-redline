"""Command-line interface for sec-redline."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from sec_redline import __version__
from sec_redline.extract import normalize_filing_text
from sec_redline.reading import reading_start
from sec_redline.redline import compare_filings
from sec_redline.sections import extract_sections, form_family, section_label


def _read_text(path_str: str) -> str:
    return Path(path_str).read_text(encoding="utf-8", errors="replace")


def _print_diff_human(result: dict) -> None:
    if not result["comparable"]:
        print(f"Not comparable: {result.get('reason', 'unknown reason')}", file=sys.stderr)
        return
    t = result["totals"]
    print(
        f"Form {result['form_family']} Redline: "
        f"+{t['added']} added, -{t['removed']} removed, "
        f"~{t['modified']} modified, {t['unchanged']} unchanged"
    )
    if "keyword_delta" in result:
        s = result["keyword_delta"]["summary"]
        print(
            f"Keyword Delta: {s['aggregate_delta_score']:+.1f} "
            f"(materiality={s['overall_materiality']})"
        )
    for sec in result["sections"]:
        c = sec["counts"]
        status = (
            f"+{c['added']} -{c['removed']} ~{c['modified']} ={c['unchanged']}"
            if sec["section_located"]
            else "NOT LOCATED ON BOTH FILINGS"
        )
        print(f"\n== {sec['section_label']} [{status}] ==")
        for m in sec["modified"][:10]:
            print(f"  [~ {m['similarity']:.2f}] - {m['before']}")
            print(f"           + {m['after']}")
        for a in sec["added"][:10]:
            print(f"  [+] {a}")
        for r in sec["removed"][:10]:
            print(f"  [-] {r}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="sec-redline",
        description="Deterministic, zero-LLM SEC 10-K/10-Q section isolator and sentence redliner.",
    )
    parser.add_argument("--version", action="version", version=f"sec-redline {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p_diff = sub.add_parser("diff", help="Redline two SEC filings (HTML or plain text).")
    p_diff.add_argument("prior", help="Path to the older baseline filing.")
    p_diff.add_argument("current", help="Path to the newer comparison filing.")
    p_diff.add_argument("--form", default="10-K", help="Form type: 10-K or 10-Q (default: 10-K).")
    p_diff.add_argument("--no-delta", action="store_true", help="Omit keyword-delta summary.")
    p_diff.add_argument("--json", action="store_true", help="Emit structured JSON.")

    p_sec = sub.add_parser("sections", help="Inspect isolated Item sections in one filing.")
    p_sec.add_argument("filing", help="Path to an SEC filing (HTML or plain text).")
    p_sec.add_argument("--form", default="10-K", help="Form type: 10-K or 10-Q (default: 10-K).")
    p_sec.add_argument("--json", action="store_true", help="Emit structured JSON.")

    args = parser.parse_args(argv)

    if args.command == "diff":
        result = compare_filings(
            _read_text(args.prior),
            _read_text(args.current),
            form_type=args.form,
            include_keyword_delta=not args.no_delta,
        )
        if args.json:
            print(json.dumps(result, indent=2))
        else:
            _print_diff_human(result)
        return 0 if result["comparable"] else 2

    if args.command == "sections":
        family = form_family(args.form)
        if family is None:
            print(f"Unsupported form type '{args.form}'. Use 10-K or 10-Q.", file=sys.stderr)
            return 2
        clean = normalize_filing_text(_read_text(args.filing))
        lines = clean.split("\n")
        start = reading_start(lines)
        clean = "\n".join(lines[start:]) if start > 0 else clean
        found = extract_sections(clean, family)
        report = [
            {
                "section": key,
                "label": section_label(key, family),
                "located": text is not None,
                "chars": len(text) if text is not None else 0,
            }
            for key, text in found.items()
        ]
        if args.json:
            print(json.dumps({"form_family": family, "sections": report}, indent=2))
        else:
            print(f"Form {family} sections:")
            for row in report:
                state = f"{row['chars']} chars" if row["located"] else "not located"
                print(f"  - {row['label']}: {state}")
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
