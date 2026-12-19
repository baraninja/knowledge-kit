"""The rules every interface shares: fingerprints, review state, recheck dates, validity and the release id.

The CLI, the export, the MCP server and the review import all call these functions. The review web app
computes nothing of its own except whether a review date has passed (see `needs_recheck`; the same
cases are tested in both languages from tests/vectors/recheck.json).
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from collections.abc import Iterable
from typing import Any
from zoneinfo import ZoneInfo

from .loader import Fact, Package

# Fields that say who checked a fact, when, or how it is filed. Changing them does not change what the
# fact says, so they are left out of the fingerprint and do not call for a new human review.
FINGERPRINT_EXCLUDED = ("check", "review_by", "topics", "related", "aliases")
# The parts of a source register entry that identify the source. accessed_on, review_by and notes are
# bookkeeping and are left out.
SOURCE_IDENTITY = ("id", "publisher", "title", "url", "kind", "edition")


def canonical(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)


def short_hash(obj: Any, n: int = 16) -> str:
    return hashlib.sha256(canonical(obj).encode("utf-8")).hexdigest()[:n]


def fingerprint(fact: Fact, sources: dict[str, dict[str, Any]]) -> str:
    """A hash of what a fact says and what supports it.

    Covers the statement, title, type, value, validity period and every citation (source id, locator,
    quote), together with the identity of each cited source (publisher, title, url, kind, edition).
    A new locator under the same source id, or a source that moves to another url, gives a new
    fingerprint, so a human review of the old version no longer counts.
    """
    body = {k: v for k, v in fact.data.items() if k not in FINGERPRINT_EXCLUDED}
    body["statement"] = fact.statement
    cited = {c.get("source") for c in fact.data.get("citations") or []}
    body["cited_sources"] = {sid: {k: sources[sid].get(k) for k in SOURCE_IDENTITY if k in sources[sid]}
                             for sid in sorted(s for s in cited if s in sources)}
    return short_hash(body)


def parse_date(value: str | None) -> dt.date | None:
    return dt.date.fromisoformat(value[:10]) if value else None


def today_in(tz: str | None) -> dt.date:
    return dt.datetime.now(ZoneInfo(tz or "Europe/Stockholm")).date()


def review_by_effective(fact: dict[str, Any], sources: dict[str, dict[str, Any]]) -> str | None:
    """The fact's own review_by, else the earliest review_by among the sources it cites."""
    if fact.get("review_by"):
        return fact["review_by"]
    dates = sorted(sources[c["source"]]["review_by"] for c in fact.get("citations") or []
                   if c.get("source") in sources and sources[c["source"]].get("review_by"))
    return dates[0] if dates else None


def needs_recheck(review_by: str | None, today: dt.date) -> bool:
    """True when the review date has passed: check the fact against its sources again.

    It never means that the fact has stopped being true; that is what valid_to is for.
    """
    return review_by is not None and parse_date(review_by) < today


def validity(fact: dict[str, Any], today: dt.date) -> str:
    """'not_yet_valid', 'valid', 'expired', or 'unbounded' when the fact gives no period."""
    start, end = parse_date(fact.get("valid_from")), parse_date(fact.get("valid_to"))
    if start is None and end is None:
        return "unbounded"
    if start is not None and today < start:
        return "not_yet_valid"
    if end is not None and today > end:
        return "expired"
    return "valid"


VERDICT_STATE = {"correct": "approved", "wrong": "disputed", "unclear": "unclear"}


def _review_order(r: dict[str, Any]) -> tuple[str, str, str]:
    return (r.get("reviewed_at") or "", r.get("imported_on") or "", r.get("review_id") or "")


