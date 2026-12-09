"""Deterministic, zero-LLM SEC 10-K and 10-Q section isolator, sentence redliner, and keyword-delta scorer."""

from sec_redline.extract import html_to_clean_text, looks_like_html, normalize_filing_text
from sec_redline.reading import lay_out, paragraphs, reading_start, split_figures
from sec_redline.redline import compare_filings, diff_section, diff_sections, split_sentences
from sec_redline.sections import (
    SECTION_ANCHORS,
    SECTION_KEYWORDS,
    SECTION_LABELS,
    SectionAnchor,
    aggregate_sections,
    compute_section_delta,
    count_keyword,
    extract_sections,
    form_family,
    section_anchors,
    section_label,
    section_text,
)

__version__ = "0.1.0"

__all__ = [
    "SECTION_ANCHORS",
    "SECTION_KEYWORDS",
    "SECTION_LABELS",
    "SectionAnchor",
    "__version__",
    "aggregate_sections",
    "compare_filings",
    "compute_section_delta",
    "count_keyword",
    "diff_section",
    "diff_sections",
    "extract_sections",
    "form_family",
    "html_to_clean_text",
    "lay_out",
    "looks_like_html",
    "normalize_filing_text",
    "paragraphs",
    "reading_start",
    "section_anchors",
    "section_label",
    "section_text",
    "split_figures",
    "split_sentences",
]
