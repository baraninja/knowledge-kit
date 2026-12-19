"""Where a package stands, from idea to published delivery, and what to do next (`kp progress`).

Everything is read from the package as it is: no state file that can fall out of step. A new Claude Code
session, or another person, can therefore pick up where the work stopped by running `kp progress`.
"""

from __future__ import annotations

import datetime as dt
import json
from typing import Any

from .export import DEFAULT_OUT
from .loader import Package
from .rules import fingerprint, questions, release_id, review_state
from .scaffold import section_pattern
from .validate import validate_package

DONE, PARTLY, TODO, OPTIONAL = "klart", "delvis", "kvar", "valfritt"
PLACEHOLDER_IDS = {"nytt-kunskapspaket"}


def _step(sid: str, label: str, state: str, detail: str = "", next_: str = "", command: str = "",
          optional: bool = False) -> dict[str, Any]:
    return {"id": sid, "label": label, "state": state, "detail": detail, "next": next_, "command": command,
            "optional": optional}


def _review_files(pkg: Package, today: dt.date) -> list[dict[str, Any]]:
    """Review exports lying in the package folder (granskning-*.json) with reviews not yet imported."""
    from .reviews import import_reviews

    out = []
    for f in sorted(pkg.root.glob("granskning-*.json")):
        try:
            rep = import_reviews(pkg, json.loads(f.read_text(encoding="utf-8")), today, apply=False)
        except (ValueError, OSError):
            continue
        if rep["new"] or rep["needs_rereview"]:
            out.append({"file": f.name, "new": len(rep["new"]), "needs_rereview": len(rep["needs_rereview"])})
    return out


