"""Independent review by AI agents: who reviewed which version of a fact, and what is left to review (`kp agent-review`).

The records are kept apart from the human reviews in reviews/ and never change a fact's status. They answer two
questions: which facts has nobody but their author read, and which have been corrected since they were reviewed.
A correction can bring in a new error, so a corrected fact comes back in the queue until its new version is reviewed.
"""

from __future__ import annotations

import datetime as dt
import json
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker

from .loader import Package, load_schema
from .reviews import agent_review_id
from .rules import agent_review_state, agent_round_order, fingerprint, parse_date

FORMAT = "kp-agent-review/1"
VERDICTS = {"ok": "håller", "imprecise": "oprecist", "misleading": "missvisande", "wrong": "fel", "not_assessable": "går inte att bedöma"}


class AgentReviewError(ValueError):
    pass


def states(pkg: Package) -> dict[str, dict[str, Any]]:
    """For each fact: its fingerprint and state: never, changed, remark or ok."""
    sources, rounds, out = pkg.source_index(), [r.data for r in pkg.agent_reviews], {}
    for fid, fact in sorted(pkg.facts.items()):
        fp = fingerprint(fact, sources)
        st = agent_review_state(fid, fp, rounds)
        out[fid] = {"fact_id": fid, "fingerprint": fp, "state": st["state"] if st else "never", "latest": st}
    return out


def queue(pkg: Package, parts: int = 1, only: set[str] | None = None) -> dict[str, Any]:
    """The facts to review: never reviewed, or changed since. Split into parts for agents working side by side, with
    facts from the same source kept together, so that each source is read by as few agents as possible."""
    st = states(pkg)
    todo = [s for s in st.values() if s["state"] in ("never", "changed") and (only is None or s["fact_id"] in only)]
    groups: dict[str, list[dict[str, Any]]] = {}
    for s in todo:
        cites = pkg.facts[s["fact_id"]].data.get("citations") or []
        item = {"fact_id": s["fact_id"], "fingerprint": s["fingerprint"], "state": s["state"]}
        if s["state"] == "changed":  # the reviewer sees what the remark was, and checks whether it is solved
            item["earlier"] = {"verdict": s["latest"]["verdict"], "comment": s["latest"]["comment"]}
        groups.setdefault(cites[0]["source"] if cites else "", []).append(item)
    buckets: list[list[dict[str, Any]]] = [[] for _ in range(max(1, parts))]
    for g in sorted(groups.values(), key=len, reverse=True):
        min(buckets, key=len).extend(g)
    return {"total": len(todo), "facts": len(st), "parts": [b for b in buckets if b],
            "open_remarks": [s["fact_id"] for s in st.values() if s["state"] == "remark"]}


INSTRUCTIONS = """Du granskar uppgifter i kunskapspaketet {title}. Du har inte skrivit eller rättat någon av dem. Har du det, säg ifrån och avbryt.

För varje uppgift nedan:
1. Läs den med `kp show <id> -C {root}`.
2. Läs stället i källan, i {root}/snapshots/<käll-id>.txt. Saknas textkopian läser du källan på dess adress. Går den inte att läsa är svaret not_assessable.
3. Pröva var för sig: rubriken, texten, det strukturerade värdet, platsen och citatet. Är något starkare, bredare eller säkrare än källan? Saknas ett villkor, en population eller ett tal? Säger en annan uppgift i paketet emot (`kp search`)?
4. Har uppgiften en tidigare anmärkning (earlier), kontrollera att den är löst och att rättelsen inte har fört in ett nytt fel.

Ändra ingenting i paketet. Svara med en JSON-fil:
{{"reviewer": "<modell och roll>", "independent": true, "method": "<kort: vad du läste>", "items": [
  {{"fact_id": "…", "fingerprint": "<samma som nedan>", "verdict": "ok|imprecise|misleading|wrong|not_assessable", "comment": "<vad som är fel, vad källan säger och var>"}}]}}
comment krävs för allt utom ok. Sätt aldrig independent till true om du har skrivit uppgiften.

Uppgifter:
"""


def brief(pkg: Package, part: list[dict[str, Any]]) -> str:
    return INSTRUCTIONS.format(title=pkg.manifest["title"], root=pkg.root) + "\n".join(json.dumps(i, ensure_ascii=False) for i in part) + "\n"


