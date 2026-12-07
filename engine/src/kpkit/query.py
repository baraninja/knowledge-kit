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


_WORD = re.compile(r"[\wåäöÅÄÖ]+", re.UNICODE)
# Common Swedish endings, longest first. Only used to compare words, never shown.
_ENDINGS = ("ningarna", "ningar", "ningen", "arnas", "ernas", "ornas", "arna", "erna", "orna", "heten", "heter",
            "ande", "ende", "aste", "are", "ast", "ens", "ets", "ar", "er", "or", "en", "et", "na", "a", "e", "s")


def _tokens(text: str) -> list[str]:
    return [t for t in (w.casefold() for w in _WORD.findall(text)) if len(t) >= 2]


def stem(word: str) -> str:
    """A light Swedish stem: the word without its longest common ending, if at least four letters remain."""
    for e in _ENDINGS:
        if word.endswith(e) and len(word) - len(e) >= 4:
            return word[: -len(e)]
    return word


def _haystack(f: dict[str, Any]) -> str:
    return " ".join([f["id"], f["title"], f["statement"], " ".join(f["topics"]), f["type"], " ".join(f.get("aliases") or []),
                     json.dumps(f.get("value"), ensure_ascii=False) if f.get("value") is not None else ""]).casefold()


def _common_suffix(a: str, b: str) -> int:
    n = 0
    while n < min(len(a), len(b)) and a[-1 - n] == b[-1 - n]:
        n += 1
    return n


def _match(token: str, hay: str, words: set[str]) -> float:
    """1 for a whole or partial word (also after removing a common ending), 0.5 when the token and a word in the
    fact share the last part of a compound (lönekostnader – personalkostnader), else 0."""
    if token in hay:
        return 1.0
    s = stem(token)
    if len(s) >= 4 and s in hay:
        return 1.0
    if len(token) >= 9:
        for w in words:
            n = _common_suffix(token, w)
            # Two compounds with the same last part, each with a first part of its own (lönekostnader –
            # personalkostnader). A word that is only the last part (semesterlagen – lagen) does not count.
            if n >= 6 and len(token) - n >= 3 and len(w) - n >= 3:
                return 0.5
    return 0.0


def _alternatives(token: str, aliases: list[list[str]]) -> list[str]:
    """The token and, if it belongs to a group in the manifest's search_aliases, the other words of that group."""
    out = [token]
    s = stem(token)
    for group in aliases:
        terms = [t.casefold() for t in group]
        if any(token == t or s == stem(t) for t in terms):
            out += [t for t in terms if t not in out]
    return out


def _token_score(token: str, f: dict[str, Any], aliases: list[list[str]]) -> float:
    hay, title = _haystack(f), f["title"].casefold()
    words = set(_tokens(hay))
    best = 0.0
    for alt in _alternatives(token, aliases):
        m = _match(alt, hay, words)
        if m and _match(alt, title, set(_tokens(title))):
            m *= 2  # a match in the title counts double
        best = max(best, m)
    return best


def _envelope(export: dict[str, Any], today: dt.date) -> dict[str, Any]:
    return {"package_id": export["package"]["id"], "release_id": export["release_id"],
            "built_at": export["built_at"], "today": today.isoformat()}


def _suggest(wanted: str, ids: list[str]) -> list[str]:
    return difflib.get_close_matches(wanted, ids, n=3, cutoff=0.5)


def search(export: dict[str, Any], today: dt.date, query: str = "", topic: str | None = None, type: str | None = None,
           status: str | None = None, needs_review: bool | None = None) -> list[dict[str, Any]]:
    """Facts matching the query and filters, best first. One or two words: any match. Longer queries: at
    least half of the words must match. A word matches whole, in part, after removing a common Swedish ending,
    through a group in the manifest's search_aliases or a fact's aliases, or (with half weight) by sharing the
    last part of a compound word. Matches in the title count double."""
    qt = _tokens(query)
    aliases = export["package"].get("search_aliases") or []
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
            scores = [_token_score(t, f, aliases) for t in qt]
            if sum(1 for x in scores if x > 0) < need:
                continue
            hits.append((sum(scores), f))
        else:
            hits.append((0, f))
    hits.sort(key=lambda h: (-h[0], h[1]["id"]))
    return [f for _, f in hits]