def progress(pkg: Package, today: dt.date) -> dict[str, Any]:
    from .distribute import list_deliveries, read_publications
    from .quotes import verify_quotes

    m = pkg.manifest
    root = pkg.root
    arg = str(root)
    rep = validate_package(pkg, today)
    steps = []

    placeholder = m.get("id") in PLACEHOLDER_IDS or str(m.get("purpose", "")).startswith("Beskriv")
    newer_template = None
    try:
        from .scaffold import template_dir
        tv = (template_dir(None) / "TEMPLATE_VERSION").read_text(encoding="utf-8").strip()
        from packaging.version import Version
        if m.get("template_version") and Version(tv) > Version(str(m["template_version"])):
            newer_template = tv
    except Exception:  # noqa: BLE001 - no template configured, or an unreadable version: say nothing
        pass
    steps.append(_step("skapat", "Paketet är skapat och beskrivet", TODO if placeholder else DONE,
                       (f"mallversion {m.get('template_version')}" + (f" (mallen finns i version {newer_template}: kp upgrade-template)" if newer_template else ""))
                       if not placeholder else "manifestet har mallens platshållare",
                       "Beskriv ämne, målgrupp, avgränsning och källor", f"/create-knowledge-package {arg} ämne=… målgrupp=… avgränsning=… källor=…"))

    nf, ns = len(pkg.facts), len(pkg.sources)
    if nf and ns and rep.ok:
        st = _step("underlag", "Underlag med källor", DONE, f"{nf} uppgifter, {ns} källor, valideringen går igenom")
    elif nf:
        st = _step("underlag", "Underlag med källor", PARTLY, f"{len(rep.errors)} valideringsfel: {rep.errors[0]}",
                   "Rätta valideringsfelen", f"kp validate -C {arg}")
    else:
        st = _step("underlag", "Underlag med källor", TODO, "inga uppgifter ännu",
                   "Låt skillen läsa källorna och skriva underlaget (den fortsätter där den slutade)",
                   f"/create-knowledge-package {arg}")
    steps.append(st)

    qs = questions(m)
    unlinked = [q["id"] for q in qs if not q["linked"]]
    unanswered = [q["id"] for q in qs if q["linked"] and not q["answered_by"] and not q["open"]]
    if not nf:
        steps.append(_step("fragor", "Frågorna är kopplade till svaren", TODO, "", "Kommer efter underlaget"))
    elif unlinked or unanswered:
        steps.append(_step("fragor", "Frågorna är kopplade till svaren", PARTLY,
                           "; ".join(x for x in ("okopplade: " + ", ".join(unlinked) if unlinked else "",
                                                 "obesvarade: " + ", ".join(unanswered) if unanswered else "") if x),
                           "Koppla frågorna i coverage.questions med answered_by och open", f"/create-knowledge-package {arg}"))
    else:
        steps.append(_step("fragor", "Frågorna är kopplade till svaren", DONE, f"{len(qs)} frågor"))

    try:
        vq = verify_quotes(pkg)
        n = vq["counts"]
        bad = n.get("not_found", 0) + n.get("found_ignoring_case", 0) + len(vq["changed_sources"])
        missing = [sid for sid, e in vq["sources"].items() if not e["exists"]]
        no_hash = [sid for sid, e in vq["sources"].items() if e.get("hash_state") == "not_recorded"]
        if not nf:
            steps.append(_step("citat", "Citaten är kontrollerade mot källtexterna", TODO, "", "Kommer efter underlaget"))
        elif bad:
            steps.append(_step("citat", "Citaten är kontrollerade mot källtexterna", TODO,
                               f"{n.get('not_found', 0)} citat hittades inte, {len(vq['changed_sources'])} källor har ändrats",
                               "Rätta citaten mot källan", f"/create-knowledge-package {arg}"))
        elif missing:
            steps.append(_step("citat", "Citaten är kontrollerade mot källtexterna", PARTLY,
                               f"{n.get('found', 0)} citat hittade; utan textkopia: {', '.join(missing)}",
                               "Hämta källtexterna med kp snapshot och kör kontrollen", f"/create-knowledge-package {arg}"))
        elif vq.get("not_fetched"):
            steps.append(_step("citat", "Citaten är kontrollerade mot källtexterna", PARTLY,
                               f"{n.get('found', 0)} citat hittade, men textkopiorna för {', '.join(vq['not_fetched'])} är inte hämtade med kp snapshot",
                               "Hämta källornas egen text och kontrollera citaten igen (kp snapshot <käll-id> --force)",
                               f"/create-knowledge-package {arg}"))
        elif no_hash:
            steps.append(_step("citat", "Citaten är kontrollerade mot källtexterna", PARTLY,
                               f"{n.get('found', 0)} citat hittade; content_hash saknas för {', '.join(no_hash)}",
                               "För in content_hash i sources.yaml", f"kp verify-quotes -C {arg} --record-hashes"))
        else:
            steps.append(_step("citat", "Citaten är kontrollerade mot källtexterna", DONE, f"{n.get('found', 0)} citat hittade"))
    except ValueError as exc:
        steps.append(_step("citat", "Citaten är kontrollerade mot källtexterna", TODO, str(exc), "Rätta sources.yaml"))

    readme = root / "README.md"
    readme_text = readme.read_text(encoding="utf-8") if readme.exists() else ""
    skill = root / ".claude" / "skills" / pkg.id / "SKILL.md"
    todo = [x for x, missing in (("avsnittet Om paketet i README.md", "Skriv här vad paketet ska hjälpa till med" in readme_text or not readme_text),
                                 (f"ämnesskillen .claude/skills/{pkg.id}/SKILL.md", not skill.exists())) if missing]
    if not nf:
        steps.append(_step("beskrivning", "README och ämnesskill", TODO, "", "Kommer efter underlaget"))
    elif todo:
        steps.append(_step("beskrivning", "README och ämnesskill", PARTLY if len(todo) == 1 else TODO, "saknas: " + ", ".join(todo),
                           "Låt skillen skriva README-avsnittet och ämnesskillen (kp topic-skill)", f"/create-knowledge-package {arg}"))
    else:
        steps.append(_step("beskrivning", "README och ämnesskill", DONE, f".claude/skills/{pkg.id}/SKILL.md"))

    built = root / DEFAULT_OUT
    current = release_id(pkg)
    built_id = json.loads(built.read_text(encoding="utf-8")).get("release_id") if built.exists() else None
    if built_id == current:
        steps.append(_step("utgava", "Utgåvan är byggd", DONE, f"utgåva {current}"))
    else:
        steps.append(_step("utgava", "Utgåvan är byggd", TODO if rep.ok or not nf else PARTLY,
                           f"exporten är inaktuell (byggd {built_id}, paketet är nu {current})" if built_id else "ingen export ännu",
                           "Bygg exporten", f"kp build -C {arg}"))

    has_web = bool(section_pattern("review-web").search(readme_text))
    steps.append(_step("granskningswebb", "Granskningswebben är kopplad", DONE if has_web else TODO, "",
                       "Koppla granskningswebben så att en sakkunnig kan granska", f"/create-knowledge-review-web {arg}"))
    mcp = root / ".mcp.json"
    has_mcp = mcp.exists() and f"kp-{pkg.id}" in (json.loads(mcp.read_text(encoding="utf-8") or "{}").get("mcpServers") or {})
    steps.append(_step("mcp", "MCP-servern är kopplad och provkörd", DONE if has_mcp else TODO,
                       f".mcp.json har kp-{pkg.id}" if has_mcp else "", "Koppla MCP-servern", f"/create-knowledge-mcp {arg}"))

    sources = pkg.source_index()
    records = [r.data for r in pkg.reviews]
    states = [review_state(fid, fingerprint(f, sources), records) for fid, f in pkg.facts.items()]
    approved = sum(1 for s in states if s["human_approved"])
    wrong = sum(1 for s in states if s["state"] in ("disputed", "human_disputed", "wrong"))
    unclear = sum(1 for s in states if s["state"] in ("unclear", "human_unclear"))
    rereview = sum(1 for s in states if s["needs_rereview"])
    pending = _review_files(pkg, today)
    detail = f"{approved} av {nf} godkända" + (f", {wrong} markerade Fel" if wrong else "") + \
        (f", {unclear} Oklara" if unclear else "") + (f", {rereview} ändrade sedan granskningen" if rereview else "")
    if pending:
        p = pending[0]
        steps.append(_step("granskning", "En sakkunnig har granskat uppgifterna", PARTLY,
                           detail + f"; {p['file']} har {p['new']} granskningar som inte är införda",
                           "För in granskningen: torrkör först, kör sedan samma kommando med --apply och bygg en ny utgåva",
                           f"kp review import {p['file']} -C {arg}"))
    elif nf and approved == nf:
        steps.append(_step("granskning", "En sakkunnig har granskat uppgifterna", DONE, detail))
    elif wrong or unclear or rereview:
        steps.append(_step("granskning", "En sakkunnig har granskat uppgifterna", PARTLY, detail,
                           "Rätta eller förtydliga uppgifterna som markerats Fel eller Oklart, och låt dem granskas igen",
                           f"kp status -C {arg}"))
    else:
        steps.append(_step("granskning", "En sakkunnig har granskat uppgifterna", PARTLY if approved else TODO, detail,
                           "Låt en sakkunnig granska i granskningswebben och exportera bedömningarna till paketmappen",
                           f"kp review-web -C {arg}"))

    if pkg.agent_reviews:
        from .agent_review import summary
        c = summary(pkg)["states"]
        left = c["never"] + c["changed"]
        steps.append(_step("ai-granskning", "Oberoende AI-granskning (ersätter inte den mänskliga)", DONE if not left + c["remark"] else PARTLY,
                           f"{c['ok']} utan anmärkning, {c['remark']} med anmärkning, {left} väntar",
                           "Rätta anmärkningarna och låt ändrade uppgifter granskas igen", f"kp agent-review queue -C {arg}", optional=True))

    deliveries = list_deliveries(root)
    now = [d for d in deliveries if d["release_id"] == current and d["checked_ok"]]
    if now:
        kinds = ", ".join(sorted({d["format"] for d in now}))
        level = "granskad utgåva" if any(d["review_level"] == "reviewed" for d in now) else \
            "testutgåva (delvis granskad)" if any(d["review_level"] == "partly_reviewed" for d in now) else "testutgåva (inte granskad)"
        steps.append(_step("leverans", "En leverans är byggd och kontrollerad", DONE, f"{kinds}, {level}"))
    elif deliveries:
        steps.append(_step("leverans", "En leverans är byggd och kontrollerad", PARTLY,
                           f"senaste leveransen gäller utgåva {deliveries[-1]['release_id']}, inte {current}",
                           "Bygg leveransen igen från den nya utgåvan", f"/distribute-knowledge-package {arg}"))
    else:
        steps.append(_step("leverans", "En leverans är byggd och kontrollerad", TODO, "",
                           "Välj distributionsform och bygg en leverans", f"/distribute-knowledge-package {arg}"))

    pubs = read_publications(root)
    pub_now = [p for p in pubs if p.get("release_id") == current]
    if pub_now:
        steps.append(_step("publicerad", "Leveransen är publicerad", DONE,
                           "; ".join(f"{p['format']}: {p['where']} ({p['published_on']})" for p in pub_now), optional=True))
    else:
        steps.append(_step("publicerad", "Leveransen är publicerad", PARTLY if pubs else OPTIONAL,
                           f"senast publicerat: utgåva {pubs[-1]['release_id']}" if pubs else "publicering är ett eget val",
                           "Publicera när leveransen är kontrollerad och innehållet granskat",
                           f"/distribute-knowledge-package {arg} publicera", optional=True))

    if rep.ok and nf:
        from .recheck import queue
        q = queue(pkg, today)
        due = q["sources"] + [{"source": s} for s in q["not_this_run"]]
        steps.append(_step("underhall", "Källorna är kontrollerade i tid", TODO if due else DONE,
                           f"{len(due)} källor ska kontrolleras igen" if due else f"inget att kontrollera inom {q['horizon_days']} dagar",
                           "Kontrollera uppgifterna mot källorna igen", f"/maintain-knowledge-package {arg}"))

    nxt = next((s for s in steps if s["state"] in (TODO, PARTLY) and s["next"] and not s["optional"]), None)
    if pending:  # a reviewer's verdicts waiting in the folder come first: they change the release
        nxt = next(s for s in steps if s["id"] == "granskning")
    if nxt is None:
        nxt = next((s for s in steps if s["state"] in (TODO, PARTLY, OPTIONAL) and s["next"]), None)
    tip = None
    if nf and rep.ok and approved < nf and not now:
        tip = (f"Du kan redan nu bygga en testleverans för att prova paketet: /distribute-knowledge-package {arg}. "
               "Den märks som testutgåva tills alla uppgifter är granskade.")
    return {"package_id": pkg.id, "title": m.get("title"), "path": arg, "release_id": current, "today": today.isoformat(),
            "steps": steps, "next": nxt, "tip": tip, "deliveries": deliveries, "publications": pubs}


def render(p: dict[str, Any]) -> str:
    lines = [f"Läget för {p['title']} ({p['package_id']}), utgåva {p['release_id']}", f"  {p['path']}", ""]
    for i, s in enumerate(p["steps"], start=1):
        lines.append(f"  [{s['state']:>8}] {i:>2}. {s['label']}" + (f" – {s['detail']}" if s["detail"] else ""))
    lines.append("")
    if p["next"]:
        lines.append(f"Nästa steg: {p['next']['next']}.")
        if p["next"]["command"]:
            lines.append(f"  {p['next']['command']}")
    else:
        lines.append("Alla steg är klara.")
    if p["tip"]:
        lines.append(p["tip"])
    return "\n".join(lines) + "\n"