def import_round(pkg: Package, data: dict[str, Any], today: dt.date, apply: bool = False) -> dict[str, Any]:
    """Check a reviewer's answer, and with apply write it as one record. Verdicts on another version than the current
    one are left out: the fact has changed since the reviewer read it."""
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        raise AgentReviewError("filen ska ha reviewer, independent och items")
    st = states(pkg)
    keep, stale, unknown = [], [], []
    for it in data["items"]:
        fid = it.get("fact_id") if isinstance(it, dict) else None
        (unknown if fid not in st else keep if it.get("fingerprint") == st[fid]["fingerprint"] else stale).append(it)
    record = {"format": FORMAT, **{k: data[k] for k in ("reviewer", "independent", "method") if k in data},
              "reviewed_on": data.get("reviewed_on") or today.isoformat(),
              "recorded_at": dt.datetime.now(dt.UTC).isoformat(), "items": keep}
    record["id"] = agent_review_id(record)
    rep: dict[str, Any] = {"id": record["id"], "items": len(keep), "stale": [i["fact_id"] for i in stale],
                           "unknown": [str((i or {}).get("fact_id") if isinstance(i, dict) else i) for i in unknown], "state": "empty"}
    if not keep:
        return rep
    errs = sorted(Draft202012Validator(load_schema("agent-review.schema.json"), format_checker=FormatChecker()).iter_errors(record), key=str)
    if errs:
        raise AgentReviewError("; ".join(f"{'/'.join(map(str, e.absolute_path)) or '(rot)'}: {e.message}" for e in errs[:5]))
    if parse_date(record["reviewed_on"]) > today:
        raise AgentReviewError("reviewed_on ligger i framtiden")
    rep["verdicts"] = {v: n for v in VERDICTS if (n := sum(1 for i in keep if i["verdict"] == v))}
    same = next((r for r in pkg.agent_reviews if all(r.data.get(k) == record.get(k) for k in ("reviewer", "reviewed_on", "items"))), None)
    path = same.path if same else pkg.root / "agent-reviews" / f"{record['id']}.json"
    rep["id"], rep["file"], rep["state"] = path.stem, pkg.rel(path), "already" if same else "new"
    if apply and not same:
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps(record, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
        rep["state"] = "written"
    return rep


def summary(pkg: Package) -> dict[str, Any]:
    """The present state, and the verdicts of each fact's first and latest review: before and after corrections."""
    st = states(pkg)
    first: dict[str, int] = {}
    latest: dict[str, int] = {}
    seen: dict[str, list[str]] = {}
    for r in sorted((r.data for r in pkg.agent_reviews), key=agent_round_order):
        for it in r["items"]:
            if it["fact_id"] in st:
                seen.setdefault(it["fact_id"], []).append(it["verdict"])
    for v in seen.values():
        first[v[0]] = first.get(v[0], 0) + 1
        latest[v[-1]] = latest.get(v[-1], 0) + 1
    count = {k: sum(1 for s in st.values() if s["state"] == k) for k in ("ok", "remark", "changed", "never")}
    return {"facts": len(st), "states": count, "first_verdicts": first, "latest_verdicts": latest, "rounds": len(pkg.agent_reviews),
            "remarks": [{"fact_id": s["fact_id"], "verdict": s["latest"]["verdict"], "comment": s["latest"]["comment"]}
                        for s in st.values() if s["state"] == "remark"]}


def render_summary(s: dict[str, Any]) -> str:
    c = s["states"]
    lines = [f"Oberoende AI-granskning av {s['facts']} uppgifter ({s['rounds']} omgångar). Den ersätter inte mänsklig granskning.",
             f"  utan anmärkning: {c['ok']}", f"  anmärkning kvar: {c['remark']}", f"  ändrade sedan granskningen: {c['changed']}",
             f"  aldrig granskade: {c['never']}"]
    for key, label in (("first_verdicts", "Första bedömningen"), ("latest_verdicts", "Senaste bedömningen")):
        if s[key]:
            lines.append(f"{label}: " + ", ".join(f"{VERDICTS[v]} {s[key][v]}" for v in VERDICTS if v in s[key]))
    lines += [f"- {r['fact_id']} ({VERDICTS[r['verdict']]}): {r['comment']}" for r in s["remarks"]]
    return "\n".join(lines) + "\n"
