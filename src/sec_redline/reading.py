"""Filing layout, iXBRL hidden-header skipping, paragraph reflow, and page-footer detection."""

from __future__ import annotations

import re
from collections import defaultdict

from sec_redline.sections import _HEADING_RE

MIN_SECTION_CHARS = 200
_CONTENTS_RUN = 4
_PROSE_LINE = 80
_MAX_HEADING_CHARS = 200
_MAX_TITLE_CHARS = 150
_MAX_SUBHEAD_CHARS = 100
_PAGE_REPEATS = 3

_PAGE_NUMBER_RE = re.compile(r"^(?:[A-Z]-)?[0-9]{1,3}$")
_WORD_RE = re.compile(r"[A-Za-z]{3,}")
_COVER_RE = re.compile(r"^(?:UNITED STATES\s+)?SECURITIES AND EXCHANGE COMMISSION$", re.IGNORECASE)
_PART_RE = re.compile(r"^\s*PART\s+(?:I{1,3}|IV)\b", re.IGNORECASE)
_BARE_LABEL_RE = re.compile(r"^\s*Item\s+\d{1,2}[A-Z]?\s*[.:\-]?\s*$", re.IGNORECASE)
_FIGURE_RE = re.compile(r"^(?:\$?\(?\$?-?\d(?:[\d,]*\d)?(?:\.\d+)?\)?%?|[-\u2013\u2014])$")

_CLOSED = ".?!:;"
_CONTINUES = ",.;:)]%\u00ae\u2122\u00a9\u2019\u201d"
_OPEN_ENDS = ",-\u00ae\u2122"
_BULLETS = frozenset({"\u2022", "\u25cf", "\u25e6", "\u25aa", "\u25a0", "o"})


def _is_machine_line(line: str) -> bool:
    tokens = line.split()
    return len(tokens) <= 1 or all(t.startswith(("http://", "https://")) for t in tokens)


def reading_start(lines: list[str]) -> int:
    """Skip leading hidden inline-XBRL machine headers up to the SEC cover page."""
    for i, line in enumerate(lines):
        if not _COVER_RE.match(line.strip()):
            continue
        start = i - 1 if i > 0 and lines[i - 1].strip().upper() == "UNITED STATES" else i
        skipped = lines[:start]
        machine = sum(1 for ln in skipped if _is_machine_line(ln))
        return start if not skipped or machine >= 0.9 * len(skipped) else 0
    return 0


def _heading_title(lines: list[str], i: int) -> tuple[str, int]:
    title = lines[i].strip()
    if _BARE_LABEL_RE.match(title) and i + 1 < len(lines):
        nxt = lines[i + 1].strip()
        if nxt and len(nxt) <= _MAX_TITLE_CHARS and not _HEADING_RE.match(nxt):
            return f"{title} {nxt}", 2
    return title, 1


def _item_headings(lines: list[str]) -> list[tuple[int, str, str, int]]:
    found: list[tuple[int, str]] = []
    for i, line in enumerate(lines):
        if len(line) > _MAX_HEADING_CHARS:
            continue
        m = _HEADING_RE.match(line)
        if m:
            found.append((i, f"Item {m.group(1).upper()}"))
    spans: list[int] = []
    for n, (i, _label) in enumerate(found):
        end = found[n + 1][0] if n + 1 < len(found) else len(lines)
        spans.append(sum(len(ln) + 1 for ln in lines[i:end]))
    short = [span < MIN_SECTION_CHARS for span in spans]
    contents_tail: set[int] = set()
    n = 0
    while n < len(found):
        if not short[n]:
            n += 1
            continue
        run_start = n
        while n < len(found) and short[n]:
            n += 1
        if n - run_start >= _CONTENTS_RUN and n < len(found) and found[n][1] != found[run_start][1]:
            contents_tail.add(n)
    kept: list[tuple[int, str, str, int]] = []
    for n, (i, label) in enumerate(found):
        if short[n] or n in contents_tail:
            continue
        title, taken = _heading_title(lines, i)
        kept.append((i, label, title, taken))
    return kept


def _lower_word(line: str) -> bool:
    word = line.split(maxsplit=1)[0]
    return word[0].islower() and not any(c.isupper() for c in word)


