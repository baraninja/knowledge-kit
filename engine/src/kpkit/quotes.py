"""Check that every quote in the facts is found in a local text copy of its source (`kp verify-quotes`).

A source's copy is the plain-text file named by `snapshot` in sources.yaml, or snapshots/<id>.txt. Text from a
PDF or a web page differs from the quote in small ways, so both are normalised before they are compared:
Unicode forms and ligatures, soft hyphens and zero-width characters, typographic quotes and dashes, words
split by a hyphen at a line break, and all runs of white space. A quote that leaves something out with an
ellipsis (… or ... or […]) matches when its parts are found in order. A quote that runs across a page break
in text from a PDF matches although the copy has the page number between the two pages.

`content_hash` in sources.yaml records the hash of the normalised copy when the source was read. A copy whose
hash differs has changed since then, and the facts that cite it should be checked again.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from pathlib import Path
from typing import Any

from .loader import Package

SNAPSHOT_DIR = "snapshots"
_INVISIBLE = dict.fromkeys(map(ord, "­​‌‍⁠﻿"), None)
_PUNCT = str.maketrans({"‘": "'", "’": "'", "‚": "'", "‛": "'", "′": "'",
                        "“": '"', "”": '"', "„": '"', "‟": '"', "«": '"', "»": '"',
                        "″": '"', "‐": "-", "‑": "-", "‒": "-", "–": "-", "—": "-",
                        "―": "-", "−": "-", " ": " ", " ": " ", " ": " "})
_ELLIPSIS = re.compile(r"\s*(?:\[\s*(?:…|\.\.\.)\s*\]|…|\.\.\.)\s*")
# A page number on a line of its own next to a form feed, as pdftotext writes it: in the footer before the
# break or in the header after it. Only next to a form feed, so a number in the running text is never dropped.
_PAGE_NUMBER = re.compile(r"\n[ \t]*\d{1,4}[ \t]*(?:\r?\n[ \t]*)*\f|\f(?:[ \t]*\r?\n)*[ \t]*\d{1,4}[ \t]*(?=\r?\n)")


def normalise(text: str, join_hyphenation: bool = True) -> str:
    text = unicodedata.normalize("NFKC", text).translate(_INVISIBLE).translate(_PUNCT)
    if join_hyphenation:
        text = re.sub(r"(\w)-[ \t]*\r?\n\s*(\w)", r"\1\2", text)  # avstav-\nning -> avstavning
    return re.sub(r"\s+", " ", text).strip()


def drop_page_numbers(text: str) -> str:
    """The text with page numbers at page breaks removed. Only for finding quotes, never for content_hash."""
    return _PAGE_NUMBER.sub("\n", text)


def content_hash(text: str) -> str:
    return "sha256:" + hashlib.sha256(normalise(text).encode("utf-8")).hexdigest()


def _parts(quote: str) -> list[str]:
    # NFKC turns … into ..., so split before normalising
    return [p for p in (normalise(x) for x in _ELLIPSIS.split(quote)) if p]


def _in_order(parts: list[str], text: str) -> bool:
    pos = 0
    for p in parts:
        i = text.find(p, pos)
        if i < 0:
            return False
        pos = i + len(p)
    return True


def find_quote(quote: str, source_text: str) -> str:
    """'found', 'found_ignoring_case' or 'not_found'."""
    parts = _parts(quote)
    if not parts:
        return "not_found"
    texts = [source_text]
    if "\f" in source_text:
        texts.append(drop_page_numbers(source_text))
    variants = [normalise(t, join_hyphenation=j) for t in texts for j in (True, False)]
    if any(_in_order(parts, v) for v in variants):
        return "found"
    if any(_in_order([p.casefold() for p in parts], v.casefold()) for v in variants):
        return "found_ignoring_case"
    return "not_found"


_PAGE = re.compile(r"\[sida (\d+)\]\n?")
_CHAPTER = r"(\d+(?: ?[a-z])?) kap\."
# A provision's heading: at the start of a line and followed by a capital letter, so that a reference to another
# provision that happens to start a line is not taken for one.
_PROVISION = re.compile(rf"^[ \t]*(?:{_CHAPTER}[ \t]+)?(?:(\d+(?: ?[a-z])?) §[ \t]*(?=[A-ZÅÄÖ/\[\n])|(?=[A-ZÅÄÖ\n]))", re.M)
_WANTED = re.compile(rf"(?:{_CHAPTER} )?(\d+(?: ?[a-z])?) §(?!§)")


def _pages(text: str) -> dict[str, str]:
    parts = _PAGE.split(text)
    return dict(zip(parts[1::2], parts[2::2], strict=True))


def _provisions(text: str) -> list[tuple[str | None, str, str]]:
    """(chapter, section, text) for each provision in a law text."""
    marks, chapter = [], None
    for m in _PROVISION.finditer(text):
        chapter = m.group(1) or chapter
        if m.group(2):
            marks.append((chapter, m.group(2), m.start()))
    if not marks:
        return []
    ends = [m[2] for m in marks[1:]] + [len(text)]
    return [(c, s, text[start:end]) for (c, s, start), end in zip(marks, ends, strict=True)]


def check_place(quote: str, locator: dict[str, Any], text: str) -> dict[str, str] | None:
    """Whether a quote that is in the text also stands at the page or provision its locator names:
    {"place": "ok"}, {"place": "elsewhere", "found_at": …} or None when it cannot be told."""
    value = " ".join(str(locator.get("value", "")).split())
    if locator.get("kind") == "page" and (m := re.fullmatch(r"(?:s(?:id(?:an|a|orna)?)?\.? ?)?(\d+)(?: ?[-–] ?(\d+))?", value)):
        pages = _pages(text)
        if not pages:
            return None
        wanted = range(int(m.group(1)), int(m.group(2) or m.group(1)) + 1)
        at = [(int(n),) for n, t in pages.items() if find_quote(quote, t) != "not_found"]
        if not at:  # the quote may go on from one page to the next
            at = [(int(n), int(n) + 1) for n, t in pages.items() if find_quote(quote, t + "\n" + pages.get(str(int(n) + 1), "")) != "not_found"]
        if any(p in wanted for span in at for p in span):
            return {"place": "ok"}
        return {"place": "elsewhere", **({"found_at": "sida " + "–".join(map(str, at[0]))} if at else {})}
    if locator.get("kind") == "provision" and (m := _WANTED.match(value)):
        if value.count("§") > 1 or re.search(r"\d(?: ?[a-z])? ?(?:,|och|eller|[-–]) ?\d", value):
            return None  # several provisions
        provisions = _provisions(text)
        num = lambda n: re.sub(r"\s", "", n or "")  # 2a and 2 a are the same  # noqa: E731
        if len(provisions) < 2:  # not a law text, or a copy without its structure
            return None
        chapters = {c for c, _, _ in provisions if c}
        same = [t for c, s, t in provisions if num(s) == num(m.group(2)) and (not m.group(1) or not chapters or num(c) == num(m.group(1)))]
        if any(find_quote(quote, t) != "not_found" for t in same):
            return {"place": "ok"}
        at = next((f"{c + ' kap. ' if c else ''}{s} §" for c, s, t in provisions if find_quote(quote, t) != "not_found"), None)
        return {"place": "elsewhere", "found_at": at} if at else None  # e.g. a transitional provision or a heading
    return None


def snapshot_path(pkg: Package, source: dict[str, Any]) -> Path:
    rel = source.get("snapshot") or f"{SNAPSHOT_DIR}/{source['id']}.txt"
    path = (pkg.root / rel).resolve()
    if not path.is_relative_to(pkg.root.resolve()):
        raise ValueError(f"sources.yaml: {source['id']}: snapshot {rel!r} ligger utanför paketet")
    return path


def verify_quotes(pkg: Package, only_source: str | None = None) -> dict[str, Any]:
    sources = pkg.source_index()
    texts: dict[str, str | None] = {}
    source_report: dict[str, dict[str, Any]] = {}
    from .snapshot import read_log
    fetch_log = read_log(pkg.root)
    for sid, s in sorted(sources.items()):
        if only_source and sid != only_source:
            continue
        path = snapshot_path(pkg, s)
        entry: dict[str, Any] = {"snapshot": path.relative_to(pkg.root.resolve()).as_posix(), "exists": path.exists()}
        if path.exists():
            text = path.read_text(encoding="utf-8")
            texts[sid] = text
            h = content_hash(text)
            entry["content_hash"] = h
            fetched = fetch_log.get(sid)
            entry["fetched"] = bool(fetched) and fetched.get("content_hash") == h
            if s.get("content_hash"):
                entry["hash_state"] = "same" if s["content_hash"] == h else "changed"
            else:
                entry["hash_state"] = "not_recorded"
        else:
            texts[sid] = None
        source_report[sid] = entry

    citations = []
    for fid, fact in sorted(pkg.facts.items()):
        for i, c in enumerate(fact.data.get("citations") or []):
            sid = c.get("source")
            if sid not in texts or not c.get("quote"):
                continue
            text = texts[sid]
            result = "no_snapshot" if text is None else find_quote(c["quote"], text)
            citations.append({"fact_id": fid, "citation": i, "source": sid, "locator": c.get("locator"),
                              "quote": c["quote"], "result": result,
                              **((check_place(c["quote"], c.get("locator") or {}, text) or {}) if result.startswith("found") else {})})
    counts: dict[str, int] = {}
    for c in citations:
        counts[c["result"]] = counts.get(c["result"], 0) + 1
    return {"sources": source_report, "citations": citations, "counts": counts,
            "not_fetched": [sid for sid, e in source_report.items() if e["exists"] and not e.get("fetched")],
            "misplaced": [c for c in citations if c.get("place") == "elsewhere"],
            "places_checked": sum(1 for c in citations if c.get("place")),
            "changed_sources": [sid for sid, e in source_report.items() if e.get("hash_state") == "changed"]}


def record_hashes(root, report: dict[str, Any]) -> list[str]:
    """Add content_hash to each source in sources.yaml that has a snapshot but no recorded hash.
    A text edit right after the source's `- id:` line, so comments and layout stay as they are.
    A hash that is recorded and differs is never replaced: that source has changed and must be checked."""
    import re
    from pathlib import Path

    path = Path(root) / "sources.yaml"
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    added = []
    for sid, e in report["sources"].items():
        if e.get("hash_state") != "not_recorded":
            continue
        for i, ln in enumerate(lines):
            m = re.match(r"^(\s*)-(\s+)id:\s*['\"]?" + re.escape(sid) + r"['\"]?\s*$", ln.rstrip("\n"))
            if m:
                indent = m.group(1) + " " + m.group(2)
                lines.insert(i + 1, f"{indent}content_hash: {e['content_hash']}\n")
                added.append(sid)
                break
    if added:
        path.write_text("".join(lines), encoding="utf-8", newline="\n")
    return added


def render(report: dict[str, Any]) -> str:
    lines = []
    for sid, e in report["sources"].items():
        if not e["exists"]:
            lines.append(f"- {sid}: ingen textkopia ({e['snapshot']})")
            continue
        state = {"same": "oförändrad sedan källan lästes", "changed": "ÄNDRAD sedan källan lästes – kontrollera uppgifterna igen",
                 "not_recorded": f"content_hash saknas i sources.yaml – lägg till: content_hash: {e['content_hash']}"}[e["hash_state"]]
        lines.append(f"- {sid}: {e['snapshot']}, {state}"
                     + ("" if e.get("fetched") else " (inte hämtad med kp snapshot – kontrollera att det är källans egen text)"))
    bad = [c for c in report["citations"] if c["result"] in ("not_found", "found_ignoring_case")]
    for c in bad:
        what = "hittades inte" if c["result"] == "not_found" else "hittades bara om skillnad i stora och små bokstäver ignoreras"
        loc = f" ({c['locator']['kind']} {c['locator']['value']})" if c.get("locator") else ""
        lines.append(f"  {c['fact_id']}: citatet ur {c['source']}{loc} {what}:\n    \"{c['quote']}\"")
    for c in report["misplaced"]:
        lines.append(f"  {c['fact_id']}: citatet ur {c['source']} står inte på {c['locator']['kind']} {c['locator']['value']}"
                     + (f" utan på {c['found_at']}" if c.get("found_at") else "") + f":\n    \"{c['quote']}\"")
    n = report["counts"]
    if report["places_checked"]:
        lines.append(f"Platser: {report['places_checked']} kontrollerade mot sida eller paragraf, {len(report['misplaced'])} stämmer inte.")
    lines.append(f"Citat: {n.get('found', 0)} hittade, {n.get('found_ignoring_case', 0)} med annat skiftläge, "
                 f"{n.get('not_found', 0)} hittades inte, {n.get('no_snapshot', 0)} utan textkopia.")
    return "\n".join(lines) + "\n"