def review_state(fact_id: str, current_fp: str, records: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """The human review state of one fact, from its review records.

    Only reviews of the current version (same fingerprint) count. The latest of them decides:
    correct -> approved, wrong -> disputed, unclear -> unclear. A fact whose only reviews concern an
    earlier version needs a new review. All records stay in the history.
    """
    history = sorted((r for r in records if r.get("fact_id") == fact_id), key=_review_order)
    current = [r for r in history if r.get("fingerprint") == current_fp]
    if current:
        latest = current[-1]
        state = VERDICT_STATE[latest["verdict"]]
    elif history:
        latest, state = history[-1], "needs_rereview"
    else:
        latest, state = None, "unreviewed"
    return {
        "state": state,
        "human_approved": state == "approved",
        "needs_rereview": state == "needs_rereview",
        "latest": latest,
        "history": history,
    }


def agent_round_order(r: dict[str, Any]) -> tuple[str, str, str]:
    """Several rounds on one day are common: review, correct, review again. The time of import then decides."""
    return r["reviewed_on"], r.get("recorded_at") or "", r["id"]


def agent_review_state(fact_id: str, current_fp: str, rounds: Iterable[dict[str, Any]]) -> dict[str, Any] | None:
    """What independent AI reviewers have said about one fact, or None if none has read it. It never changes the
    fact's status: only a human review can do that.

    state: ok or remark (the latest verdict on the current version), or changed (reviewed, but not this version)."""
    history = [{"review_id": r["id"], "reviewer": r["reviewer"], "reviewed_on": r["reviewed_on"], **it}
               for r in sorted(rounds, key=agent_round_order) for it in r["items"] if it["fact_id"] == fact_id]
    if not history:
        return None
    current = [h for h in history if h["fingerprint"] == current_fp]
    latest = (current or history)[-1]
    return {"state": "changed" if not current else "ok" if latest["verdict"] == "ok" else "remark",
            "verdict": latest["verdict"], "comment": latest.get("comment"), "reviewed_on": latest["reviewed_on"],
            "reviewer": latest["reviewer"], "rounds": len(history)}


def fact_refs(value: Any, paths: Iterable[str]) -> list[str]:
    """The fact ids a structured value points to, for paths such as known[].facts[]."""
    out: list[str] = []
    for path in paths:
        found = [value]
        for part in path.split("."):
            name = part.removesuffix("[]")
            found = [v[name] for v in found if isinstance(v, dict) and name in v]
            found = [x for v in found for x in (v if isinstance(v, list) else [v])]
        out += [x for x in found if isinstance(x, str)]
    return list(dict.fromkeys(out))


def builds_on(fact: Fact, manifest: dict[str, Any]) -> list[str]:
    tdef = (manifest.get("fact_types") or {}).get(fact.data.get("type")) or {}
    return fact_refs(fact.data.get("value"), tdef.get("fact_refs") or [])


def basis_changes(based_on: dict[str, str] | None, refs: list[str], fingerprints: dict[str, str]) -> list[str]:
    """The facts under a fact that have changed, or come in, since kp basis --record. Empty when nothing is recorded."""
    return [r for r in refs if fingerprints.get(r) != based_on.get(r)] if based_on else []


def status(check_status: str, rstate: str) -> str:
    """One word for the fact's standing, combining the human review and the agent's source check."""
    if rstate == "approved":
        return "human_approved"
    if rstate == "disputed":
        return "human_disputed"
    if rstate == "unclear":
        return "human_unclear"
    return {"supported": "agent_supported", "partially_supported": "agent_partially_supported",
            "unsupported": "unsupported", "conflict": "source_conflict", "not_checked": "not_checked"}[check_status]


def questions(manifest: dict[str, Any]) -> list[dict[str, Any]]:
    """coverage.questions as objects. A plain-text question gets an id from its position (q1, q2 …) and no
    links to facts or open questions."""
    out = []
    for i, q in enumerate((manifest.get("coverage") or {}).get("questions") or [], start=1):
        if isinstance(q, str):
            out.append({"id": f"q{i}", "text": q, "answered_by": [], "open": [], "linked": False,
                        "open_as_answer": False})
        else:
            out.append({"id": q["id"], "text": q["text"], "answered_by": list(q.get("answered_by") or []),
                        "open": list(q.get("open") or []), "linked": True,
                        "open_as_answer": bool(q.get("open_as_answer"))})
    return out


def question_state(q: dict[str, Any], open_status: dict[str, str]) -> str:
    """answered, partly, unanswered or not_linked. An open question that is still open stands in the way
    of an answer, unless the question says that the open questions are its answer (open_as_answer)."""
    if not q["linked"]:
        return "not_linked"
    opens = [o for o in q["open"] if o in open_status]
    if q.get("open_as_answer"):
        return "answered" if opens or q["answered_by"] else "unanswered"
    if q["answered_by"] and not any(open_status[o] == "open" for o in opens):
        return "answered"
    return "partly" if q["answered_by"] or opens else "unanswered"


LABELS: dict[str, dict[str, dict[str, str]]] = {
    "sv": {
        "status": {
            "human_approved": "Granskad och godkänd av människa",
            "human_disputed": "Markerad som fel vid mänsklig granskning",
            "human_unclear": "Markerad som oklar vid mänsklig granskning",
            "agent_supported": "Kontrollerad mot källan av AI-agent, inte granskad av människa",
            "agent_partially_supported": "Delvis stöd i källan enligt AI-agent",
            "unsupported": "Saknar verifierbart källstöd",
            "source_conflict": "Källorna säger olika",
            "not_checked": "Inte kontrollerad mot källan",
        },
        "review": {
            "approved": "Stämmer", "disputed": "Fel", "unclear": "Oklart",
            "needs_rereview": "Ändrad sedan granskningen – behöver granskas igen", "unreviewed": "Inte granskad",
        },
        "verdict": {"correct": "Stämmer", "wrong": "Fel", "unclear": "Oklart"},
        "validity": {"not_yet_valid": "Gäller ännu inte", "valid": "Gäller", "expired": "Har upphört att gälla",
                     "unbounded": "Ingen giltighetsperiod angiven"},
        "needs_recheck": "Granskningsdatumet har passerat – kontrollera mot källan igen",
        "basis": {"direct": "Står i källan", "synthesis": "Sammanställd ur flera källhänvisningar"},
        "observed_on": "Beskriver läget den",
        "agent_review": {
            "ok": "En annan AI-agent har granskat uppgiften mot källan utan anmärkning. Det är ingen mänsklig granskning.",
            "remark": "En annan AI-agent har en anmärkning på uppgiften som inte är åtgärdad",
            "changed": "Ändrad sedan en annan AI-agent granskade den",
        },
        "example": "Påhittat räkneexempel, inte en uppgift ur källan",
        "basis_changed": "En uppgift som den här bygger på har ändrats – kontrollera slutsatsen igen",
    },
    "en": {
        "status": {
            "human_approved": "Reviewed and approved by a human",
            "human_disputed": "Marked wrong in human review",
            "human_unclear": "Marked unclear in human review",
            "agent_supported": "Checked against the source by an AI agent, not reviewed by a human",
            "agent_partially_supported": "Partly supported by the source according to an AI agent",
            "unsupported": "No verifiable source support",
            "source_conflict": "Sources disagree",
            "not_checked": "Not checked against the source",
        },
        "review": {
            "approved": "Correct", "disputed": "Wrong", "unclear": "Unclear",
            "needs_rereview": "Changed since the review – needs a new review", "unreviewed": "Not reviewed",
        },
        "verdict": {"correct": "Correct", "wrong": "Wrong", "unclear": "Unclear"},
        "validity": {"not_yet_valid": "Not yet in force", "valid": "In force", "expired": "No longer in force",
                     "unbounded": "No validity period given"},
        "needs_recheck": "The review date has passed – check against the source again",
        "basis": {"direct": "Stated in the source", "synthesis": "Put together from several citations"},
        "observed_on": "Describes the state on",
        "agent_review": {
            "ok": "Another AI agent has reviewed the fact against its source without remarks. This is not a human review.",
            "remark": "Another AI agent has a remark on the fact that has not been dealt with",
            "changed": "Changed since another AI agent reviewed it",
        },
        "example": "Invented example, not a fact from the source",
        "basis_changed": "A fact that this one builds on has changed – check the conclusion again",
    },
}


def labels(language: str) -> dict[str, Any]:
    return LABELS.get(language.split("-")[0], LABELS["en"])


def release_id(pkg: Package) -> str:
    """A hash of the package's content, reviews included. The same content always gives the same id,
    so every export built from one version of the package carries the same release id."""
    content = {
        "manifest": pkg.manifest,
        "sources": pkg.sources,
        "facts": {fid: {"data": f.data, "statement": f.statement} for fid, f in sorted(pkg.facts.items())},
        "open_questions": pkg.open_questions,
        "conflicts": pkg.conflicts,
        "reviews": sorted((r.data for r in pkg.reviews), key=lambda r: r.get("review_id", "")),
    }
    if pkg.agent_reviews:  # only when there are any, so that packages without them keep their release id
        content["agent_reviews"] = sorted((r.data for r in pkg.agent_reviews), key=lambda r: r.get("id", ""))
    return short_hash(content, 12)