def split_figures(paragraph: str) -> tuple[str, list[str]] | None:
    """Split a tabular row into ``(label, figures)``, or return None for prose."""
    tokens = paragraph.split()
    n = len(tokens)
    while n > 0 and _FIGURE_RE.match(tokens[n - 1]):
        n -= 1
    figures = tokens[n:]
    label = " ".join(tokens[:n])
    if len(figures) < 2 or len(label) > _PROSE_LINE or all(not any(c.isdigit() for c in f) for f in figures):
        return None
    return label, figures


def _joins(prev: str, line: str) -> tuple[bool, str]:
    if _HEADING_RE.match(line) or _PART_RE.match(line):
        return False, ""
    first = line[0]
    last = prev[-1]
    if prev in _BULLETS:
        return True, " "
    if first in _CONTINUES:
        return True, ""
    if last in "$(":
        return True, ""
    if _lower_word(line):
        return True, " "
    if last in _CLOSED:
        return False, ""
    if first.isdigit() or first in "$(":
        return True, " "
    if (
        len(prev) >= _PROSE_LINE
        and (last.isalnum() or last in _OPEN_ENDS)
        and not prev.isupper()
        and not _HEADING_RE.match(prev)
        and split_figures(prev) is None
    ):
        return True, " "
    return False, ""


def paragraphs(lines: list[str]) -> list[str]:
    """Rejoin style-split and page-broken filing lines into logical paragraphs."""
    out: list[str] = []
    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        if out:
            joined, sep = _joins(out[-1], line)
            if joined:
                out[-1] = f"{out[-1]}{sep}{line}"
                continue
        out.append(line)
    return out


def _page_key(paragraph: str) -> tuple[str, str] | None:
    if len(paragraph) > _PROSE_LINE:
        return None
    number = paragraph.split()[-1]
    if not _PAGE_NUMBER_RE.match(number):
        return None
    if number != paragraph and not _WORD_RE.search(paragraph):
        return None
    return re.sub(r"\d+", "#", paragraph), number


def _blocks(paras: list[str], footers: set[str]) -> list[dict]:
    out: list[dict] = []
    for n, para in enumerate(paras):
        row = split_figures(para)
        page = _page_key(para)
        nxt = paras[n + 1] if n + 1 < len(paras) else ""
        if row is not None:
            out.append({"kind": "figures", "text": row[0], "figures": row[1]})
        elif page is not None and page[0] in footers:
            out.append({"kind": "page", "text": para, "figures": []})
        elif _HEADING_RE.match(para) or _PART_RE.match(para) or (
            len(para) <= _MAX_SUBHEAD_CHARS
            and para[-1] not in _CLOSED
            and not para[0].islower()
            and _WORD_RE.search(para) is not None
            and len(nxt) >= _PROSE_LINE
            and split_figures(nxt) is None
        ):
            out.append({"kind": "heading", "text": para, "figures": []})
        else:
            out.append({"kind": "text", "text": para, "figures": []})
    return out


def lay_out(text: str) -> list[dict]:
    """Lay out a filing into opening pages and Item sections with typed blocks."""
    lines = text.split("\n")
    lines = lines[reading_start(lines):]
    headings = _item_headings(lines)
    spans: list[tuple[str | None, str, list[str]]] = []
    first = headings[0][0] if headings else len(lines)
    opening = paragraphs(lines[:first])
    if opening:
        spans.append((None, "Opening pages", opening))
    for n, (i, label, title, taken) in enumerate(headings):
        end = headings[n + 1][0] if n + 1 < len(headings) else len(lines)
        spans.append((label, title, paragraphs(lines[i + taken:end])))
    numbers: dict[str, set[str]] = defaultdict(set)
    for _label, _title, paras in spans:
        for para in paras:
            page = _page_key(para)
            if page is not None:
                numbers[page[0]].add(page[1])
    footers = {key for key, seen in numbers.items() if len(seen) >= _PAGE_REPEATS}
    return [
        {"label": label, "title": title, "blocks": _blocks(paras, footers)}
        for label, title, paras in spans
    ]
