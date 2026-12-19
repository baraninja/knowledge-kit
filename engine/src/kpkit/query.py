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

__all__ = ["search", "search_notes", "stem"]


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


def _envelope(export: dict[str, Any], today: dt.date) -> dict[str, Any]:
    return {"package_id": export["package"]["id"], "release_id": export["release_id"],
            "built_at": export["built_at"], "today": today.isoformat()}


def _suggest(wanted: str, ids: list[str]) -> list[str]:
    return difflib.get_close_matches(wanted, ids, n=3, cutoff=0.5)
