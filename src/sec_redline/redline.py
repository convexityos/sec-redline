"""Deterministic sentence-level redlining between two SEC filings."""

from __future__ import annotations

import re
from collections import defaultdict
from difflib import SequenceMatcher

from sec_redline.extract import normalize_filing_text
from sec_redline.reading import (
    _PAGE_NUMBER_RE,
    _PAGE_REPEATS,
    _page_key,
    paragraphs,
    reading_start,
)
from sec_redline.sections import (
    SECTION_ANCHORS,
    aggregate_sections,
    compute_section_delta,
    form_family,
    section_label,
    section_text,
)

_SECTIONS: dict[str, list[tuple[str, str, str | None]]] = {
    family: [(key, anchor.item, anchor.part) for key, anchor in anchors.items()]
    for family, anchors in SECTION_ANCHORS.items()
}

_MIN_SENTENCE_CHARS = 3
_MODIFIED_SIMILARITY = 0.5
_MAX_PAIR_CELLS = 2500
_MAX_SENTENCES = 3000
_DISPLAY_CAP = 200

_SENT_SPLIT_RE = re.compile(
    r'(?<=[.!?])\s+(?=["(A-Z0-9' + chr(0x201C) + chr(0x2018) + r"])"
)
_WS_RE = re.compile(r"\s+")
_CONTENTS_LINK_RE = re.compile(
    r"^(?:return\s+to\s+|back\s+to\s+)?table\s+of\s+contents$", re.IGNORECASE
)


def _clean_sentence(raw: str) -> str | None:
    s = _WS_RE.sub(" ", raw).strip()
    if len(s) < _MIN_SENTENCE_CHARS:
        return None
    if not any(ch.isalpha() for ch in s):
        return None
    return s


def split_sentences(text: str, *, max_sentences: int = _MAX_SENTENCES) -> list[str]:
    """Deterministically split section text into display sentences."""
    out: list[str] = []
    for line in text.split("\n"):
        line = line.strip()
        if not line:
            continue
        for part in _SENT_SPLIT_RE.split(line):
            cleaned = _clean_sentence(part)
            if cleaned is not None:
                out.append(cleaned)
                if len(out) >= max_sentences:
                    return out
    return out


def _running_footers(text: str) -> set[str]:
    numbers: dict[str, set[str]] = defaultdict(set)
    for raw in text.split("\n"):
        line = raw.strip()
        if not line:
            continue
        page = _page_key(line)
        if page is not None and page[1] != line:
            numbers[page[0]].add(page[1])
    return {key for key, seen in numbers.items() if len(seen) >= _PAGE_REPEATS}


def _drop_furniture(lines: list[str], footers: set[str]) -> list[str]:
    def furniture(line: str) -> bool:
        if _CONTENTS_LINK_RE.match(line):
            return True
        page = _page_key(line)
        return page is not None and page[1] != line and page[0] in footers

    marks = [furniture(line) for line in lines]
    kept: list[str] = []
    for i, line in enumerate(lines):
        if marks[i]:
            continue
        if _PAGE_NUMBER_RE.match(line) and (
            (i > 0 and marks[i - 1]) or (i + 1 < len(lines) and marks[i + 1])
        ):
            continue
        kept.append(line)
    return kept


def _reflow_section(section: str, footers: set[str]) -> str:
    lines = [line.strip() for line in section.split("\n")]
    lines = _drop_furniture([line for line in lines if line], footers)
    return "\n".join(paragraphs(lines))


def _pair_modifications(
    a_disp: list[str],
    a_key: list[str],
    b_disp: list[str],
    b_key: list[str],
    *,
    similarity_threshold: float = _MODIFIED_SIMILARITY,
) -> tuple[list[dict], list[str], list[str]]:
    """Greedy, order-stable pairing of edited sentences within a replace block."""
    if not a_key or not b_key:
        return [], list(a_disp), list(b_disp)
    if len(a_key) * len(b_key) > _MAX_PAIR_CELLS:
        return [], list(a_disp), list(b_disp)

    used_a: set[int] = set()
    pairs: list[dict] = []
    leftover_added: list[str] = []
    sm = SequenceMatcher(None)
    for bi, bk in enumerate(b_key):
        best_ai = -1
        best_ratio = 0.0
        sm.set_seq2(bk)
        for ai, ak in enumerate(a_key):
            if ai in used_a:
                continue
            sm.set_seq1(ak)
            if sm.real_quick_ratio() <= best_ratio or sm.quick_ratio() <= best_ratio:
                continue
            ratio = sm.ratio()
            if ratio > best_ratio:
                best_ratio = ratio
                best_ai = ai
        if best_ai >= 0 and best_ratio >= similarity_threshold:
            used_a.add(best_ai)
            pairs.append({
                "before": a_disp[best_ai],
                "after": b_disp[bi],
                "similarity": round(best_ratio, 3),
            })
        else:
            leftover_added.append(b_disp[bi])
    leftover_removed = [a_disp[ai] for ai in range(len(a_disp)) if ai not in used_a]
    return pairs, leftover_removed, leftover_added


