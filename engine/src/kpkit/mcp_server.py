"""A read-only MCP server over a package's validated JSON export (`kp mcp`).

The server reads dist/knowledge-export.json, never the package files, so it serves exactly what
`kp build` validated. It looks at the file's modification time before every call and reads it again
when it has changed: a content update is put in use by running `kp build`, without a restart.

Whether a review date has passed and whether a fact is in force are worked out at each call against
today's date in the package's time zone, with the engine's own functions (rules.needs_recheck,
rules.validity). Set KP_TODAY=YYYY-MM-DD to test another date.
"""

from __future__ import annotations

import datetime as dt
import difflib
import json
import os
import re
import threading
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import Field

from . import EXPORT_FORMAT, EXPORT_FORMAT_VERSION, __version__
from .rules import needs_recheck, today_in, validity

STATUSES = Literal["human_approved", "human_disputed", "human_unclear", "agent_supported",
                   "agent_partially_supported", "unsupported", "source_conflict", "not_checked"]


class ExportError(RuntimeError):
    pass


class ExportStore:
    """Holds the export in memory and reads it again when the file changes."""

    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.Lock()
        self._mtime: float | None = None
        self._data: dict[str, Any] = {}
        self.get()  # fail at start, not at the first call, if the export is missing or wrong

    def get(self) -> dict[str, Any]:
        with self._lock:
            try:
                mtime = self.path.stat().st_mtime_ns
            except FileNotFoundError as exc:
                raise ExportError(f"exporten {self.path} finns inte – kör `kp build` i paketet") from exc
            if mtime != self._mtime:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                if data.get("format") != EXPORT_FORMAT:
                    raise ExportError(f"{self.path} är ingen kunskapspaketexport (format {data.get('format')!r})")
                if str(data.get("format_version", "")).split(".")[0] != EXPORT_FORMAT_VERSION.split(".")[0]:
                    raise ExportError(f"exportformat {data.get('format_version')} stöds inte (servern läser {EXPORT_FORMAT_VERSION})")
                self._data, self._mtime = data, mtime
            return self._data


def _today(export: dict[str, Any]) -> dt.date:
    forced = os.environ.get("KP_TODAY")
    return dt.date.fromisoformat(forced) if forced else today_in(export["package"].get("timezone"))


def _verification(f: dict[str, Any], export: dict[str, Any], today: dt.date, full: bool) -> dict[str, Any]:
    lab = export["labels"]
    r = f["review"]
    rc = needs_recheck(f.get("review_by_effective"), today)
    v: dict[str, Any] = {
        "status": f["status"],
        "status_label": lab["status"][f["status"]],
        "human_approved": r["human_approved"],
        "needs_rereview": r["needs_rereview"],
        "needs_recheck": rc,
        "review_by": f.get("review_by_effective"),
        "validity": validity(f, today),
    }
    if r["needs_rereview"]:
        v["needs_rereview_label"] = lab["review"]["needs_rereview"]
    if rc:
        v["needs_recheck_label"] = lab["needs_recheck"]
    if full:
        v["source_check"] = f["check"]
        v["human_review"] = {"state": r["state"], "label": lab["review"][r["state"]], "latest": r["latest"],
                             "history": r["history"]}
        v["valid_from"], v["valid_to"] = f.get("valid_from"), f.get("valid_to")
        v["fingerprint"] = f["fingerprint"]
    return v


def _brief(f: dict[str, Any], export: dict[str, Any], today: dt.date) -> dict[str, Any]:
    return {"id": f["id"], "title": f["title"], "type": f["type"], "topics": f["topics"],
            "statement": f["statement"],
            "sources": [{"source": c["source"], "locator": c["locator"]} for c in f["citations"]],
            "verification": _verification(f, export, today, full=False)}


_WORD = re.compile(r"[\wåäöÅÄÖ]+", re.UNICODE)


def _tokens(text: str) -> list[str]:
    return [t for t in (w.casefold() for w in _WORD.findall(text)) if len(t) >= 2]


def _haystack(f: dict[str, Any]) -> str:
    return " ".join([f["id"], f["title"], f["statement"], " ".join(f["topics"]), f["type"],
                     json.dumps(f.get("value"), ensure_ascii=False) if f.get("value") is not None else ""]).casefold()


