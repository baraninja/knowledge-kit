"""`kp`: validate, build, inspect and import reviews for a knowledge package. Works offline."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

import yaml

from . import __version__
from .export import DEFAULT_OUT, ValidationFailed, build_export, write_export
from .loader import PackageNotFound, find_package_root, load_package
from .reviews import import_reviews, render_import
from .rules import (
    agent_review_state,
    basis_changes,
    builds_on,
    fingerprint,
    labels,
    needs_recheck,
    question_state,
    questions,
    review_by_effective,
    review_state,
    status,
    today_in,
    validity,
)
from .validate import validate_package


def _today(args: argparse.Namespace, tz: str | None) -> dt.date:
    return dt.date.fromisoformat(args.today) if getattr(args, "today", None) else today_in(tz)


def _load(args: argparse.Namespace):
    root = find_package_root(Path(args.package) if args.package else None)
    pkg = load_package(root)
    return pkg, _today(args, pkg.manifest.get("timezone") if isinstance(pkg.manifest, dict) else None)


def _print_report(rep, as_json: bool) -> None:
    if as_json:
        print(json.dumps(rep.as_dict(), ensure_ascii=False, indent=1))
        return
    for e in rep.errors:
        print(f"FEL: {e}")
    for w in rep.warnings:
        print(f"varning: {w}")
    print("Valideringen gick igenom." if rep.ok else f"Valideringen misslyckades: {len(rep.errors)} fel.")


def cmd_validate(args) -> int:
    pkg, today = _load(args)
    rep = validate_package(pkg, today)
    _print_report(rep, args.json)
    return 0 if rep.ok else 1


def cmd_build(args) -> int:
    pkg, today = _load(args)
    try:
        export = build_export(pkg, today)
    except ValidationFailed as exc:
        _print_report(exc.report, False)
        print("Ingen export skrevs.")
        return 1
    out = Path(args.out) if args.out else pkg.root / DEFAULT_OUT
    write_export(export, out)
    s = export["summary"]
    print(f"Utgåva {export['release_id']} av {pkg.id}: {s['facts']} uppgifter, {s['sources']} källor -> {out}")
    for k, n in s["by_status"].items():
        print(f"  {labels(pkg.manifest['language'])['status'][k]}: {n}")
    if s["needs_rereview"]:
        print(f"  Behöver granskas igen efter ändring: {s['needs_rereview']}")
    if export["warnings"]:
        print(f"{len(export['warnings'])} varningar (kör `kp validate` för att se dem).")
    return 0


def _fact_rows(pkg, today):
    sources = pkg.source_index()
    records = [r.data for r in pkg.reviews]
    for fid, fact in sorted(pkg.facts.items()):
        fp = fingerprint(fact, sources)
        rs = review_state(fid, fp, records)
        rb = review_by_effective(fact.data, sources)
        yield fid, fact, fp, rs, rb, needs_recheck(rb, today)


def cmd_status(args) -> int:
    pkg, today = _load(args)
    rep = validate_package(pkg, today)
    if not rep.ok:
        _print_report(rep, False)
        return 1
    lab = labels(pkg.manifest["language"])
    m = pkg.manifest
    print(f"{m['title']} ({pkg.id}), mallversion {m['template_version']}, dag {today}")
    print(f"Syfte: {m['purpose']}")
    rows = list(_fact_rows(pkg, today))
    st = {fid: status(fact.data["check"]["status"], rs["state"]) for fid, fact, _fp, rs, _rb, _rc in rows}
    oq_status = {q["id"]: q["status"] for q in pkg.open_questions}
    print("\nFrågor paketet ska kunna besvara:")
    qs = questions(m)
    for q in qs:
        if not q["linked"]:
            print(f"  - {q['text']}")
            continue
        state = {"answered": "besvarad", "partly": "delvis besvarad", "unanswered": "inte besvarad"}[question_state(q, oq_status)]
        if q["open_as_answer"]:
            state += " (svaret är de öppna frågorna)"
        print(f"  - [{q['id']}] {q['text']} – {state}")
        for fid in q["answered_by"]:
            print(f"      uppgift {fid}: {lab['status'].get(st.get(fid, ''), 'okänd uppgift')}")
        for o in q["open"]:
            print(f"      öppen fråga {o} ({oq_status.get(o, 'okänd')})")
    if qs and not any(q["linked"] for q in qs):
        print("  (Frågorna är inte kopplade till uppgifter. Skriv dem som {id, text, answered_by, open} i manifestet\n"
              "   för att se vilka som är besvarade.)")
    by: dict[str, list[str]] = {}
    for fid, fact, _fp, rs, _rb, _rc in rows:
        by.setdefault(status(fact.data["check"]["status"], rs["state"]), []).append(fid)
    print(f"\nUppgifter: {len(rows)}")
    for k, ids in sorted(by.items()):
        print(f"  {lab['status'][k]} ({len(ids)}): {', '.join(ids)}")
    rere = [r[0] for r in rows if r[3]["needs_rereview"]]
    stale = [f"{r[0]} ({r[4]})" for r in rows if r[5]]
    print(f"\nBehöver granskas igen efter ändring: {', '.join(rere) or 'inga'}")
    print(f"Granskningsdatum passerat: {', '.join(stale) or 'inga'}")
    oq = [q for q in pkg.open_questions if q["status"] == "open"]
    print(f"\nÖppna frågor ({len(oq)}):")
    for q in oq:
        print(f"  - {q['id']}: {q['question']}")
    print(f"Källkonflikter ({len(pkg.conflicts)}):")
    for c in pkg.conflicts:
        print(f"  - {c['id']} [{c['resolution']['status']}]: {c['subject']}")
    return 0


def cmd_show(args) -> int:
    from .query import _suggest
    pkg, today = _load(args)
    notes = {n["id"]: n for n in [*pkg.conflicts, *pkg.open_questions] if isinstance(n, dict) and "id" in n}
    code = 0
    for i, wanted in enumerate(args.id):
        if i:
            print("\n" + "-" * 60 + "\n")
        if wanted in pkg.facts:
            _show_fact(pkg, pkg.facts[wanted], today)
        elif wanted in notes:
            _show_note(notes[wanted], pkg)
        else:
            hint = _suggest(wanted, [*pkg.facts, *notes])
            print(f"Okänt ID: {wanted}" + (f". Menade du: {', '.join(hint)}?" if hint else ""), file=sys.stderr)
            code = 2
    return code


def _show_note(n, pkg) -> None:
    if "observations" in n:
        res = n["resolution"]
        state = {"open": "olöst", "resolved": "löst", "both_valid_in_context": "båda gäller, i olika sammanhang"}[res["status"]]
        print(f"{n['id']} – {n['subject']} [källkonflikt, {state}]\n")
        for o in n["observations"]:
            loc = f", {o['locator']['kind']} {o['locator']['value']}" if o.get("locator") else ""
            print(f"  - [{o['source']}{loc}] {o['value']}")
        if res.get("preferred_source"):
            print(f"Företräde: {res['preferred_source']}")
        if res.get("explanation"):
            print(f"Förklaring: {res['explanation']}")
    else:
        state = {"open": "öppen", "answered": "besvarad", "wont_answer": "besvaras inte"}[n["status"]]
        print(f"{n['id']} – {n['question']} [öppen fråga, {state}]")
        for key, label in (("answer", "Svar"), ("note", "Anteckning")):
            if n.get(key):
                print(f"{label}: {n[key]}")
        if n.get("sources"):
            print(f"Källor: {', '.join(n['sources'])}")
    for f in n.get("facts") or []:
        print(f"Uppgift: {f}" + (f" – {pkg.facts[f].data['title']}" if f in pkg.facts else ""))


def _show_fact(pkg, fact, today) -> None:
    lab = labels(pkg.manifest.get("language", "sv"))
    sources = pkg.source_index()
    d = fact.data
    fp = fingerprint(fact, sources)
    rs = review_state(d["id"], fp, [r.data for r in pkg.reviews])
    rb = review_by_effective(d, sources)
    print(f"{d['id']} – {d['title']} [{d['type']}]")
    print(f"\n{fact.statement}\n")
    if "value" in d:
        print("Värde: " + json.dumps(d["value"], ensure_ascii=False))
    print("Källor:")
    for c in d["citations"]:
        s = sources.get(c["source"], {})
        print(f"  - [{c['source']}] {s.get('publisher')}: {s.get('title')} – {c['locator']['kind']} {c['locator']['value']}\n    {s.get('url')}")
        if c.get("quote"):
            print(f"    \"{c['quote']}\"")
        if c.get("assessment"):
            print("    Bedömning i källan: " + json.dumps(c["assessment"], ensure_ascii=False))
        if s.get("interest"):
            print(f"    Utgivarens intresse: {s['interest']}")
    if d.get("example"):
        print(f"{lab['example']}: {d['example']}")
    refs = builds_on(fact, pkg.manifest)
    if refs:
        fps = {i: fingerprint(f, sources) for i, f in pkg.facts.items() if i in refs}
        changed = basis_changes(d["check"].get("based_on"), refs, fps)
        print("Bygger på: " + ", ".join(r + (" (ändrad)" if r in changed else "") for r in refs))
    print(f"Status: {lab['status'][status(d['check']['status'], rs['state'])]}")
    print(f"Källkontroll: {d['check']['status']} av {d['check']['checked_by']} {d['check']['checked_on']}"
          + (f" – {d['check']['note']}" if d['check'].get('note') else ""))
    if d["check"].get("basis") == "synthesis":
        print(f"Grund: {lab['basis']['synthesis']}")
    if d.get("observed_on"):
        print(f"{lab['observed_on']} {d['observed_on']}")
    if d.get("aliases"):
        print(f"Andra ord för samma sak: {', '.join(d['aliases'])}")
    print(f"Mänsklig granskning: {lab['review'][rs['state']]}")
    for r in rs["history"]:
        cur = "aktuell version" if r["fingerprint"] == fp else "tidigare version"
        print(f"  - {r['reviewed_at'][:10]} {r['reviewer']}: {lab['verdict'][r['verdict']]} ({cur})" + (f" – {r['comment']}" if r['comment'] else ""))
    ar = agent_review_state(d["id"], fp, [r.data for r in pkg.agent_reviews])
    if ar:
        print(f"Oberoende AI-granskning: {lab['agent_review'][ar['state']]} ({ar['reviewed_on']}, {ar['reviewer']})"
              + (f" – {ar['comment']}" if ar.get("comment") and ar["state"] != "ok" else ""))
    for what, items in (("Källkonflikt", pkg.conflicts), ("Öppen fråga", pkg.open_questions)):
        for n in items:
            if d["id"] in (n.get("facts") or []) and n.get("status", "open") == "open":
                print(f"{what}: {n['id']} – {n.get('subject') or n.get('question')}")
    print(f"Granskas igen senast: {rb or 'ej angivet'}" + (f" – {lab['needs_recheck']}" if needs_recheck(rb, today) else ""))
    print(f"Giltighet: {lab['validity'][validity(d, today)]}")
    print(f"Fingeravtryck: {fp}")


def cmd_review_import(args) -> int:
    pkg, today = _load(args)
    try:
        export = json.loads(Path(args.file).read_text(encoding="utf-8"))
        report = import_reviews(pkg, export, today, apply=args.apply)
    except (ValueError, json.JSONDecodeError) as exc:
        print(f"FEL: {exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=1))
    else:
        print(render_import(report, args.apply), end="")
    return 0


def cmd_recheck(args) -> int:
    from .recheck import RecheckError, append_log, brief, import_results, queue, render, render_queue
    from .validate import validate_package
    pkg, today = _load(args)
    rep = validate_package(pkg, today)
    if not rep.ok:
        print("FEL: paketet går inte igenom valideringen. Kör kp validate och rätta det först.", file=sys.stderr)
        for e in rep.errors[:10]:
            print(f"  {e}", file=sys.stderr)
        return 1
    try:
        if args.recheck_cmd == "queue":
            q = queue(pkg, today, args.horizon, args.max_sources, args.only, args.all)
            print(json.dumps(q, ensure_ascii=False, indent=1) if args.json else render_queue(q))
        elif args.recheck_cmd == "brief":
            q = queue(pkg, today, args.horizon, 10**6, args.source)
            print(brief(pkg, args.source, today, q))
        else:
            results = json.loads(Path(args.file).read_text(encoding="utf-8"))
            res = import_results(pkg, results, today, apply=args.apply)
            if args.apply:
                res["log"] = pkg.rel(append_log(pkg, res))
            print(json.dumps(res, ensure_ascii=False, indent=1) if args.json else render(pkg, res, markdown=args.markdown))
    except (RecheckError, json.JSONDecodeError, FileNotFoundError) as exc:
        print(f"FEL: {exc}", file=sys.stderr)
        return 1
    return 0


def _export_path(args, root: Path) -> Path:
    export = getattr(args, "export", None)
    if not export:
        return root / DEFAULT_OUT
    if "${" in export:
        import os

        from .mcp_setup import expand
        export = expand(export, {**os.environ, "CLAUDE_PROJECT_DIR": os.environ.get("CLAUDE_PROJECT_DIR") or str(root)})
    return Path(export).resolve()


def cmd_mcp(args) -> int:
    import os

    from .mcp_server import ExportError, run
    from .mcp_setup import expand
    package = args.package
    if package and "${" in package:  # a client that did not expand ${CLAUDE_PROJECT_DIR:-.} itself
        package = expand(package, dict(os.environ))
    if args.export and not package:  # a plugin: the export travels without the package
        export = Path(expand(args.export, dict(os.environ))).resolve()
    else:
        export = _export_path(args, find_package_root(Path(package) if package else None))
    try:
        run(export)
    except ExportError as exc:
        print(f"FEL: {exc}", file=sys.stderr)
        return 1
    return 0


def cmd_mcp_http(args) -> int:
    import os

    from .http_server import find_exports, serve
    from .mcp_server import ExportError
    paths = [Path(e).resolve() for e in args.export or []]
    if not paths and not args.export_dir:
        paths = [find_package_root(Path(args.package) if args.package else None) / DEFAULT_OUT]
    try:
        exports = find_exports(paths, Path(args.export_dir).resolve() if args.export_dir else None)
        token = os.environ.get("KP_MCP_TOKEN") or None
        if not token and args.host not in ("127.0.0.1", "localhost", "::1"):
            print("varning: KP_MCP_TOKEN är inte satt – tjänsten är öppen för alla som når den", file=sys.stderr)
        print(f"MCP över HTTP på http://{args.host}:{args.port}/<paket-id>/mcp, {len(exports)} paket"
              + (" (token krävs)" if token else ""), file=sys.stderr)
        serve(exports, args.host, args.port, token)
    except (ExportError, FileNotFoundError, ValueError) as exc:
        print(f"FEL: {exc}", file=sys.stderr)
        return 1
    return 0


def cmd_progress(args) -> int:
    from .progress import progress, render
    pkg, today = _load(args)
    p = progress(pkg, today)
    print(json.dumps(p, ensure_ascii=False, indent=1) if args.json else render(p), end="" if not args.json else "\n")
    return 0


def cmd_topic_skill(args) -> int:
    from .topic_skill import check_text, read_guidance, render
    pkg, _ = _load(args)
    text = render(pkg.manifest, args.target, guidance=read_guidance(pkg.root))
    problems = check_text(text, args.target)
    for p in problems:
        print(f"FEL: {p}", file=sys.stderr)
    print(text, end="")
    return 1 if problems else 0


def cmd_package(args) -> int:
    from .distribute import BUILDERS, check_delivery, prepare, render_check, save_check
    pkg, today = _load(args)
    try:
        export, export_path, release = prepare(pkg, today)
    except ValidationFailed as exc:
        _print_report(exc.report, False)
        print("Ingen leverans byggdes: paketet validerar inte.")
        return 1
    review = release["review"]
    if args.require_reviewed and review["level"] != "reviewed":
        print(f"Ingen leverans byggdes: {review['human_approved']} av {review['facts']} uppgifter är granskade och "
              "godkända av en människa (--require-reviewed).")
        return 1
    opts = {}
    if args.format == "claude-plugin":
        opts = {"runner": args.runner, "engine_source": args.engine_source, "mcp_url": args.mcp_url, "token_env": args.token_env}
    elif args.format == "remote-mcp":
        opts = {"url": args.url, "engine_source": args.engine_source}
    out = Path(args.out).resolve() if args.out else None
    rec = BUILDERS[args.format](pkg, export, export_path, release, out, **opts)
    d = (out or pkg.root / "dist" / "leveranser" / release["release_id"]) / args.format
    res = check_delivery(d, run=not args.no_run, docker=args.docker)
    save_check(d, res)
    if args.json:
        print(json.dumps({"record": rec, "check": res}, ensure_ascii=False, indent=1))
    else:
        level = {"reviewed": "granskad", "partly_reviewed": f"TESTUTGÅVA, {review['human_approved']} av {review['facts']} granskade",
                 "unreviewed": "TESTUTGÅVA, inte granskad"}[review["level"]]
        print(f"Utgåva {release['release_id']} av {pkg.id} ({level}) -> {d}")
        print(render_check(res), end="")
    return 0 if res["ok"] else 1


def cmd_check_delivery(args) -> int:
    from .distribute import DeliveryError, check_delivery, render_check, save_check
    d = Path(args.delivery).resolve()
    try:
        res = check_delivery(d, run=not args.no_run, docker=args.docker)
    except DeliveryError as exc:
        print(f"FEL: {exc}", file=sys.stderr)
        return 2
    save_check(d, res)
    print(json.dumps(res, ensure_ascii=False, indent=1) if args.json else render_check(res), end="" if not args.json else "\n")
    return 0 if res["ok"] else 1


def cmd_record_publication(args) -> int:
    from .distribute import DeliveryError, record_publication
    pkg, today = _load(args)
    try:
        res = record_publication(pkg.root, Path(args.delivery).resolve(), args.where, args.by, today)
    except DeliveryError as exc:
        print(f"FEL: {exc}", file=sys.stderr)
        return 1
    e = res["entry"]
    print(f"Publiceringen av utgåva {e['release_id']} ({e['format']}) i {e['where']} "
          + ("finns redan noterad" if res["state"] == "unchanged" else "är noterad") + f" i {res['file']}.")
    return 0


def cmd_mcp_config(args) -> int:
    from .mcp_setup import merge_config, server_entry
    pkg = load_package(find_package_root(Path(args.package) if args.package else None))
    entry = server_entry(pkg.root, Path(args.export) if args.export else None, absolute=args.absolute)
    target = Path(args.config).resolve() if args.config else pkg.root / ".mcp.json"
    res = merge_config(target, args.name or f"kp-{pkg.id}", entry, write=args.write, force=args.force)
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=1))
        return 0 if res["state"] != "differs" else 3
    msg = {"unchanged": "finns redan med samma inställningar – ingen ändring",
           "added": "läggs till" if not args.write else "har lagts till",
           "updated": "skrivs över" if not args.write else "har skrivits över",
           "differs": "finns redan men skiljer sig (kanske ändrad för hand) – lämnas orörd; använd --force för att skriva över"}
    print(f"MCP-servern {res['name']!r} i {res['path']}: {msg[res['state']]}")
    print(json.dumps({res["name"]: entry}, ensure_ascii=False, indent=2))
    if not args.write and res["state"] in ("added", "updated"):
        print("Torrkörning – kör med --write för att skriva filen.")
    return 0 if res["state"] != "differs" else 3


def cmd_mcp_check(args) -> int:
    from .mcp_setup import check, server_entry
    root = find_package_root(Path(args.package) if args.package else None)
    try:
        cfg = root / ".mcp.json"
        name = args.name or f"kp-{load_package(root).id}"
        configured = (json.loads(cfg.read_text(encoding="utf-8")).get("mcpServers") or {}).get(name) if cfg.exists() else None
        entry = configured or server_entry(root, Path(args.export) if args.export else None)
        res = check(entry, root, args.fact, args.query)
        res["entry"] = {"from": f".mcp.json ({name})" if configured else "kp mcp-config (inte skriven)", **entry}
    except Exception as exc:  # noqa: BLE001 – show whatever stopped the server or the call
        print(f"FEL: MCP-anropet misslyckades: {exc!r}", file=sys.stderr)
        return 1
    print(json.dumps(res, ensure_ascii=False, indent=1))
    ok = res["unknown_id_is_error"] and res["empty_search_has_note"] and {"search_facts", "get_fact", "get_source"} <= set(res["tools"])
    print("MCP-servern svarar som den ska." if ok else "MCP-servern svarade, men något avvek – se ovan.")
    return 0 if ok else 1


def cmd_review_web(args) -> int:
    from .review_web_server import check, serve, write_site
    root = find_package_root(Path(args.package) if args.package else None)
    export = _export_path(args, root)
    try:
        if args.check:
            res = check(export)
            print(json.dumps(res, ensure_ascii=False, indent=1))
            print("Granskningswebben svarar med samma utgåva som exporten." if res["ok"] else "Granskningswebben avvek – se ovan.")
            return 0 if res["ok"] else 1
        if args.site:
            out = write_site(export, Path(args.site).resolve())
            print(f"Statisk granskningswebb skriven till {out} (appen och export.json). Den är inte publicerad.")
        else:
            serve(export, args.port)
    except (FileNotFoundError, ValueError) as exc:
        print(f"FEL: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"FEL: kunde inte starta på port {args.port}: {exc}. Välj en annan med --port.", file=sys.stderr)
        return 1
    return 0


def _reservation_text(f: dict) -> str:
    parts = [f"{k}: {'ja' if v is True else 'nej' if v is False else v}" for k, v in (f.get("value") or {}).items()]
    if f.get("check_note"):
        parts.append(f["check_note"])
    parts += [f"källkonflikt {c['id']}" for c in f.get("conflicts") or []]
    parts += [f"öppen fråga {q['id']}" for q in f.get("open_questions") or []]
    parts += [f"intresse ({s['source']}): {s['interest']}" for s in f["sources"] if s.get("interest")]
    v = f["verification"]
    parts += [x for x in (v.get("basis_changed_label"),
                          v["agent_review"]["label"] if v.get("agent_review", {}).get("state") in ("remark", "changed") else None) if x]
    if f.get("builds_on"):
        parts.append("bygger på " + ", ".join(f["builds_on"]))
    return "; ".join(parts)


def cmd_search(args) -> int:
    from .query import _brief, note_brief, search, search_notes
    pkg, today = _load(args)
    try:
        export = build_export(pkg, today, built_at="(i minnet)")
    except ValidationFailed as exc:
        _print_report(exc.report, False)
        return 1
    hits = search(export, today, args.query, args.topic, args.type, args.status, True if args.needs_review else None)
    res = {"package_id": pkg.id, "release_id": export["release_id"], "today": today.isoformat(), "query": args.query,
           "total": len(hits), "results": [_brief(f, export, today) for f in hits[: args.limit]]}
    if notes := search_notes(export, args.query):
        res["notes"] = [note_brief(n) for n in notes]
    if not hits:
        cov = export["package"]["coverage"]
        res["note"] = "Inga uppgifter i paketet matchar. Det betyder bara att paketet saknar uppgiften."
        res["out_of_scope"], res["refer_to"] = cov.get("out_of_scope") or [], cov.get("refer_to") or []
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=1))
        return 0
    print(f"{res['total']} träffar i {pkg.id} (utgåva {res['release_id']})")
    for f in res["results"]:
        v = f["verification"]
        flags = "".join([" [behöver granskas igen]" if v["needs_rereview"] else "", " [granskningsdatum passerat]" if v["needs_recheck"] else ""])
        srcs = "; ".join(f"{s['source']} {s['locator']['value']}" for s in f["sources"])
        print(f"- {f['id']}: {f['title']} – {v['status_label']}{flags}\n    {f['statement']}\n    Källa: {srcs}")
        if limits := _reservation_text(f):
            print(f"    Förbehåll: {limits}")
    if res.get("notes"):
        print("Källkonflikter och öppna frågor som kan höra till (kp show <id>):")
        for n in res["notes"]:
            print(f"- {n['id']} [{n['state']}]: {n.get('subject') or n.get('question')}")
    if not hits:
        print(res["note"])
        for o in res["out_of_scope"]:
            print(f"  Utanför täckningen: {o['topic']}" + (f" → {o['refer_to']['name']}" if o.get("refer_to") else ""))
    return 0


def cmd_verify_quotes(args) -> int:
    from .quotes import render, verify_quotes
    pkg, _today_ = _load(args)
    if args.source and args.source not in pkg.source_index():
        print(f"Okänt käll-ID: {args.source}", file=sys.stderr)
        return 2
    try:
        rep = verify_quotes(pkg, args.source)
    except ValueError as exc:
        print(f"FEL: {exc}", file=sys.stderr)
        return 1
    if args.record_hashes:
        from .quotes import record_hashes
        added = record_hashes(pkg.root, rep)
        for sid in added:
            rep["sources"][sid]["hash_state"] = "same"
        if added and not args.json:
            print(f"content_hash infört i sources.yaml för: {', '.join(added)}")
    n = rep["counts"]
    failed = n.get("not_found", 0) + n.get("found_ignoring_case", 0) + len(rep["changed_sources"])
    missing = n.get("no_snapshot", 0)
    rep["ok"] = failed == 0 and (missing == 0 or args.allow_missing) and not (args.strict_places and rep["misplaced"])
    if args.json:
        print(json.dumps(rep, ensure_ascii=False, indent=1))
    else:
        print(render(rep), end="")
        if missing and not args.allow_missing:
            print("Källor utan textkopia räknas som fel. Lägg kopian i snapshots/<käll-id>.txt eller kör med --allow-missing.")
        print("Alla citat som kunde kontrolleras finns i källan." if rep["ok"] else "Kontrollen av citaten gick inte igenom.")
    return 0 if rep["ok"] else 1


def cmd_snapshot(args) -> int:
    if args.doi and (args.file or args.url):
        print("FEL: --doi kan inte kombineras med --file eller --url", file=sys.stderr)
        return 2
    from .snapshot import SnapshotError, take_snapshot
    root = find_package_root(Path(args.package) if args.package else None)
    try:
        res = take_snapshot(root, args.source_id, args.url, force=args.force, file=Path(args.file).resolve() if args.file else None,
                            doi=args.doi, accept_short=args.accept_short)
    except SnapshotError as exc:
        print(f"FEL: {exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=1))
        return 0
    state = {"written": "sparad", "unchanged": "oförändrad", "kept": "finns redan (lämnad orörd, använd --force)"}[res["state"]]
    print(f"{res['source_id']}: {res['url']} ({res['content_type']}) -> {res['snapshot']}, {res['chars']} tecken, {state}")
    print(f"  content_hash: {res['content_hash']}")
    if res.get("short"):
        print(f"  varning: texten är bara {res['chars']} tecken. Läs den och kontrollera att det är källan och inte en spärrsida")
    if res.get("unread_pages"):
        print(f"  varning: {res['unread_pages']} sidor gick inte att läsa. De är märkta i textkopian")
    if res["state"] != "kept":
        print("Läs textkopian och citera ur den. Lägg in content_hash i sources.yaml när källan är registrerad.")
    return 0


def cmd_upgrade_template(args) -> int:
    from .scaffold import template_dir
    from .upgrade import apply, plan, render
    root = find_package_root(Path(args.package) if args.package else None)
    try:
        try:
            tpl = template_dir(args.template)
        except FileNotFoundError:
            recorded = ((yaml.safe_load((root / "knowledge-package.yaml").read_text(encoding="utf-8")) or {})
                        .get("template_source") or {}).get("path")
            if not recorded or args.template or "://" in recorded or recorded.startswith("git@"):
                raise
            tpl = template_dir(recorded)
        res = plan(root, tpl, args.ref)
        if args.apply and not res["up_to_date"]:
            res = apply(res, tpl, args.ref)
    except (FileNotFoundError, ValueError) as exc:
        print(f"FEL: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(res, ensure_ascii=False, indent=1) if args.json else render(res, applied=args.apply))
    return 0


def cmd_new(args) -> int:
    from .scaffold import new_package, template_dir
    try:
        tpl = template_dir(args.template)
        res = new_package(Path(args.target), tpl, args.ref,
                          {"id": args.id, "title": args.title, "language": args.language})
    except (FileNotFoundError, ValueError) as exc:
        print(f"FEL: {exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=1))
    elif res["state"] == "exists":
        print(f"{res['target']} har redan ett paket – ingenting ändrades. Fortsätt med `kp validate -C {res['target']}`.")
    else:
        src = res["template_source"]
        print(f"Paket skapat i {res['target']} från mallversion {res['template_version']} "
              f"({src['path']}{' @ ' + src['ref'] if src.get('ref') else ''}{' ' + src['commit'][:10] if src.get('commit') else ''}).")
        if res["kept"]:
            print(f"Befintliga filer lämnades orörda: {', '.join(res['kept'])}")
        if res.get("note"):
            print(res["note"])
    return 3 if res["state"] == "exists" else 0


def cmd_config(args) -> int:
    from .scaffold import CONFIG, read_config, write_config
    if args.action == "set":
        if args.key == "template-dir":
            args.value = str(Path(args.value).expanduser().resolve())
        write_config(args.key, args.value)
    print(json.dumps({"file": str(CONFIG), **read_config()}, ensure_ascii=False, indent=1))
    return 0


def _dump(data) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=1))


def cmd_diff(args) -> int:
    from .versions import VersionError, diff, open_version, render_diff
    pkg, _ = _load(args)
    try:
        with open_version(pkg, args.old) as old:
            if args.new:
                with open_version(pkg, args.new) as new:
                    d = diff(old, new)
            else:
                d = diff(old, pkg)
    except (VersionError, PackageNotFound) as exc:
        print(f"FEL: {exc}", file=sys.stderr)
        return 1
    if args.ids:
        print("\n".join([*d["new"], *(c["id"] for c in d["changed"])]))
    elif args.json:
        _dump(d)
    else:
        print(render_diff(d), end="")
    return 0


def cmd_merge(args) -> int:
    from .versions import VersionError, merge, open_version, render_merge
    pkg, _ = _load(args)
    copies = [Path(c).resolve() for c in args.copies]
    try:
        if args.base:
            with open_version(pkg, args.base) as base:
                rep = merge(pkg, copies, base, args.unify_sources, args.apply)
        else:
            rep = merge(pkg, copies, None, args.unify_sources, args.apply)
    except (VersionError, PackageNotFound) as exc:
        print(f"FEL: {exc}", file=sys.stderr)
        return 1
    _dump(rep) if args.json else print(render_merge(rep), end="")
    return 1 if rep["conflicts"] else 0


def cmd_agent_review(args) -> int:
    from .agent_review import VERDICTS, AgentReviewError, brief, import_round, queue, render_summary, summary
    pkg, today = _load(args)
    what = args.agent_review_cmd
    if what == "status":
        s = summary(pkg)
        _dump(s) if args.json else print(render_summary(s), end="")
        return 0
    if what == "queue":
        q = queue(pkg, args.parts, set(args.only) if args.only else None)
        if args.out:
            out = Path(args.out)
            out.mkdir(parents=True, exist_ok=True)
            written = {f"granskning-del-{n}.md" for n in range(1, len(q["parts"]) + 1)}
            if old := sorted(p.name for p in out.glob("granskning-del-*.md") if p.name not in written):
                print(f"varning: {out} har filer från en tidigare kö, som inte gäller längre: {', '.join(old)}", file=sys.stderr)
            for n, part in enumerate(q["parts"], start=1):
                f = out / f"granskning-del-{n}.md"
                f.write_text(brief(pkg, part), encoding="utf-8", newline="\n")
                print(f"{f}: {len(part)} uppgifter")
        elif args.json:
            _dump(q)
        else:
            for n, part in enumerate(q["parts"], start=1):
                print(f"Del {n} ({len(part)}): {', '.join(i['fact_id'] for i in part)}")
        if not args.json:
            print(f"{q['total']} av {q['facts']} uppgifter väntar på oberoende AI-granskning."
                  + (f" Anmärkningar att rätta först: {', '.join(q['open_remarks'])}" if q["open_remarks"] else ""))
        return 0
    try:
        text = Path(args.file).read_text(encoding="utf-8")
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            data = yaml.safe_load(text)
        rep = import_round(pkg, data, today, apply=args.apply)
    except (AgentReviewError, yaml.YAMLError, FileNotFoundError) as exc:
        print(f"FEL: {exc}", file=sys.stderr)
        return 1
    if args.json:
        _dump(rep)
        return 0
    print(f"{rep['items']} bedömningar: " + (", ".join(f"{VERDICTS[k]} {n}" for k, n in rep.get("verdicts", {}).items()) or "inga"))
    if rep["stale"]:
        print(f"Ändrade sedan de lästes, förs inte in: {', '.join(rep['stale'])}")
    if rep["unknown"]:
        print(f"Okända uppgifter, förs inte in: {', '.join(rep['unknown'])}")
    print({"new": "Torrkörning – kör med --apply för att skriva " + rep.get("file", ""), "written": "Skriven: " + rep.get("file", ""),
           "already": "Omgången finns redan: " + rep.get("file", ""), "empty": "Ingenting att föra in."}[rep["state"]])
    return 0


def cmd_basis(args) -> int:
    from .fact_types import basis, record
    pkg, _ = _load(args)
    if unknown := [i for i in args.id if i not in pkg.facts]:
        print(f"Okänt uppgifts-ID: {', '.join(unknown)}", file=sys.stderr)
        return 2
    rows = basis(pkg, args.id)
    if args.json and not args.record:
        _dump(rows)
        return 0
    if args.record:
        try:
            done = record(pkg, rows)
        except ValueError as exc:
            print(f"FEL: {exc}", file=sys.stderr)
            return 1
        print(f"Underlaget är noterat för {len(done)} uppgifter" + (f": {', '.join(done)}" if done else "."))
        return 0
    if not rows:
        print("Inga uppgifter bygger på andra uppgifter. En uppgiftstyp anger det med fact_refs i manifestet (kp fact-types synthesis).")
    for r in rows:
        state = "inte noterat" if not r["recorded"] else f"ÄNDRAT: {', '.join(r['changed'])}" if r["changed"] else "oförändrat"
        print(f"- {r['id']}: {len(r['builds_on'])} uppgifter, {state}")
    return 1 if any(r["changed"] for r in rows) else 0


def cmd_fact_types(args) -> int:
    from .fact_types import add, describe, indented, library
    lib = library()
    if unknown := [n for n in args.name if n not in lib]:
        print(f"Okänd typ: {', '.join(unknown)}. Finns: {', '.join(lib)}", file=sys.stderr)
        return 2
    if args.add:
        pkg, _ = _load(args)
        try:
            new = add(pkg, args.name)
        except ValueError as exc:
            print(f"FEL: {exc}", file=sys.stderr)
            return 1
        print(f"Införda i manifestet: {', '.join(new) or 'inga'}" + (f". Fanns redan: {', '.join(n for n in args.name if n not in new)}" if len(new) < len(args.name) else ""))
    elif args.name:
        print("".join(indented(n) for n in args.name), end="")
    else:
        for n, text in describe():
            print(f"{n}: {text}")
        print("Visa en typ med kp fact-types <namn>, och för in den i paketets manifest med --add.")
    return 0


def cmd_test(args) -> int:
    from . import testing as t
    pkg, today = _load(args)
    root = pkg.root
    path = Path(args.file).resolve() if getattr(args, "file", None) else root / t.DEFAULT
    secret = t.is_locked(root, path)
    try:
        if args.test_cmd == "lock":
            print({"locked": "Låst: ", "already": "Redan låst och oförändrad: "}[t.lock(root, path)] + str(path))
            return 0
        if bad := [x for x in t.locks(root) if x["state"] != "same"]:
            for x in bad:
                print(f"FEL: låst frågefil {x['file']} " + ("saknas" if x["state"] == "missing" else "har ändrats"), file=sys.stderr)
            return 1
        cases = t.read_cases(path)
        if args.test_cmd == "questions":
            for f in t.questions_only(cases, Path(args.out), args.parts):
                print(f)
            return 0
        if args.test_cmd == "blind":
            a, b = (t.read_answers([Path(p) for p in x], [c["id"] for c in cases]) for x in (args.a, args.b))
            _dump(t.blind(cases, a, b, Path(args.out), args.seed))
            return 0
        if args.test_cmd == "tally":
            res = t.tally(cases, json.loads(Path(args.key).read_text(encoding="utf-8")),
                          [yaml.safe_load(Path(g).read_text(encoding="utf-8")) for g in args.grades])
            _dump(res) if args.json else print(t.render_tally(res), end="")
            return 0
        res = t.run(build_export(pkg, today, built_at="(i minnet)"), cases, today, args.top)
    except ValidationFailed as exc:
        _print_report(exc.report, False)
        return 1
    except (t.TestError, FileNotFoundError, yaml.YAMLError, json.JSONDecodeError) as exc:
        print(f"FEL: {exc}", file=sys.stderr)
        return 1
    if secret:
        res.pop("results")
    _dump(res) if args.json else print(t.render(res, secret), end="")
    return 0 if res["ok"] == res["cases"] else 1


def cmd_connect(args) -> int:
    from .scaffold import connect_mcp, connect_review_web
    pkg = load_package(find_package_root(Path(args.package) if args.package else None))
    res = connect_mcp(pkg.root, f"kp-{pkg.id}") if args.what == "mcp" else connect_review_web(pkg.root)
    print(json.dumps({"package": str(pkg.root), "what": args.what, **res}, ensure_ascii=False, indent=1))
    if res["readme"] == "edited":
        print(f"README: avsnittet kp:{args.what} är ändrat för hand och lämnas som det är. Motorn har en nyare text; "
              "jämför och för in den själv om den behövs (ta bort avsnittet och kör kommandot igen för att få den).",
              file=sys.stderr)
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="kp", description="Verktyg för källbelagda kunskapspaket (fungerar offline).")
    p.add_argument("--version", action="version", version=f"kp {__version__}")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("-C", "--package", help="Paketets mapp (standard: närmaste mapp uppåt med knowledge-package.yaml)")
    common.add_argument("--today", help="Räkna som om dagens datum vore ÅÅÅÅ-MM-DD (för test)")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("validate", parents=[common], help="Validera schema, ID:n, hänvisningar och datum")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_validate)

    s = sub.add_parser("build", parents=[common], help="Validera och skriv den versionsmärkta JSON-exporten")
    s.add_argument("--out", help=f"Utfil (standard: {DEFAULT_OUT})")
    s.set_defaults(func=cmd_build)

    s = sub.add_parser("status", parents=[common], help="Täckning, granskningsläge, öppna frågor och källkonflikter")
    s.set_defaults(func=cmd_status)

    s = sub.add_parser("show", parents=[common], help="Visa uppgifter, källkonflikter eller öppna frågor via ID")
    s.add_argument("id", nargs="+")
    s.set_defaults(func=cmd_show)

    r = sub.add_parser("review", help="Mänsklig granskning")
    rs = r.add_subparsers(dest="review_cmd", required=True)
    s = rs.add_parser("import", parents=[common], help="Läs in en export från granskningswebben (torrkörning utan --apply)")
    s.add_argument("file")
    s.add_argument("--apply", action="store_true", help="Skriv de nya granskningsposterna till reviews/")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_review_import)

    r = sub.add_parser("recheck", help="Underhåll: kontrollera uppgifterna mot källorna igen")
    rs = r.add_subparsers(dest="recheck_cmd", required=True)
    s = rs.add_parser("queue", parents=[common], help="Vilka källor som ska kontrolleras nu, med uppgifterna som citerar dem")
    s.add_argument("--horizon", type=int, help="Dagar framåt (standard: maintenance.horizon_days eller 30)")
    s.add_argument("--max-sources", type=int, help="Högst så många källor (standard: maintenance.max_sources eller 8)")
    s.add_argument("--only", help="Bara en källa, en uppgift eller en bevakningspunkt")
    s.add_argument("--all", action="store_true", help="Alla källor, oavsett granskningsdatum")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_recheck)
    s = rs.add_parser("brief", parents=[common], help="Instruktionen till agenten som jämför en källa med uppgifterna")
    s.add_argument("source")
    s.add_argument("--horizon", type=int)
    s.set_defaults(func=cmd_recheck)
    s = rs.add_parser("import", parents=[common], help="Läs in kontrollresultat (kp-recheck/1); torrkörning utan --apply")
    s.add_argument("file")
    s.add_argument("--apply", action="store_true", help="För in kontrolldatum för verifierade bekräftelser och skriv i maintenance/logg.md")
    s.add_argument("--markdown", action="store_true", help="Rapporten som Markdown, till exempel för en utkast-PR")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_recheck)

    mcp_common = argparse.ArgumentParser(add_help=False, parents=[common])
    mcp_common.add_argument("--export", help=f"Exportfil (standard: <paket>/{DEFAULT_OUT})")
    s = sub.add_parser("mcp", parents=[mcp_common], help="Starta den skrivskyddade MCP-servern (stdio) över paketets export")
    s.set_defaults(func=cmd_mcp)
    s = sub.add_parser("mcp-config", parents=[mcp_common], help="Lägg till MCP-servern i en .mcp.json (torrkörning utan --write)")
    s.add_argument("--config", help="Konfigurationsfil (standard: <paket>/.mcp.json)")
    s.add_argument("--name", help="Serverns namn i konfigurationen (standard: kp-<paket-id>)")
    s.add_argument("--write", action="store_true", help="Skriv filen")
    s.add_argument("--force", action="store_true", help="Skriv över en befintlig post med samma namn som skiljer sig")
    s.add_argument("--absolute", action="store_true",
                   help="Absoluta sökvägar från den här datorn, för klienter utanför paketet (Claude Desktop, användarens konfiguration)")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_mcp_config)
    s = sub.add_parser("mcp-check", parents=[mcp_common], help="Starta servern och gör riktiga MCP-anrop mot den")
    s.add_argument("--fact", help="Uppgifts-ID att hämta (standard: första träffen)")
    s.add_argument("--query", default="", help="Sökfråga att prova")
    s.add_argument("--name", help="Serverns namn i .mcp.json (standard: kp-<paket-id>)")
    s.set_defaults(func=cmd_mcp_check)
    s = sub.add_parser("mcp-http", parents=[common], help="Starta MCP-servern över HTTP för en fjärrtjänst (ett eller flera paket)")
    s.add_argument("--export", action="append", help="Exportfil; kan anges flera gånger")
    s.add_argument("--export-dir", help="Mapp med <paket-id>/knowledge-export.json för varje paket")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8000)
    s.set_defaults(func=cmd_mcp_http)
    s = sub.add_parser("review-web", parents=[mcp_common], help="Starta granskningswebben lokalt för paketet")
    s.add_argument("--port", type=int, default=8765)
    s.add_argument("--site", help="Skriv i stället en statisk webbplats (app + export.json) till denna mapp")
    s.add_argument("--check", action="store_true", help="Starta kort, kontrollera sidan och utgåve-ID:t, och stäng")
    s.set_defaults(func=cmd_review_web)

    s = sub.add_parser("search", parents=[common], help="Sök uppgifter (samma sökning som MCP-verktyget search_facts)")
    s.add_argument("query", nargs="?", default="")
    s.add_argument("--topic")
    s.add_argument("--type")
    s.add_argument("--status")
    s.add_argument("--needs-review", action="store_true")
    s.add_argument("--limit", type=int, default=10)
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_search)

    s = sub.add_parser("verify-quotes", parents=[common],
                       help="Kontrollera att citaten finns i lokala textkopior av källorna (snapshots/<käll-id>.txt)")
    s.add_argument("--source", help="Bara denna källa")
    s.add_argument("--allow-missing", action="store_true", help="Källor utan textkopia räknas inte som fel")
    s.add_argument("--strict-places", action="store_true",
                   help="Räkna ett citat som står på en annan sida eller i en annan paragraf som fel, inte bara som en varning")
    s.add_argument("--record-hashes", action="store_true", help="För in content_hash i sources.yaml där den saknas")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_verify_quotes)

    s = sub.add_parser("snapshot", parents=[common], help="Hämta en källas text (HTML, PDF eller artikel-XML) till snapshots/<käll-id>.txt")
    s.add_argument("source_id")
    s.add_argument("--url", help="Adress (standard: källans snapshot_url eller url i sources.yaml)")
    s.add_argument("--doi", help="Hämta en öppen artikel med tabeller från PubMed Central via dess DOI")
    s.add_argument("--accept-short", action="store_true", help="Spara även en kort text eller en som ser ut som en spärrsida")
    s.add_argument("--file", help="En lokal fil (PDF, HTML eller text) i stället för en adress")
    s.add_argument("--force", action="store_true", help="Skriv över en befintlig textkopia")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_snapshot)

    s = sub.add_parser("new", help="Skapa ett paket från mallen (rör inget som redan finns)")
    s.add_argument("target")
    s.add_argument("--template", help="Mallens mapp (standard: KP_TEMPLATE_DIR eller kp config)")
    s.add_argument("--ref", help="Mallversion: git-tagg eller commit (standard: mallens senaste tagg)")
    s.add_argument("--id")
    s.add_argument("--title")
    s.add_argument("--language")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_new)

    s = sub.add_parser("upgrade-template", parents=[common],
                       help="Uppdatera paketet till en nyare mallversion (torrkör utan --apply)")
    s.add_argument("--template", help="Mallens mapp (standard: KP_TEMPLATE_DIR, kp config eller paketets template_source)")
    s.add_argument("--ref", help="Mallversion: git-tagg eller commit (standard: mallens senaste tagg)")
    s.add_argument("--apply", action="store_true", help="Skriv ändringarna (annars en torrkörning)")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_upgrade_template)

    s = sub.add_parser("config", help="Visa eller ändra kp:s inställningar (t.ex. template-dir)")
    s.add_argument("action", choices=["get", "set"])
    s.add_argument("key", nargs="?")
    s.add_argument("value", nargs="?")
    s.set_defaults(func=cmd_config)

    s = sub.add_parser("progress", parents=[common], help="Läget från idé till publicerad leverans, och nästa steg")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_progress)

    s = sub.add_parser("topic-skill", parents=[common], help="Skriv ut ämnesskillen för paketet (för .claude/skills/<id>/SKILL.md)")
    s.add_argument("--target", choices=["package", "plugin", "copilot", "remote"], default="package")
    s.set_defaults(func=cmd_topic_skill)

    s = sub.add_parser("package", parents=[common], help="Bygg och kontrollera en leverans av den aktuella utgåvan")
    s.add_argument("format", choices=["copilot", "claude-plugin", "remote-mcp"])
    s.add_argument("--out", help="Mapp för leveranserna (standard: <paket>/dist/leveranser/<utgåva>)")
    s.add_argument("--require-reviewed", action="store_true", help="Bygg bara om alla uppgifter är granskade och godkända")
    s.add_argument("--runner", choices=["uvx", "kp"], default="uvx", help="claude-plugin: hur MCP-servern startas hos användaren")
    s.add_argument("--engine-source", help="Var motorn hämtas (pip/uv-källa). Standard: knowledge-kit-taggen för den här versionen")
    s.add_argument("--mcp-url", help="claude-plugin: använd en fjärr-MCP på denna adress i stället för en lokal server")
    s.add_argument("--token-env", help="claude-plugin med --mcp-url: miljövariabeln med token")
    s.add_argument("--url", help="remote-mcp: tjänstens adress, för anslutningsfilerna")
    s.add_argument("--no-run", action="store_true", help="Kontrollera filerna men starta inte MCP-servern")
    s.add_argument("--docker", action="store_true", help="remote-mcp: bygg och provkör också containern")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_package)

    s = sub.add_parser("check-delivery", help="Kontrollera en byggd leverans igen (till exempel före publicering)")
    s.add_argument("delivery", help="Leveransens mapp, med leverans.json")
    s.add_argument("--no-run", action="store_true")
    s.add_argument("--docker", action="store_true")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_check_delivery)

    s = sub.add_parser("record-publication", parents=[common], help="Notera i paketet att en kontrollerad leverans har publicerats")
    s.add_argument("delivery")
    s.add_argument("--where", required=True, help="Var den publicerades, t.ex. en repo-adress eller en tjänsts URL")
    s.add_argument("--by", help="Vem som publicerade")
    s.set_defaults(func=cmd_record_publication)

    s = sub.add_parser("diff", parents=[common], help="Vad som är nytt, ändrat och borttaget jämfört med en annan version")
    s.add_argument("old", help="En git-tagg, gren eller commit, eller en annan paketmapp")
    s.add_argument("new", nargs="?", help="Den nyare versionen (standard: paketet som det är nu)")
    s.add_argument("--ids", action="store_true", help="Bara ID för nya och ändrade uppgifter, ett per rad")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_diff)

    s = sub.add_parser("merge", parents=[common], help="Slå ihop arbetskopior av paketet, till exempel från parallella agenter (torrkörning utan --apply)")
    s.add_argument("copies", nargs="+", help="Arbetskopiornas mappar")
    s.add_argument("--base", help="Versionen kopiorna skapades från (tagg, commit eller mapp): då kan ändrade uppgifter föras in")
    s.add_argument("--unify-sources", action="store_true", help="Använd paketets käll-ID när en kopia har samma adress under ett annat ID")
    s.add_argument("--apply", action="store_true")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_merge)

    r = sub.add_parser("agent-review", help="Oberoende granskning av AI-agenter (ersätter inte mänsklig granskning)")
    rs = r.add_subparsers(dest="agent_review_cmd", required=True)
    s = rs.add_parser("queue", parents=[common], help="Uppgifter som inte är granskade, eller har ändrats sedan dess")
    s.add_argument("--parts", type=int, default=1, help="Dela upp på så många agenter")
    s.add_argument("--out", help="Skriv en färdig instruktion per del till denna mapp")
    s.add_argument("--only", nargs="+", help="Bara dessa uppgifter")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_agent_review)
    s = rs.add_parser("import", parents=[common], help="För in en granskares svar i agent-reviews/ (torrkörning utan --apply)")
    s.add_argument("file")
    s.add_argument("--apply", action="store_true")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_agent_review)
    s = rs.add_parser("status", parents=[common], help="Läget, och bedömningarna före och efter rättning")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_agent_review)

    s = sub.add_parser("basis", parents=[common], help="Uppgifter som bygger på andra uppgifter, och om underlaget har ändrats")
    s.add_argument("id", nargs="*")
    s.add_argument("--record", action="store_true", help="Notera underlaget som det är nu, när slutsatsen är kontrollerad")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_basis)

    s = sub.add_parser("fact-types", parents=[common], help="Färdiga uppgiftstyper: forskningsresultat, mått, rättsregel och samlad bild")
    s.add_argument("name", nargs="*")
    s.add_argument("--add", action="store_true", help="För in typerna i paketets manifest")
    s.set_defaults(func=cmd_fact_types)

    r = sub.add_parser("test", help="Testfrågor: sökning, låsta jämförelsefrågor och blind bedömning av svar")
    rs = r.add_subparsers(dest="test_cmd", required=True)
    files = argparse.ArgumentParser(add_help=False, parents=[common])
    files.add_argument("--file", help="Frågefil (standard: tests/fragor.yaml)")
    s = rs.add_parser("run", parents=[files], help="Hittar sökningen rätt uppgifter? Kontrollerar också de låsta filerna")
    s.add_argument("--top", type=int, default=10, help="Så många träffar räknas (standard: 10)")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_test)
    s = rs.add_parser("lock", parents=[common], help="Lås en fil med jämförelsefrågor")
    s.add_argument("file")
    s.set_defaults(func=cmd_test)
    s = rs.add_parser("questions", parents=[files], help="Skriv filer med bara frågorna, till agenterna som svarar")
    s.add_argument("--out", required=True)
    s.add_argument("--parts", type=int, default=1)
    s.set_defaults(func=cmd_test)
    s = rs.add_parser("blind", parents=[files], help="Blanda två uppsättningar svar inför en blind bedömning")
    s.add_argument("--a", nargs="+", required=True, help="Svarsfiler från den ena utgåvan (## <id> före varje svar)")
    s.add_argument("--b", nargs="+", required=True)
    s.add_argument("--out", required=True)
    s.add_argument("--seed", type=int, default=0, help="Samma blandning igen (för test)")
    s.set_defaults(func=cmd_test)
    s = rs.add_parser("tally", parents=[files], help="Räkna ihop bedömningarna per utgåva och kategori")
    s.add_argument("--key", required=True)
    s.add_argument("--grades", nargs="+", required=True)
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_test)

    s = sub.add_parser("connect", parents=[common], help="Dokumentera MCP- eller granskningskopplingen i paketet (README, .gitignore)")
    s.add_argument("what", choices=["mcp", "review-web"])
    s.set_defaults(func=cmd_connect)
    return p


def _utf8_output() -> None:
    """Swedish text must come out right in a Windows console, in Git Bash and when another program reads the
    output. Python already writes Unicode to a real console; pipes and files otherwise get the ANSI code page."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure") and (stream.encoding or "").lower().replace("-", "") != "utf8":
            stream.reconfigure(encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    _utf8_output()
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except PackageNotFound as exc:
        print(f"FEL: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
