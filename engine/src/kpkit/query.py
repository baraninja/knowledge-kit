"""Reading an export: verification view, search and id suggestions. Shared by the MCP server and `kp search`.

No dependency on the MCP SDK, so the CLI can use it without the mcp extra.
"""

from __future__ import annotations

import datetime as dt
import difflib
import os
from typing import Any

from .rules import needs_recheck, today_in, validity
from .search import search, search_notes, stem

__all__ = ["search", "search_notes", "stem"]  # kp and packages' own tests import them from here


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
        "basis": f["check"].get("basis", "direct"),
    }
    if v["basis"] != "direct":
        v["basis_label"] = lab.get("basis", {}).get(v["basis"], v["basis"])
    if f.get("observed_on"):
        v["observed_on"] = f["observed_on"]
    if r["needs_rereview"]:
        v["needs_rereview_label"] = lab["review"]["needs_rereview"]
    if rc:
        v["needs_recheck_label"] = lab["needs_recheck"]
    if f.get("basis_changed"):
        v["basis_changed"], v["basis_changed_label"] = f["basis_changed"], lab["basis_changed"]
    if ar := f.get("agent_review"):
        v["agent_review"] = ar if full else {"state": ar["state"]}
        v["agent_review"] = {**v["agent_review"], "label": lab["agent_review"][ar["state"]]}
    if full:
        v["source_check"] = f["check"]
        v["human_review"] = {"state": r["state"], "label": lab["review"][r["state"]], "latest": r["latest"],
                             "history": r["history"]}
        v["valid_from"], v["valid_to"] = f.get("valid_from"), f.get("valid_to")
        v["fingerprint"] = f["fingerprint"]
    return v


def search_fields(tdef: dict[str, Any]) -> list[str]:
    """The fields of a type's value that follow each search hit: those the type names, else those its value_schema
    describes with enum or boolean. They are short and say what kind of claim it is: an association or an effect,
    a binding rule or advice."""
    if "search_fields" in tdef:
        return tdef["search_fields"]
    props = (tdef.get("value_schema") or {}).get("properties") or {}
    return [k for k, p in props.items() if isinstance(p, dict) and ("enum" in p or p.get("type") == "boolean")]


def _reservations(f: dict[str, Any], export: dict[str, Any]) -> dict[str, Any]:
    """What a reader must know before using a hit, only with the parts that apply."""
    tdef = export["package"]["fact_types"].get(f["type"]) or {}
    value = f.get("value") if isinstance(f.get("value"), dict) else {}
    out: dict[str, Any] = {"value": {k: value[k] for k in search_fields(tdef) if k in value}}
    if f["check"]["status"] != "supported":
        out["check_note"] = f["check"].get("note")
    out["conflicts"] = [{"id": c["id"], "subject": c["subject"], "state": c["resolution"]["status"]}
                        for c in export["conflicts"] if c["id"] in f["conflicts"]]
    out["open_questions"] = [{"id": q["id"], "question": q["question"]} for q in export["open_questions"]
                             if q["id"] in f["open_questions"] and q["status"] == "open"]
    out["builds_on"] = f.get("builds_on")
    return {k: v for k, v in out.items() if v}


def note_brief(n: dict[str, Any]) -> dict[str, Any]:
    if n["kind"] == "conflict":
        return {"id": n["id"], "kind": "conflict", "subject": n["subject"], "state": n["resolution"]["status"],
                "explanation": n["resolution"].get("explanation"), "facts": n.get("facts") or []}
    return {"id": n["id"], "kind": "open_question", "question": n["question"], "state": n["status"],
            **({"answer": n["answer"]} if n.get("answer") else {}), "facts": n.get("facts") or []}


def _cited(c: dict[str, Any], interests: dict[str, str]) -> dict[str, Any]:
    return {"source": c["source"], "locator": c["locator"], **({"assessment": c["assessment"]} if c.get("assessment") else {}),
            **({"interest": interests[c["source"]]} if c["source"] in interests else {})}


def _brief(f: dict[str, Any], export: dict[str, Any], today: dt.date) -> dict[str, Any]:
    interests = {s["id"]: s["interest"] for s in export["sources"] if s.get("interest")}
    return {"id": f["id"], "title": f["title"], "type": f["type"], "topics": f["topics"],
            "statement": f["statement"],
            "sources": [_cited(c, interests) for c in f["citations"]],
            **_reservations(f, export),
            "verification": _verification(f, export, today, full=False)}


def _envelope(export: dict[str, Any], today: dt.date) -> dict[str, Any]:
    return {"package_id": export["package"]["id"], "release_id": export["release_id"],
            "built_at": export["built_at"], "today": today.isoformat()}


def _suggest(wanted: str, ids: list[str]) -> list[str]:
    return difflib.get_close_matches(wanted, ids, n=3, cutoff=0.5)