def _score(query_tokens: list[str], f: dict[str, Any]) -> int:
    hay = _haystack(f)
    title = f["title"].casefold()
    score = 0
    for t in query_tokens:
        if t in hay:
            score += 2 if t in title else 1
    return score


def _envelope(export: dict[str, Any], today: dt.date) -> dict[str, Any]:
    return {"package_id": export["package"]["id"], "release_id": export["release_id"],
            "built_at": export["built_at"], "today": today.isoformat()}


def _suggest(wanted: str, ids: list[str]) -> list[str]:
    return difflib.get_close_matches(wanted, ids, n=3, cutoff=0.5)


def create_server(export_path: Path):
    from mcp.server import MCPServer
    from mcp.server.mcpserver.exceptions import ToolError
    from mcp.types import ToolAnnotations

    store = ExportStore(export_path)
    first = store.get()
    pkg = first["package"]
    read_only = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)

    server = MCPServer(
        name=f"kp-{pkg['id']}",
        title=pkg["title"],
        version=__version__,
        log_level="WARNING",
        instructions=(
            f"Skrivskyddad, källbelagd kunskap: {pkg['title']}. {pkg['purpose']} "
            "Börja med get_package_info för att se vad paketet täcker och vart frågor utanför täckningen ska hänvisas. "
            "search_facts hittar uppgifter, get_fact ger en uppgift med källhänvisningar och granskningshistorik, "
            "get_source ger en källa och vilka uppgifter som bygger på den. Ange alltid uppgifts-ID och källa när du "
            "återger en uppgift, och säg om den inte är granskad av människa. needs_recheck betyder att "
            "granskningsdatumet har passerat (kontrollera mot källan igen), aldrig att uppgiften har slutat gälla. "
            "needs_rereview betyder att uppgiften eller dess källstöd har ändrats sedan den mänskliga granskningen. "
            "En tom träfflista betyder bara att paketet saknar uppgiften, inte att den inte finns. Varje svar har "
            "release_id: utgåvan av underlaget som svaret bygger på."
        ),
    )

    @server.tool(title="Om paketet", annotations=read_only)
    def get_package_info() -> dict[str, Any]:
        """The package: purpose, audience, the questions it answers, what is in and out of scope and where to
        refer questions it cannot answer, topics, fact types, counts per verification status, and the release id."""
        ex = store.get()
        today = _today(ex)
        facts = ex["facts"]
        return {**_envelope(ex, today),
                "title": ex["package"]["title"], "purpose": ex["package"]["purpose"],
                "audience": ex["package"]["audience"], "language": ex["package"]["language"],
                "coverage": ex["package"]["coverage"], "topics": ex["package"].get("topics") or [],
                "fact_types": {k: {"label": v["label"], "description": v.get("description")}
                               for k, v in ex["package"]["fact_types"].items()},
                "summary": {**ex["summary"],
                            "needs_recheck_today": sum(1 for f in facts if needs_recheck(f.get("review_by_effective"), today))},
                "open_questions": [q for q in ex["open_questions"] if q["status"] == "open"],
                "conflicts": ex["conflicts"],
                "template_version": ex["package"].get("template_version"), "engine_version": ex["engine_version"]}

    @server.tool(title="Sök uppgifter", annotations=read_only)
    def search_facts(
        query: Annotated[str, Field(description="Sökord i uppgiftens titel, text, värde, ämne eller ID. Tom sträng listar alla som matchar filtren.")] = "",
        topic: Annotated[str | None, Field(description="Bara uppgifter med detta ämnes-ID (se get_package_info).")] = None,
        type: Annotated[str | None, Field(description="Bara uppgifter av denna uppgiftstyp.")] = None,
        status: Annotated[STATUSES | None, Field(description="Bara uppgifter med denna verifieringsstatus.")] = None,
        needs_review: Annotated[bool | None, Field(description="true: bara uppgifter som behöver granskas igen (ändrade sedan granskningen eller passerat granskningsdatum).")] = None,
        limit: Annotated[int, Field(ge=1, le=50, description="Högsta antal träffar.")] = 10,
    ) -> dict[str, Any]:
        """Search the facts. Each hit has its id, statement, source ids with the exact place in the source, and
        verification: status, human_approved, needs_rereview, needs_recheck (checked today) and validity.
        An empty result means the package has no such fact; it says nothing about whether the fact exists."""
        ex = store.get()
        today = _today(ex)
        qt = _tokens(query)
        need = 1 if len(qt) <= 2 else (len(qt) + 1) // 2
        hits: list[tuple[int, dict[str, Any]]] = []
        for f in ex["facts"]:
            if topic and topic not in f["topics"]:
                continue
            if type and f["type"] != type:
                continue
            if status and f["status"] != status:
                continue
            if needs_review is not None:
                nr = f["review"]["needs_rereview"] or needs_recheck(f.get("review_by_effective"), today)
                if nr != needs_review:
                    continue
            if qt:
                matched = sum(1 for t in qt if t in _haystack(f))
                if matched < need:
                    continue
                hits.append((_score(qt, f), f))
            else:
                hits.append((0, f))
        hits.sort(key=lambda h: (-h[0], h[1]["id"]))
        out = {**_envelope(ex, today), "query": query,
               "filters": {k: v for k, v in (("topic", topic), ("type", type), ("status", status), ("needs_review", needs_review)) if v is not None},
               "total": len(hits), "results": [_brief(f, ex, today) for _, f in hits[:limit]]}
        if not hits:
            cov = ex["package"]["coverage"]
            out["note"] = ("Inga uppgifter i paketet matchar. Det betyder bara att paketet saknar uppgiften. "
                           "Se out_of_scope och refer_to för vart frågan kan hänvisas.")
            out["out_of_scope"] = cov.get("out_of_scope") or []
            out["refer_to"] = cov.get("refer_to") or []
        return out

    @server.tool(title="Hämta uppgift", annotations=read_only)
    def get_fact(fact_id: Annotated[str, Field(description="Uppgifts-ID, t.ex. från search_facts.")]) -> dict[str, Any]:
        """One fact in full: statement, structured value, every citation with the exact place in the source and the
        source's publisher, title and URL, the source check, the human review state and full review history,
        needs_rereview, needs_recheck (checked today), validity, related facts, open questions and source conflicts."""
        ex = store.get()
        today = _today(ex)
        facts = {f["id"]: f for f in ex["facts"]}
        f = facts.get(fact_id)
        if f is None:
            hint = _suggest(fact_id, list(facts))
            raise ToolError(f"Okänt uppgifts-ID {fact_id!r} i utgåva {ex['release_id']}."
                            + (f" Menade du: {', '.join(hint)}?" if hint else " Använd search_facts för att hitta ID."))
        sources = {s["id"]: s for s in ex["sources"]}
        return {**_envelope(ex, today),
                "fact": {"id": f["id"], "title": f["title"], "type": f["type"], "topics": f["topics"],
                         "statement": f["statement"], "value": f.get("value"), "related": f["related"]},
                "citations": [{**c, "source_entry": {k: sources[c["source"]].get(k) for k in
                                                     ("publisher", "title", "url", "kind", "edition", "accessed_on")}}
                              for c in f["citations"]],
                "verification": _verification(f, ex, today, full=True),
                "open_questions": [q for q in ex["open_questions"] if q["id"] in f["open_questions"]],
                "conflicts": [c for c in ex["conflicts"] if c["id"] in f["conflicts"]]}

    @server.tool(title="Hämta källa", annotations=read_only)
    def get_source(source_id: Annotated[str, Field(description="Käll-ID, som det står i en uppgifts källhänvisning.")]) -> dict[str, Any]:
        """One source from the register: publisher, title, URL, kind, edition, when it was read and its review date
        (needs_recheck checked today), and every fact that cites it, with the exact place in the source."""
        ex = store.get()
        today = _today(ex)
        sources = {s["id"]: s for s in ex["sources"]}
        s = sources.get(source_id)
        if s is None:
            hint = _suggest(source_id, list(sources))
            raise ToolError(f"Okänt käll-ID {source_id!r} i utgåva {ex['release_id']}."
                            + (f" Menade du: {', '.join(hint)}?" if hint else " Källorna listas i get_fact under citations."))
        cited_by = [{"fact_id": f["id"], "title": f["title"], "locator": c["locator"], "quote": c.get("quote"),
                     "status": f["status"]}
                    for f in ex["facts"] for c in f["citations"] if c["source"] == source_id]
        return {**_envelope(ex, today), "source": s, "needs_recheck": needs_recheck(s.get("review_by"), today),
                "cited_by": cited_by}

    return server


def run(export_path: Path) -> None:
    create_server(export_path).run("stdio")
