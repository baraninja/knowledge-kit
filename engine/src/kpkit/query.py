"""Reading an export: verification view, search and id suggestions. Shared by the MCP server and `kp search`.

No dependency on the MCP SDK, so the CLI can use it without the mcp extra.
"""

from __future__ import annotations

import datetime as dt
import difflib
import json
import os
import re
from typing import Any

from .rules import needs_recheck, today_in, validity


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


def search(export: dict[str, Any], today: dt.date, query: str = "", topic: str | None = None, type: str | None = None,
           status: str | None = None, needs_review: bool | None = None) -> list[dict[str, Any]]:
    """Facts matching the query and filters, best first. One or two words: any match. Longer queries: at
    least half of the words must match. Matches in the title count double."""
    qt = _tokens(query)
    need = 1 if len(qt) <= 2 else (len(qt) + 1) // 2
    hits: list[tuple[int, dict[str, Any]]] = []
    for f in export["facts"]:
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
            if sum(1 for t in qt if t in _haystack(f)) < need:
                continue
            hits.append((_score(qt, f), f))
        else:
            hits.append((0, f))
    hits.sort(key=lambda h: (-h[0], h[1]["id"]))
    return [f for _, f in hits]
