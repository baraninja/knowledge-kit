"""`kp snapshot`: fetch a source's own text into snapshots/<source-id>.txt.

An agent that reads a web page through a summarising tool cannot give a verbatim copy, and cannot read
a PDF at all. This fetches the page itself and turns HTML or PDF into plain text, so that the quotes in
the facts are checked against what the source really says (`kp verify-quotes`).

A robot check, a login page or a search without hits also answers with text. Such text is refused instead of
being saved as the source (see looks_blocked).
"""

from __future__ import annotations

import contextlib
import datetime as dt
import hashlib
import io
import json
import os
import re
import ssl
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from collections.abc import Iterator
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


# PubMed Central's open interface. Only used when a DOI is asked for (kp snapshot --doi).
PMC = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
# A page shorter than SHORT is seldom a whole source: it is saved with a warning. A page with one of the phrases below
# is refused, but only up to the longer limit, since a real text may mention them.
SHORT, SHORT_WITH_PHRASE = 400, 3000
BLOCK_PHRASES = re.compile(
    r"cookies? must be enabled|enable (javascript|cookies)|javascript is (disabled|required)|are you (a )?(human|robot)|"
    r"not a robot|captcha|checking your browser|just a moment|access denied|request unsuccessful|unusual traffic|"
    r"(sign|log) in to (continue|access|view)|aktivera (javascript|cookies)|logga in för att|åtkomst nekad|"
    r"no results (were )?found|inga träffar|sidan (kunde inte hittas|finns inte)|page not found", re.I)


class SnapshotError(RuntimeError):
    pass


def looks_blocked(text: str, kind: str) -> str | None:
    """Why a short page is probably not the source, or None."""
    m = BLOCK_PHRASES.search(text) if kind == "html" and len(text) < SHORT_WITH_PHRASE else None
    return f"sidan ser ut som en spärr-, inloggnings- eller felsida (\"{m.group(0)}\")" if m else None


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
            self.parts.append("\v")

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
    # A tab between table cells. Quotes and hashes treat every run of white space alike, so older copies still match.
    lines = [re.sub(r" ?\v ?", "\t", re.sub(r"[ \t\xa0]+", " ", ln)).strip() for ln in re.split(r"\r\n|\r|\n", "".join(p.parts))]
    text = "\n".join(lines)
    return re.sub(r"\n{3,}", "\n\n", text).strip() + "\n"


def _pdf_limits() -> contextlib.AbstractContextManager[Any]:
    """Room for large reports. pypdf 7 stops at two million tokens on a page, which one page with a detailed chart can have."""
    import pypdf
    try:
        return pypdf.apply_configuration(stream_parsing_work_maximum_count=50_000_000)
    except (AttributeError, TypeError):  # older or newer pypdf, without the setting
        return contextlib.nullcontext()


def pdf_to_text(data: bytes) -> str:
    """The text of every page after a mark, [sida N]. A page that cannot be read says so and does not stop the rest."""
    try:
        from pypdf import PdfReader
        from pypdf.errors import PyPdfError
    except ModuleNotFoundError as exc:
        raise SnapshotError("pypdf saknas, så PDF går inte att läsa. Motorn är installerad utan ett av sina beroenden: "
                            "kör install.sh (eller install.ps1) i knowledge-kit igen") from exc
    pages, unread = [], []
    try:
        with _pdf_limits():
            for i, page in enumerate(PdfReader(io.BytesIO(data)).pages, start=1):
                try:
                    text = (page.extract_text() or "").strip()
                except Exception as exc:  # noqa: BLE001 - pypdf raises many kinds for a damaged page
                    unread.append(i)
                    text = f"{UNREAD} ({type(exc).__name__})]"
                pages.append(f"[sida {i}]\n{text}")
    except PyPdfError as exc:
        raise SnapshotError(f"PDF-filen går inte att läsa: {exc}. Hämta den i webbläsaren, spara texten och använd --file") from exc
    if pages and len(unread) == len(pages):
        raise SnapshotError("ingen sida i PDF-filen går att läsa")
    return "\n\n".join(pages).strip() + "\n"


UNREAD = "[sidan gick inte att läsa"


def _ssl_context() -> ssl.SSLContext:
    """The operating system's certificates, as browsers use. Python's own list misses the intermediate certificates
    that some sites leave out. Verification is always on."""
    try:
        import truststore
        return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    except ImportError:  # an editable install from before the dependency was added
        return ssl.create_default_context()


def _to_text(data: bytes, ctype: str, charset: str, name: str = "") -> tuple[str, str]:
    """Text and kind (pdf, jats, html or text) of what was fetched or read."""
    from .jats import is_jats, jats_to_text
    if ctype == "application/pdf" or data[:5] == b"%PDF-":
        return pdf_to_text(data), "pdf"
    text = data.decode(charset, errors="replace")
    if "html" not in ctype and is_jats(text):
        try:
            out, has_body = jats_to_text(text)
        except (ValueError, SyntaxError) as exc:  # ElementTree's ParseError is a SyntaxError
            if "xml" not in ctype and not text.lstrip("\ufeff \r\n").startswith("<?xml"):
                return html_to_text(text), "html"
            raise SnapshotError(f"artikelns XML går inte att läsa: {exc}") from exc
        if not has_body:
            raise SnapshotError("arkivet ger bara titel och sammanfattning, inte artikelns fulltext")
        return out, "jats"
    if "html" in ctype or name.lower().endswith((".html", ".htm")) or re.search(r"<html|<body|<p[ >]", text[:5000], re.I):
        return html_to_text(text), "html"
    return text.replace("\r\n", "\n"), "text"


def _get(url: str) -> bytes:
    return _download(url)[0]