def diff_section(
    prior_text: str,
    current_text: str,
    *,
    display_cap: int = _DISPLAY_CAP,
    similarity_threshold: float = _MODIFIED_SIMILARITY,
) -> dict:
    """Sentence-level redline of one already-isolated section's text."""
    prior_sents = split_sentences(prior_text)
    current_sents = split_sentences(current_text)
    prior_keys = [s.lower() for s in prior_sents]
    current_keys = [s.lower() for s in current_sents]

    added: list[str] = []
    removed: list[str] = []
    modified: list[dict] = []
    unchanged = 0

    sm = SequenceMatcher(a=prior_keys, b=current_keys, autojunk=False)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            unchanged += i2 - i1
        elif tag == "insert":
            added.extend(current_sents[j1:j2])
        elif tag == "delete":
            removed.extend(prior_sents[i1:i2])
        elif tag == "replace":
            pairs, leftover_removed, leftover_added = _pair_modifications(
                prior_sents[i1:i2],
                prior_keys[i1:i2],
                current_sents[j1:j2],
                current_keys[j1:j2],
                similarity_threshold=similarity_threshold,
            )
            modified.extend(pairs)
            removed.extend(leftover_removed)
            added.extend(leftover_added)

    counts = {
        "added": len(added),
        "removed": len(removed),
        "modified": len(modified),
        "unchanged": unchanged,
    }
    truncated = (
        len(added) > display_cap
        or len(removed) > display_cap
        or len(modified) > display_cap
    )
    return {
        "added": added[:display_cap],
        "removed": removed[:display_cap],
        "modified": modified[:display_cap],
        "counts": counts,
        "truncated": truncated,
    }


def _strip_leading_ixbrl(text: str) -> str:
    lines = text.split("\n")
    start = reading_start(lines)
    return "\n".join(lines[start:]) if start > 0 else text


def diff_sections(
    prior_text: str,
    current_text: str,
    form_type: str = "10-K",
    *,
    display_cap: int = _DISPLAY_CAP,
) -> list[dict]:
    """Section-by-section sentence redline of two filings' text (HTML or plain text).

    Sections that cannot be isolated on both sides return ``section_located: False``
    with empty buckets rather than diffing whole documents together.
    """
    prior_clean = _strip_leading_ixbrl(normalize_filing_text(prior_text))
    current_clean = _strip_leading_ixbrl(normalize_filing_text(current_text))
    family = form_family(form_type) or "10-K"
    prior_footers = _running_footers(prior_clean)
    current_footers = _running_footers(current_clean)

    out: list[dict] = []
    for key, item, part in _SECTIONS[family]:
        prior_section = section_text(prior_clean, item, part)
        current_section = section_text(current_clean, item, part)
        located = prior_section is not None and current_section is not None
        label = section_label(key, family)
        if not located:
            out.append({
                "section": key,
                "section_label": label,
                "section_located": False,
                "added": [],
                "removed": [],
                "modified": [],
                "counts": {"added": 0, "removed": 0, "modified": 0, "unchanged": 0},
                "truncated": False,
            })
            continue
        assert prior_section is not None and current_section is not None
        result = diff_section(
            _reflow_section(prior_section, prior_footers),
            _reflow_section(current_section, current_footers),
            display_cap=display_cap,
        )
        result["section"] = key
        result["section_label"] = label
        result["section_located"] = True
        out.append(result)
    return out


def compare_filings(
    prior_filing: str,
    current_filing: str,
    form_type: str = "10-K",
    *,
    include_keyword_delta: bool = True,
    display_cap: int = _DISPLAY_CAP,
) -> dict:
    """High-level fail-closed comparison between two SEC periodic filings.

    Refuses unsupported form families (anything outside 10-K and 10-Q) with
    ``comparable: False`` instead of mislabeling sections.
    """
    family = form_family(form_type)
    if family is None:
        return {
            "comparable": False,
            "reason": f"Unsupported form type '{form_type}'. Only 10-K and 10-Q families are supported.",
            "form_family": None,
            "sections": [],
            "totals": {"added": 0, "removed": 0, "modified": 0, "unchanged": 0},
        }

    prior_clean = _strip_leading_ixbrl(normalize_filing_text(prior_filing))
    current_clean = _strip_leading_ixbrl(normalize_filing_text(current_filing))
    sections = diff_sections(prior_clean, current_clean, family, display_cap=display_cap)

    totals = {
        "added": sum(s["counts"]["added"] for s in sections),
        "removed": sum(s["counts"]["removed"] for s in sections),
        "modified": sum(s["counts"]["modified"] for s in sections),
        "unchanged": sum(s["counts"]["unchanged"] for s in sections),
    }

    payload: dict = {
        "comparable": True,
        "form_family": family,
        "sections": sections,
        "totals": totals,
    }
    if include_keyword_delta:
        deltas = compute_section_delta(prior_clean, current_clean, family)
        payload["keyword_delta"] = {
            "summary": aggregate_sections(deltas),
            "sections": deltas,
        }
    return payload
