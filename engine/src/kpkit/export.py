"""The versioned JSON export that the MCP server and the review web app read.

`kp build` validates first and writes nothing if validation fails. Everything that does not depend on
today's date is worked out here: fingerprint, human review state and history, combined status and the
effective review date. Whether a review date has passed, and whether a fact is in force, are decided
by the reader at the time of reading, so an export built today still answers correctly next year.
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any

from . import EXPORT_FORMAT, EXPORT_FORMAT_VERSION, __version__
from .loader import Package
from .rules import (
    agent_review_state,
    basis_changes,
    builds_on,
    fingerprint,
    labels,
    question_state,
    questions,
    release_id,
    review_by_effective,
    review_state,
    status,
)
from .validate import Report, validate_package

DEFAULT_OUT = Path("dist") / "knowledge-export.json"


class ValidationFailed(Exception):
    def __init__(self, report: Report):
        super().__init__(f"valideringen misslyckades med {len(report.errors)} fel")
        self.report = report


def _history_entry(r: dict[str, Any], current_fp: str) -> dict[str, Any]:
    return {k: r.get(k) for k in ("review_id", "verdict", "comment", "reviewer", "reviewed_at", "release_id", "imported_on")} | {
        "fingerprint": r.get("fingerprint"), "concerns_current_version": r.get("fingerprint") == current_fp}


def fact_entry(pkg: Package, fid: str, records: list[dict[str, Any]], fingerprints: dict[str, str]) -> dict[str, Any]:
    fact = pkg.facts[fid]
    sources = pkg.source_index()
    d = fact.data
    fp = fingerprints[fid]
    refs = builds_on(fact, pkg.manifest)
    optional = {"example": d.get("example"), "builds_on": refs,
                "basis_changed": basis_changes(d["check"].get("based_on"), refs, fingerprints),
                "agent_review": agent_review_state(fid, fp, [r.data for r in pkg.agent_reviews])}
    rs = review_state(fid, fp, records)
    conflicts = [c["id"] for c in pkg.conflicts if fid in (c.get("facts") or [])]
    questions = [q["id"] for q in pkg.open_questions if fid in (q.get("facts") or [])]
    return {
        "id": fid,
        "type": d["type"],
        "title": d["title"],
        "topics": d["topics"],
        "statement": fact.statement,
        "value": d.get("value"),
        "citations": d["citations"],
        "check": d["check"],
        "review_by": d.get("review_by"),
        "review_by_effective": review_by_effective(d, sources),
        "valid_from": d.get("valid_from"),
        "valid_to": d.get("valid_to"),
        "observed_on": d.get("observed_on"),
        "aliases": d.get("aliases") or [],
        "related": d.get("related") or [],
        "fingerprint": fp,
        "review": {
            "state": rs["state"],
            "human_approved": rs["human_approved"],
            "needs_rereview": rs["needs_rereview"],
            "latest": _history_entry(rs["latest"], fp) if rs["latest"] else None,
            "history": [_history_entry(r, fp) for r in rs["history"]],
        },
        "status": status(d["check"]["status"], rs["state"]),
        "conflicts": conflicts,
        "open_questions": questions,
        "file": pkg.rel(fact.path),
        **{k: v for k, v in optional.items() if v},
    }


def _questions(m: dict[str, Any], facts: list[dict[str, Any]], pkg: Package) -> list[dict[str, Any]]:
    """Each question in coverage.questions with the facts and open questions that answer it, and their status."""
    by_id = {f["id"]: f for f in facts}
    oq = {q["id"]: q for q in pkg.open_questions}
    out = []
    for q in questions(m):
        answered = [{"id": fid, "title": by_id[fid]["title"], "status": by_id[fid]["status"]} for fid in q["answered_by"] if fid in by_id]
        opens = [{"id": o, "question": oq[o]["question"], "status": oq[o]["status"]} for o in q["open"] if o in oq]
        state = question_state({**q, "answered_by": [a["id"] for a in answered]}, {k: v["status"] for k, v in oq.items()})
        out.append({"id": q["id"], "text": q["text"], "linked": q["linked"], "state": state,
                    "open_as_answer": q["open_as_answer"], "answered_by": answered, "open": opens})
    return out


def build_export(pkg: Package, today: dt.date, built_at: str | None = None) -> dict[str, Any]:
    rep = validate_package(pkg, today)
    if not rep.ok:
        raise ValidationFailed(rep)
    m = pkg.manifest
    records = [r.data for r in pkg.reviews]
    sources = pkg.source_index()
    fingerprints = {fid: fingerprint(f, sources) for fid, f in pkg.facts.items()}
    facts = [fact_entry(pkg, fid, records, fingerprints) for fid in sorted(pkg.facts)]
    counts: dict[str, int] = {}
    for f in facts:
        counts[f["status"]] = counts.get(f["status"], 0) + 1
    rid = release_id(pkg)
    return {
        "format": EXPORT_FORMAT,
        "format_version": EXPORT_FORMAT_VERSION,
        "release_id": rid,
        "built_at": built_at or dt.datetime.now(dt.UTC).replace(microsecond=0).isoformat(),
        "engine_version": __version__,
        "package": {k: m.get(k) for k in ("id", "title", "purpose", "audience", "language", "timezone", "owner",
                                          "schema_version", "template_version", "engine", "coverage", "topics",
                                          "search_aliases", "fact_types", "review_policy") if k in m},
        "questions": _questions(m, facts, pkg),
        "labels": labels(m["language"]),
        "summary": {
            "facts": len(facts),
            "by_status": dict(sorted(counts.items())),
            "needs_rereview": sum(1 for f in facts if f["review"]["needs_rereview"]),
            "open_questions": sum(1 for q in pkg.open_questions if q.get("status") == "open"),
            "conflicts_unresolved": sum(1 for c in pkg.conflicts if c["resolution"]["status"] == "open"),
            "sources": len(pkg.sources),
        },
        "sources": pkg.sources,
        "facts": facts,
        "open_questions": pkg.open_questions,
        "conflicts": pkg.conflicts,
        "warnings": rep.warnings,
    }


def write_export(export: dict[str, Any], out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(out.suffix + ".tmp")
    tmp.write_text(json.dumps(export, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    tmp.replace(out)  # readers (the MCP server) never see a half-written file