def fetch(url: str) -> tuple[str, str]:
    """The text at url and its kind (html, pdf, jats or text)."""
    return _to_text(*_download(url))


def _download(url: str) -> tuple[bytes, str, str]:
    if not url.startswith(("https://", "http://")):
        raise SnapshotError(f"bara http(s)-adresser kan hämtas: {url}")
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "text/html,application/pdf,text/plain,*/*"})
    try:
        with urllib.request.urlopen(req, timeout=60, context=_ssl_context() if url.startswith("https://") else None) as r:
            data = r.read(MAX_BYTES + 1)
            ctype = (r.headers.get_content_type() or "").lower()
            charset = r.headers.get_content_charset() or "utf-8"
    except OSError as exc:  # URLError and HTTPError included
        raise SnapshotError(f"{url} gick inte att hämta: {exc}") from exc
    if len(data) > MAX_BYTES:
        raise SnapshotError(f"{url} är större än {MAX_BYTES // 1024 // 1024} MB")
    return data, ctype, charset


def article_url(doi: str) -> str:
    """The address of an open article's structured text in PubMed Central, from its DOI."""
    doi = re.sub(r"^(https?://(dx\.)?doi\.org/|doi:)", "", doi.strip(), flags=re.I)
    if not re.fullmatch(r"10\.\d{4,9}/\S+", doi):
        raise SnapshotError(f"{doi!r} är ingen giltig DOI")
    q = urllib.parse.urlencode({"db": "pmc", "term": f"{doi}[doi]", "retmode": "json"})
    found, _ = fetch(f"{PMC}/esearch.fcgi?{q}")
    ids = json.loads(found)["esearchresult"].get("idlist") or []
    for pmcid in ids[:3]:  # the search may fall back to all fields, so the article's own DOI decides
        url = f"{PMC}/efetch.fcgi?db=pmc&id={pmcid}"
        if (raw := _get(url)) and (_own_doi(raw) or "").lower() == doi.lower():
            return url
    raise SnapshotError(f"ingen öppen fulltext för {doi} i PubMed Central. Prova utgivarens sida med --url")


def _own_doi(raw: bytes) -> str | None:
    from .jats import doi
    return doi(raw.decode("utf-8", errors="replace"))


def read_log(root: Path) -> dict[str, Any]:
    f = root / LOG
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


def _log(root: Path, source_id: str, origin: str, kind: str, text: str) -> None:
    entry = {"from": origin, "content_type": kind, "content_hash": content_hash(text),
             "fetched_on": dt.date.today().isoformat(), "kp_version": __version__}
    (root / LOG).parent.mkdir(parents=True, exist_ok=True)
    with locked(root / LOG):
        log = read_log(root)
        log[source_id] = entry
        tmp = (root / LOG).with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(log, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
        tmp.replace(root / LOG)


@contextlib.contextmanager
def locked(path: Path) -> Iterator[None]:
    """Several kp snapshot at once, from agents working in parallel, must not overwrite each other's log entries.
    The operating system holds the lock and lets go of it when a process stops, however it stops. The lock file is
    kept outside the package."""
    name = hashlib.sha256(str(path.resolve()).encode()).hexdigest()[:20]
    with (Path(tempfile.gettempdir()) / f"kp-{getattr(os, 'getuid', lambda: 0)()}-{name}.lock").open("a+b") as f:
        if sys.platform == "win32":
            import msvcrt
            while True:
                try:
                    f.seek(0)
                    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    time.sleep(0.02)
            try:
                yield
            finally:
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX)
            yield


def read_file(path: Path) -> tuple[str, str]:
    return _to_text(path.read_bytes(), "", "utf-8", path.name)


def take_snapshot(root: Path, source_id: str, url: str | None = None, force: bool = False,
                  file: Path | None = None, doi: str | None = None, accept_short: bool = False) -> dict[str, Any]:
    if not ID_RE.fullmatch(source_id):
        raise SnapshotError(f"käll-ID {source_id!r} ska vara gemener, siffror och bindestreck")
    sources = yaml.safe_load((root / "sources.yaml").read_text(encoding="utf-8")) if (root / "sources.yaml").exists() else []
    entry = next((s for s in sources or [] if isinstance(s, dict) and s.get("id") == source_id), None)
    url = article_url(doi) if doi else url or (entry or {}).get("snapshot_url") or (entry or {}).get("url")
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
    if not file and not accept_short and (why := looks_blocked(text, kind)):
        raise SnapshotError(f"{url} sparades inte: {why}. Den börjar: \"{' '.join(text.split())[:160]}\". "
                            "Är det källans hela text kör du igen med --accept-short")
    unread = text.count(UNREAD) if kind == "pdf" else 0
    extra = {**({"unread_pages": unread} if unread else {}),
             **({"short": True} if kind in ("html", "pdf") and len(re.sub(r"\[sida \d+\]\s*", "", text)) < SHORT and not accept_short else {})}
    if path.exists():
        same = content_hash(path.read_text(encoding="utf-8")) == content_hash(text)
        if same:
            _log(root, source_id, url, kind, text)
        if same or not force:
            state = "unchanged" if same else "kept"
            current = path.read_text(encoding="utf-8")
            return {"source_id": source_id, "url": url, "content_type": kind, "snapshot": rel, "chars": len(current),
                    "content_hash": content_hash(current), "state": state, **extra,
                    **({"fetched_hash": content_hash(text)} if state == "kept" else {})}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    _log(root, source_id, url, kind, text)
    return {"source_id": source_id, "url": url, "content_type": kind, "snapshot": rel, "chars": len(text),
            "content_hash": content_hash(text), "state": "written", **extra}
