"""`kp snapshot`: fetch a source's own text into snapshots/<source-id>.txt.

An agent that reads a web page through a summarising tool cannot give a verbatim copy, and cannot read
a PDF at all. This fetches the page itself and turns HTML or PDF into plain text, so that the quotes in
the facts are checked against what the source really says (`kp verify-quotes`).
"""

from __future__ import annotations

import io
import re
import urllib.request
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import yaml

from . import __version__
from .quotes import SNAPSHOT_DIR, content_hash

LOG = "snapshots/.kp-snapshots.json"  # what kp snapshot fetched: source id -> url, kind, date, hash
USER_AGENT = f"knowledge-kit/{__version__} (+https://github.com/baraninja/knowledge-kit)"
MAX_BYTES = 50 * 1024 * 1024
ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")


class SnapshotError(RuntimeError):
    pass


class _Text(HTMLParser):
    SKIP = {"script", "style", "noscript", "svg", "head", "template", "iframe"}
    BLOCK = {"p", "div", "li", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6", "br", "tr", "section", "article",
             "header", "footer", "main", "aside", "nav", "table", "blockquote", "pre", "dd", "dt", "figcaption", "hr"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip += 1
        elif tag in self.BLOCK:
            self.parts.append("\n")
        elif tag in ("td", "th"):
            self.parts.append("\t")

    def handle_endtag(self, tag):
        if tag in self.SKIP:
            self.skip = max(0, self.skip - 1)
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)


def html_to_text(html: str) -> str:
    p = _Text()
    p.feed(html)
    lines = [re.sub(r"[ \t ]+", " ", ln).strip() for ln in "".join(p.parts).splitlines()]
    text = "\n".join(lines)
    return re.sub(r"\n{3,}", "\n\n", text).strip() + "\n"


def pdf_to_text(data: bytes) -> str:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    pages = [f"[sida {i}]\n{(page.extract_text() or '').strip()}" for i, page in enumerate(reader.pages, start=1)]
    return "\n\n".join(pages).strip() + "\n"


def fetch(url: str) -> tuple[str, str]:
    """The text at url and its kind (html, pdf or text)."""
    if not url.startswith(("https://", "http://")):
        raise SnapshotError(f"bara http(s)-adresser kan hämtas: {url}")
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "text/html,application/pdf,text/plain,*/*"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            data = r.read(MAX_BYTES + 1)
            ctype = (r.headers.get_content_type() or "").lower()
            charset = r.headers.get_content_charset() or "utf-8"
    except OSError as exc:  # URLError and HTTPError included
        raise SnapshotError(f"{url} gick inte att hämta: {exc}") from exc
    if len(data) > MAX_BYTES:
        raise SnapshotError(f"{url} är större än {MAX_BYTES // 1024 // 1024} MB")
    if ctype == "application/pdf" or data[:5] == b"%PDF-":
        return pdf_to_text(data), "pdf"
    text = data.decode(charset, errors="replace")
    if "html" in ctype or re.search(r"<html|<body|<p[ >]", text[:5000], re.I):
        return html_to_text(text), "html"
    return text.replace("\r\n", "\n"), "text"


def read_log(root: Path) -> dict[str, Any]:
    import json
    f = root / LOG
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


def _log(root: Path, source_id: str, origin: str, kind: str, text: str) -> None:
    import datetime as dt
    import json
    log = read_log(root)
    log[source_id] = {"from": origin, "content_type": kind, "content_hash": content_hash(text),
                      "fetched_on": dt.date.today().isoformat(), "kp_version": __version__}
    (root / LOG).parent.mkdir(parents=True, exist_ok=True)
    (root / LOG).write_text(json.dumps(log, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n")


def read_file(path: Path) -> tuple[str, str]:
    data = path.read_bytes()
    if data[:5] == b"%PDF-":
        return pdf_to_text(data), "pdf"
    text = data.decode("utf-8", errors="replace")
    if path.suffix.lower() in (".html", ".htm") or re.search(r"<html|<body", text[:5000], re.I):
        return html_to_text(text), "html"
    return text.replace("\r\n", "\n"), "text"


def take_snapshot(root: Path, source_id: str, url: str | None = None, force: bool = False,
                  file: Path | None = None) -> dict[str, Any]:
    if not ID_RE.fullmatch(source_id):
        raise SnapshotError(f"käll-ID {source_id!r} ska vara gemener, siffror och bindestreck")
    sources = yaml.safe_load((root / "sources.yaml").read_text(encoding="utf-8")) if (root / "sources.yaml").exists() else []
    entry = next((s for s in sources or [] if isinstance(s, dict) and s.get("id") == source_id), None)
    url = url or (entry or {}).get("url")
    if not url and not file:
        raise SnapshotError(f"{source_id} finns inte i sources.yaml – ange adressen med --url")
    rel = (entry or {}).get("snapshot") or f"{SNAPSHOT_DIR}/{source_id}.txt"
    path = (root / rel).resolve()
    if root.resolve() not in path.parents:
        raise SnapshotError(f"textkopian {rel} ligger utanför paketet")
    if file:
        if not file.exists():
            raise SnapshotError(f"{file} finns inte")
        text, kind = read_file(file)
        url = str(file)
    else:
        text, kind = fetch(url)
    if not text.strip():
        raise SnapshotError(f"{url} gav ingen text (en skannad PDF eller en sida som byggs med JavaScript?)")
    if path.exists():
        same = path.read_text(encoding="utf-8") == text
        if same:
            _log(root, source_id, url, kind, text)
        if same or not force:
            state = "unchanged" if same else "kept"
            current = path.read_text(encoding="utf-8")
            return {"source_id": source_id, "url": url, "content_type": kind, "snapshot": rel, "chars": len(current),
                    "content_hash": content_hash(current), "state": state,
                    **({"fetched_hash": content_hash(text)} if state == "kept" else {})}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    _log(root, source_id, url, kind, text)
    return {"source_id": source_id, "url": url, "content_type": kind, "snapshot": rel, "chars": len(text),
            "content_hash": content_hash(text), "state": "written"}
