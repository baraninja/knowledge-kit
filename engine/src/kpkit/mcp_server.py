"""A read-only MCP server over a package's validated JSON export (`kp mcp`).

The server reads dist/knowledge-export.json, never the package files, so it serves exactly what
`kp build` validated. It looks at the file's modification time before every call and reads it again
when it has changed: a content update is put in use by running `kp build`, without a restart.

Whether a review date has passed and whether a fact is in force are worked out at each call against
today's date in the package's time zone, with the engine's own functions (rules.needs_recheck,
rules.validity). Set KP_TODAY=YYYY-MM-DD to test another date.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import Field

from . import EXPORT_FORMAT, EXPORT_FORMAT_VERSION, __version__
from .query import _brief, _envelope, _suggest, _today, _verification, note_brief, search, search_notes
from .rules import needs_recheck
from .search import all_notes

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
            "get_source ger en källa och vilka uppgifter som bygger på den, och get_note en källkonflikt eller öppen fråga. "
            "Fälten value, check_note, conflicts och open_questions i en träff är reservationer: ta med dem i svaret. Ange uppgifts-ID och källa för varje "
            "påstående du hämtar ur paketet, och säg om uppgiften inte är granskad av människa. Återge villkor, "
            "undantag och gränser som de står i uppgiften, utan att förenkla dem. Det som inte står i någon uppgift, "
            "till exempel en egen slutsats, en beräkning eller ett råd, ska läsaren alltid kunna känna igen. Märk det "
            "(egen bedömning), (egen beräkning) eller (hypotes): efter meningen i korta svar, och i längre texter som "
            "underlag och rapporter en gång per stycke när hela stycket är eget, med en läsanvisning först. Varje sakpåstående har sitt uppgifts-ID, "
            "även i sammanfattningen och i stycken som är märkta som egna. Användaren "
            "känner inte till paketet: kalla det underlaget eller källorna. basis synthesis betyder att "
            "uppgiften sammanställer flera källhänvisningar, och observed_on att den beskriver läget en viss dag. "
            "needs_recheck betyder att "
            "granskningsdatumet har passerat (kontrollera mot källan igen), aldrig att uppgiften har slutat gälla. "
            "needs_rereview betyder att uppgiften eller dess källstöd har ändrats sedan den mänskliga granskningen. "
            "En tom träfflista betyder bara att paketet saknar uppgiften, inte att den inte finns. Varje svar har "
            "release_id: utgåvan av underlaget som svaret bygger på."
        ),
    )

    @server.tool(title="Om paketet", annotations=read_only)
    def get_package_info() -> dict[str, Any]:
        """The package: purpose, audience, the questions it answers (with the facts and open questions that answer
        each one, and whether it is answered), what is in and out of scope and where to refer questions it cannot
        answer, topics, fact types, counts per verification status, and the release id."""
        ex = store.get()
        today = _today(ex)
        facts = ex["facts"]
        return {**_envelope(ex, today),
                "title": ex["package"]["title"], "purpose": ex["package"]["purpose"],
                "audience": ex["package"]["audience"], "language": ex["package"]["language"],
                "coverage": ex["package"]["coverage"], "topics": ex["package"].get("topics") or [],
                "questions": ex.get("questions") or [],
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
        A hit also has what limits it, when there is anything: value (the kind of claim, its certainty or whether a rule
        is binding), check_note, conflicts, open_questions and builds_on. notes lists source conflicts and open
        questions that match the query; read them with get_note.
        An empty result means the package has no such fact; it says nothing about whether the fact exists."""
        ex = store.get()
        today = _today(ex)
        hits = search(ex, today, query, topic, type, status, needs_review)
        out = {**_envelope(ex, today), "query": query,
               "filters": {k: v for k, v in (("topic", topic), ("type", type), ("status", status), ("needs_review", needs_review)) if v is not None},
               "total": len(hits), "results": [_brief(f, ex, today) for f in hits[:limit]]}
        if notes := search_notes(ex, query):
            out["notes"] = [note_brief(n) for n in notes]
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
                         "statement": f["statement"], "value": f.get("value"), "related": f["related"],
                         **({"example": {"text": f["example"], "label": ex["labels"]["example"]}} if f.get("example") else {})},
                **({"builds_on": [{"id": r, "title": facts[r]["title"], "status": facts[r]["status"]} for r in f["builds_on"]]}
                   if f.get("builds_on") else {}),
                **({"used_by": used} if (used := [x["id"] for x in ex["facts"] if f["id"] in (x.get("builds_on") or [])]) else {}),
                "citations": [{**c, "source_entry": {k: sources[c["source"]].get(k) for k in
                                                     ("publisher", "title", "url", "kind", "edition", "accessed_on")}
                               | {k: v for k, v in sources[c["source"]].items() if k in ("interest", "study")}}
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

    @server.tool(title="Hämta källkonflikt eller öppen fråga", annotations=read_only)
    def get_note(note_id: Annotated[str, Field(description="ID för en källkonflikt eller öppen fråga, t.ex. från search_facts.")]) -> dict[str, Any]:
        """One source conflict (what each source says, whether it is resolved and why) or one open question (why it
        is open, or its answer), with the facts it concerns."""
        ex = store.get()
        notes = {n["id"]: n for n in all_notes(ex)}
        n = notes.get(note_id)
        if n is None:
            hint = _suggest(note_id, list(notes))
            raise ToolError(f"Okänt ID {note_id!r} i utgåva {ex['release_id']}." + (f" Menade du: {', '.join(hint)}?" if hint else ""))
        titles = {f["id"]: f["title"] for f in ex["facts"]}
        return {**_envelope(ex, _today(ex)), "note": n, "facts": [{"id": i, "title": titles.get(i)} for i in n.get("facts") or []]}

    return server


def run(export_path: Path) -> None:
    create_server(export_path).run("stdio")
