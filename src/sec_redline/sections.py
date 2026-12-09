"""Form-aware SEC Item section isolation and deterministic keyword-delta scoring.

Everything here operates deterministically on the actual text of two SEC
filings (no LLM, no randomness).

Scope honesty:
- Each form family uses its own Item anchors (:data:`SECTION_ANCHORS`).
  A 10-K numbers Items once across the filing; a 10-Q restarts Item numbering
  in Part II (Part I, Item 2 is MD&A; Part II, Item 1A is Risk Factors;
  Part I, Item 1 is Financial Statements; Part II, Item 1 is Legal Proceedings).
- Table-of-contents lines are explicitly rejected so a filing whose body
  heading cannot be isolated never matches a TOC entry.
- Inline 8-K item citations (such as ``Item 2.03``) are ignored.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

SECTION_KEYWORDS: dict[str, dict[str, list[str]]] = {
    "risk_factors": {
        "negative": [
            "adverse", "risk", "uncertainty", "volatile", "decline", "loss",
            "litigation", "default", "impairment", "disruption", "cybersecurity",
            "pandemic", "recession", "inflation", "sanctions", "bankruptcy",
            "downgrade", "deterioration", "exposure", "contingent", "material weakness",
            "investigation", "enforcement", "regulatory", "geopolitical", "tariff",
        ],
        "positive": [
            "mitigate", "hedging", "diversified", "resilient", "improving",
            "insurance", "compliance", "remediated", "resolved", "stable",
            "favorable", "reduced risk", "strengthened", "secured", "protected",
        ],
    },
    "mda": {
        "negative": [
            "decreased", "decline", "lower", "reduced", "unfavorable", "headwind",
            "contraction", "slowdown", "weakness", "pressure", "shortfall",
            "impairment", "write-off", "restructuring", "cost increase",
            "margin compression", "supply constraint", "attrition",
        ],
        "positive": [
            "increased", "growth", "higher", "improved", "expanded", "favorable",
            "tailwind", "acceleration", "strength", "exceeded", "outperformed",
            "record", "efficiency", "margin expansion", "innovation", "investment",
            "acquisition", "partnership", "milestone", "breakthrough",
        ],
    },
    "business_description": {
        "negative": [
            "discontinued", "divested", "exit", "closure", "wind-down",
            "competitive pressure", "market share loss", "obsolescence",
            "dependent", "concentrated", "single source",
        ],
        "positive": [
            "expanded", "launched", "acquired", "entered", "new market",
            "diversified", "patent", "innovative", "market leader", "growing",
            "scalable", "recurring revenue", "backlog", "pipeline", "award",
        ],
    },
    "financial_statements": {
        "negative": [
            "net loss", "negative cash flow", "debt increase", "goodwill impairment",
            "going concern", "covenant violation", "credit downgrade",
            "accounts receivable increase", "inventory build", "deferred revenue decline",
        ],
        "positive": [
            "net income", "positive cash flow", "debt reduction", "revenue growth",
            "earnings growth", "margin improvement", "share repurchase",
            "dividend increase", "free cash flow", "book value increase",
        ],
    },
    "legal_proceedings": {
        "negative": [
            "lawsuit", "class action", "settlement", "fine", "penalty",
            "injunction", "subpoena", "SEC investigation", "DOJ", "indictment",
            "patent infringement", "antitrust", "whistleblower",
        ],
        "positive": [
            "dismissed", "resolved", "settled favorably", "no material impact",
            "insurance recovery", "acquitted", "compliance", "remediated",
        ],
    },
}


@dataclass(frozen=True)
class SectionAnchor:
    """Where one themed section sits in a form: its Item heading and optional Part."""

    item: str
    part: str | None = None

    @property
    def where(self) -> str:
        """``Item 7`` on a 10-K, ``Part I, Item 2`` on a 10-Q."""
        return f"Part {self.part}, {self.item}" if self.part else self.item


SECTION_ANCHORS: dict[str, dict[str, SectionAnchor]] = {
    "10-K": {
        "risk_factors": SectionAnchor("Item 1A"),
        "mda": SectionAnchor("Item 7"),
        "business_description": SectionAnchor("Item 1"),
        "financial_statements": SectionAnchor("Item 8"),
        "legal_proceedings": SectionAnchor("Item 3"),
    },
    "10-Q": {
        "risk_factors": SectionAnchor("Item 1A", "II"),
        "mda": SectionAnchor("Item 2", "I"),
        "financial_statements": SectionAnchor("Item 1", "I"),
        "legal_proceedings": SectionAnchor("Item 1", "II"),
    },
}

_SECTION_NAMES = {
    "risk_factors": "Risk Factors",
    "mda": "MD&A",
    "business_description": "Business Description",
    "financial_statements": "Financial Statements",
    "legal_proceedings": "Legal Proceedings",
}

_SECTION_WEIGHTS = {
    "risk_factors": 0.30,
    "mda": 0.30,
    "business_description": 0.15,
    "financial_statements": 0.15,
    "legal_proceedings": 0.10,
}

# Line-leading Item heading; excludes 8-K style dotted citations like "Item 2.03".
_HEADING_RE = re.compile(r"^\s*Item\s+(\d{1,2}[A-Z]?)(?!\.\d)\b", re.IGNORECASE)

# PART heading (e.g. "PART I. FINANCIAL INFORMATION", "Part II - Other Information").
_PART_RE = re.compile(r"^\s*PART\s+(IV|I{1,3})(?![A-Za-z0-9])(.*)$", re.IGNORECASE)
_PART_TITLE_RE = re.compile(
    r"^(?:(?:financial|other)\s+information)?\s*(?:\(continued\))?\s*$", re.IGNORECASE
)
_PART_LINE_MAX = 60

_PAGE_REF_RE = re.compile(r"^(?:[A-Z]{1,2}-)?\d{1,3}$|^[ivxl]{1,5}$")
_CONTENTS_SPAN_MAX = 1500
_CONTENTS_LINE_MAX = 200


@dataclass(frozen=True)
class _ItemHeading:
    offset: int
    label: str
    part: str


@dataclass
class _Sided:
    text: str
    located: bool


def form_family(form_type: str | None) -> str | None:
    """Return ``10-K`` or ``10-Q`` for periodic reports (including /A), else None."""
    base = (form_type or "").strip().upper().split("/")[0]
    if base.startswith("10-K"):
        return "10-K"
    if base.startswith("10-Q"):
        return "10-Q"
    return None


def section_anchors(form_type: str | None) -> dict[str, SectionAnchor]:
    """Return the section anchor map for ``form_type`` (defaults to 10-K)."""
    return SECTION_ANCHORS.get(form_family(form_type) or "10-K", SECTION_ANCHORS["10-K"])


def section_label(key: str, form_type: str | None = "10-K") -> str:
    """Human-readable section label (e.g. ``MD&A (Part I, Item 2)`` on a 10-Q)."""
    name = _SECTION_NAMES.get(key, key)
    anchor = section_anchors(form_type).get(key)
    return f"{name} ({anchor.where})" if anchor else f"{name} (whole filing)"


SECTION_LABELS = {key: section_label(key, "10-K") for key in _SECTION_NAMES}


def _part_heading(line: str) -> str | None:
    if len(line.strip()) > _PART_LINE_MAX:
        return None
    m = _PART_RE.match(line)
    if not m:
        return None
    title = re.sub(r"^[^A-Za-z0-9(]+", "", m.group(2))
    return m.group(1).upper() if _PART_TITLE_RE.match(title) else None


def _item_headings(text: str) -> list[_ItemHeading]:
    out: list[_ItemHeading] = []
    part = "I"
    prev_num: int | None = None
    offset = 0
    for line in text.split("\n"):
        m = _HEADING_RE.match(line)
        if m:
            label = m.group(1).upper()
            num_match = re.match(r"\d+", label)
            assert num_match is not None
            num = int(num_match.group())
            if prev_num is not None and prev_num >= 4 and num <= 2:
                part = "II" if part == "I" else "I"
            out.append(_ItemHeading(offset, f"Item {label}", part))
            prev_num = num
        else:
            numeral = _part_heading(line)
            if numeral is not None:
                part = numeral
                prev_num = None
        offset += len(line) + 1
    return out


def _is_contents_entry(span: str) -> bool:
    if len(span) > _CONTENTS_SPAN_MAX:
        return False
    first, _, rest = span.partition("\n")
    words = first.split()
    pages = int(len(words) > 2 and bool(_PAGE_REF_RE.match(words[-1])))
    for line in (ln.strip() for ln in rest.split("\n")):
        if not line or _part_heading(line) is not None:
            continue
        if _PAGE_REF_RE.match(line):
            pages += 1
        elif len(line) > _CONTENTS_LINE_MAX or line.endswith((".", "!", "?")):
            return False
    return pages > 0


def section_text(text: str, label: str, part: str | None = None) -> str | None:
    """Isolate the body span of ``label`` (e.g. ``Item 1A``) within ``text``.

    Selects the largest non-TOC span matching ``label`` (and ``part`` when
    specified, required for 10-Q filings where Item numbers restart in Part II).
    Returns None when the heading cannot be isolated outside a table of contents.
    """
    headings = _item_headings(text)
    best: tuple[int, int] | None = None
    best_len = -1
    for i, h in enumerate(headings):
        if h.label != label or (part is not None and h.part != part):
            continue
        end = headings[i + 1].offset if i + 1 < len(headings) else len(text)
        if _is_contents_entry(text[h.offset:end]):
            continue
        if end - h.offset > best_len:
            best_len = end - h.offset
            best = (h.offset, end)
    if best is None:
        return None
    return text[best[0]:best[1]]


def extract_sections(text: str, form_type: str = "10-K") -> dict[str, str | None]:
    """Extract all themed sections for ``form_type`` from filing text."""
    family = form_family(form_type)
    if family is None:
        return {}
    return {
        key: section_text(text, anchor.item, anchor.part)
        for key, anchor in SECTION_ANCHORS[family].items()
    }


def _sided_for_section(
    section_key: str, text1: str, text2: str, form_type: str | None = None
) -> tuple[_Sided, _Sided, bool]:
    anchor = section_anchors(form_type).get(section_key)
    s1 = section_text(text1, anchor.item, anchor.part) if anchor else None
    s2 = section_text(text2, anchor.item, anchor.part) if anchor else None
    if s1 is not None and s2 is not None:
        return _Sided(s1, True), _Sided(s2, True), True
    return _Sided(text1, False), _Sided(text2, False), False


def count_keyword(text: str, keyword: str) -> int:
    """Word-boundary, case-insensitive occurrence count of ``keyword``."""
    if not text or not keyword:
        return 0
    pattern = r"\b" + re.escape(keyword) + r"\b"
    return len(re.findall(pattern, text, flags=re.IGNORECASE))


def _freqs(text: str, keywords: list[str]) -> dict[str, int]:
    return {kw: count_keyword(text, kw) for kw in keywords}


def compute_section_delta(text1: str, text2: str, form_type: str | None = None) -> list[dict]:
    """Deterministic section-by-section keyword delta between two filings."""
    sections: list[dict] = []
    for section_key, keywords in SECTION_KEYWORDS.items():
        neg_kws = keywords["negative"]
        pos_kws = keywords["positive"]
        side1, side2, located = _sided_for_section(section_key, text1, text2, form_type)

        p1_neg = _freqs(side1.text, neg_kws)
        p1_pos = _freqs(side1.text, pos_kws)
        p2_neg = _freqs(side2.text, neg_kws)
        p2_pos = _freqs(side2.text, pos_kws)

        p1_total_neg = sum(p1_neg.values())
        p2_total_neg = sum(p2_neg.values())
        p1_total_pos = sum(p1_pos.values())
        p2_total_pos = sum(p2_pos.values())

        neg_delta = p2_total_neg - p1_total_neg
        pos_delta = p2_total_pos - p1_total_pos

        total_range = max(p1_total_neg + p1_total_pos + p2_total_neg + p2_total_pos, 1)
        raw_score = (pos_delta - neg_delta) / (total_range * 0.05)
        delta_score = max(-100.0, min(100.0, round(raw_score, 1)))

        increased_negative = [kw for kw in neg_kws if p2_neg[kw] > p1_neg[kw] and p2_neg[kw] > 0]
        decreased_negative = [kw for kw in neg_kws if p2_neg[kw] < p1_neg[kw] and p1_neg[kw] > 0]
        increased_positive = [kw for kw in pos_kws if p2_pos[kw] > p1_pos[kw] and p2_pos[kw] > 0]
        decreased_positive = [kw for kw in pos_kws if p2_pos[kw] < p1_pos[kw] and p1_pos[kw] > 0]

        new_themes = [kw for kw in neg_kws if p1_neg[kw] == 0 and p2_neg[kw] > 2]
        removed_themes = [kw for kw in neg_kws if p1_neg[kw] > 2 and p2_neg[kw] == 0]

        abs_score = abs(delta_score)
        if abs_score >= 40:
            materiality = "HIGH"
        elif abs_score >= 15:
            materiality = "MEDIUM"
        else:
            materiality = "LOW"

        sections.append({
            "section": section_key,
            "section_label": section_label(section_key, form_type),
            "section_located": located,
            "delta_score": delta_score,
            "materiality": materiality,
            "period1_stats": {
                "negative_keyword_count": p1_total_neg,
                "positive_keyword_count": p1_total_pos,
            },
            "period2_stats": {
                "negative_keyword_count": p2_total_neg,
                "positive_keyword_count": p2_total_pos,
            },
            "keyword_changes": {
                "increased_negative": increased_negative[:8],
                "decreased_negative": decreased_negative[:8],
                "increased_positive": increased_positive[:8],
                "decreased_positive": decreased_positive[:8],
            },
            "new_risk_themes": new_themes[:5],
            "removed_risk_themes": removed_themes[:5],
        })

    return sections


def aggregate_sections(sections: list[dict]) -> dict:
    """Roll section keyword deltas into a weighted aggregate score and materiality."""
    weighted_sum = 0.0
    total_weight = 0.0
    for s in sections:
        w = _SECTION_WEIGHTS.get(s["section"], 0.1)
        weighted_sum += s["delta_score"] * w
        total_weight += w
    aggregate_score = round(weighted_sum / max(total_weight, 0.01), 1)

    high_count = sum(1 for s in sections if s["materiality"] == "HIGH")
    med_count = sum(1 for s in sections if s["materiality"] == "MEDIUM")
    if high_count >= 2 or abs(aggregate_score) >= 40:
        overall = "HIGH"
    elif high_count >= 1 or med_count >= 2 or abs(aggregate_score) >= 15:
        overall = "MEDIUM"
    else:
        overall = "LOW"

    all_new: list[str] = []
    all_removed: list[str] = []
    for s in sections:
        all_new.extend(s.get("new_risk_themes", []))
        all_removed.extend(s.get("removed_risk_themes", []))

    return {
        "aggregate_delta_score": aggregate_score,
        "overall_materiality": overall,
        "new_risk_themes": sorted(set(all_new))[:10],
        "removed_risk_themes": sorted(set(all_removed))[:10],
    }
