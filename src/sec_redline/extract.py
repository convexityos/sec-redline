"""Pure-stdlib HTML to clean plain text extraction for SEC EDGAR filings."""

from __future__ import annotations

import html as html_lib
import re
from html.parser import HTMLParser

#: Default upper bound for extracted clean text characters.
MAX_CLEAN_TEXT_CHARS = 500_000

_DROP_TAGS = frozenset({"script", "style", "head", "noscript"})
_BLOCK_TAGS = frozenset({
    "address", "article", "aside", "blockquote", "br", "caption", "dd", "div",
    "dl", "dt", "fieldset", "figcaption", "figure", "footer", "form", "h1",
    "h2", "h3", "h4", "h5", "h6", "header", "hr", "li", "main", "nav", "ol",
    "p", "pre", "section", "table", "tbody", "td", "tfoot", "th", "thead",
    "tr", "ul",
})
_HTML_SNIFF_RE = re.compile(r"<(?:!doctype|html|body|div|p|table|span|ix:)\b", re.IGNORECASE)


class _CleanTextParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=False)
        self._drop_depth = 0
        self._chunks: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t in _DROP_TAGS:
            self._drop_depth += 1
            return
        if self._drop_depth == 0 and t in _BLOCK_TAGS:
            self._chunks.append("\n")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in _DROP_TAGS:
            if self._drop_depth > 0:
                self._drop_depth -= 1
            return
        if self._drop_depth == 0 and t in _BLOCK_TAGS:
            self._chunks.append("\n")

    def handle_data(self, data: str) -> None:
        if self._drop_depth == 0:
            self._chunks.append(data)

    def handle_entityref(self, name: str) -> None:
        if self._drop_depth == 0:
            self._chunks.append(html_lib.unescape(f"&{name};"))

    def handle_charref(self, name: str) -> None:
        if self._drop_depth == 0:
            self._chunks.append(html_lib.unescape(f"&#{name};"))

    def text(self) -> str:
        return "".join(self._chunks)


def looks_like_html(raw: str) -> bool:
    """Return True if ``raw`` appears to be an HTML/iXBRL SEC filing."""
    return bool(_HTML_SNIFF_RE.search(raw[:4096]))


def html_to_clean_text(raw_html: str, *, max_chars: int | None = MAX_CLEAN_TEXT_CHARS) -> str:
    """Strip an EDGAR HTML/iXBRL filing to line-preserved plain text.

    Drops script/style/head/noscript payloads, replaces non-breaking spaces,
    collapses intra-line whitespace, and preserves block boundaries as single
    newlines so Item-heading isolation downstream has line structure to anchor on.
    """
    if not raw_html:
        return ""
    parser = _CleanTextParser()
    parser.feed(raw_html)
    parser.close()
    text = parser.text().replace("\u00a0", " ")
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in text.splitlines()]
    cleaned = "\n".join(ln for ln in lines if ln)
    if max_chars is not None and len(cleaned) > max_chars:
        cleaned = cleaned[:max_chars]
    return cleaned


def normalize_filing_text(raw: str, *, max_chars: int | None = MAX_CLEAN_TEXT_CHARS) -> str:
    """Accept either raw EDGAR HTML or pre-extracted plain text."""
    if looks_like_html(raw):
        return html_to_clean_text(raw, max_chars=max_chars)
    text = raw.replace("\r\n", "\n").replace("\r", "\n").replace("\u00a0", " ")
    if max_chars is not None and len(text) > max_chars:
        text = text[:max_chars]
    return text
