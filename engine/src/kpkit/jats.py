"""Articles in JATS XML, the format open archives such as PubMed Central use, as plain text with their tables.

A web page or a PDF of an article often loses the tables or runs their cells together, and the results are often
only in the tables. Here each row is one line with " | " between the cells.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET

# Parts that are not the article's own text.
SKIP = {"ref-list", "sub-article", "response", "processing-meta", "journal-meta", "contrib-group", "aff", "permissions", "custom-meta-group",
        "article-id", "pub-date", "history", "kwd-group", "funding-group", "counts", "object-id", "tex-math", "volume", "issue", "fpage", "lpage",
        "elocation-id", "pub-history", "author-notes", "article-categories", "related-article", "self-uri"}
INLINE = {"italic", "bold", "sup", "sub", "xref", "ext-link", "uri", "email", "sc", "underline", "monospace", "roman", "sans-serif", "strike",
          "styled-content", "named-content", "inline-formula", "abbrev", "break", "fn-ref", "institution", "year", "surname", "given-names",
          "inline-graphic", "target", "milestone-start", "milestone-end", "overline", "private-char", "chem-struct", "date-in-citation"}


def is_jats(text: str) -> bool:
    return bool(re.search(r"<(pmc-articleset|article)[\s>]", text[:3000])) and "<html" not in text[:3000].lower()


def _name(el: ET.Element) -> str:
    return el.tag.rsplit("}", 1)[-1] if isinstance(el.tag, str) else ""


def _text(el: ET.Element) -> str:
    """All text in an element, without the parts in SKIP, such as a formula's LaTeX source."""
    return (el.text or "") + "".join(("" if _name(c) in SKIP else _text(c)) + (c.tail or "") for c in el)


def _inline(el: ET.Element) -> str:
    return re.sub(r"\s+", " ", _text(el)).strip()


def _table(el: ET.Element) -> list[str]:
    """One line per row. A cell that spans columns or rows leaves the others empty, so that the columns line up."""
    rows, down = [], {}  # down: column -> how many more rows a cell above covers
    for tr in (e for e in el.iter() if _name(e) == "tr"):
        row: list[str] = []
        cells = [c for c in tr if _name(c) in ("td", "th")]
        while cells or down.get(len(row)):
            if down.get(len(row)):
                down[len(row)] -= 1
                row.append("")
                continue
            c = cells.pop(0)
            wide, tall = (int(v) if (v := c.get(k, "1")).isdigit() else 1 for k in ("colspan", "rowspan"))
            for i in range(min(wide, 100)):
                down[len(row)] = tall - 1
                row.append(_inline(c) if i == 0 else "")
        rows.append(" | ".join(row))
    return rows


def _walk(el: ET.Element, out: list[str], depth: int) -> None:
    """Blocks become lines of their own. Running text, also around a list inside a paragraph, is kept together."""
    n = _name(el)
    if n in SKIP:
        return
    if n == "table":
        out.extend(["", *_table(el), ""])
        return
    if n == "title":
        out.extend(["", "#" * min(depth + 1, 6) + " " + _inline(el)])
        return
    run = el.text or ""

    def flush() -> None:
        if text := re.sub(r"\s+", " ", run).strip():
            out.append(text)

    for child in el:
        name = _name(child)
        if name in SKIP:
            run += child.tail or ""
        elif name in INLINE:
            run += _text(child) + (child.tail or "")
        else:
            flush()
            _walk(child, out, depth + (n in ("sec", "abstract", "body")))
            run = child.tail or ""
    flush()
    if n == "p":
        out.append("")


def doi(text: str) -> str | None:
    """The article's own DOI (not those in its reference list)."""
    m = re.search(r'<article-id[^>]*pub-id-type="doi"[^>]*>([^<]+)<', text)
    return m.group(1).strip() if m else None


def jats_to_text(xml: str) -> tuple[str, bool]:
    """The article's text, and whether the full text is there (an archive may give only the title and abstract)."""
    root = ET.fromstring(xml)
    article = root if _name(root) == "article" else next((e for e in root.iter() if _name(e) == "article"), None)
    if article is None:
        raise ValueError("filen innehåller ingen artikel")
    out: list[str] = []
    _walk(article, out, 0)
    has_body = any(_name(c) == "body" and _inline(c) for c in article)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip() + "\n", has_body
