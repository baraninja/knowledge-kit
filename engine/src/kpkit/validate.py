"""Validate a package: schemas, unique ids, references, dates, fact types, engine version and review records."""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker
from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.version import Version

from . import SCHEMA_VERSION, __version__
from .loader import Fact, Package, load_schema
from .reviews import agent_review_id, record_id
from .rules import basis_changes, builds_on, fingerprint, needs_recheck, parse_date, questions, review_by_effective


@dataclass
class Report:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors

    def as_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "errors": self.errors, "warnings": self.warnings}


def _schema(validator: Draft202012Validator, data: Any, name: str, rep: Report) -> bool:
    errs = sorted(validator.iter_errors(data), key=lambda e: [str(p) for p in e.absolute_path])
    for err in errs:
        path = "/".join(str(p) for p in err.absolute_path) or "(rot)"
        rep.errors.append(f"{name}: schema: {path}: {err.message}")
    return not errs


def _validator(name: str, defs: str | None = None) -> Draft202012Validator:
    schema = load_schema(name)
    if defs:
        schema = {"$schema": schema["$schema"], "$defs": schema["$defs"], "$ref": f"#/$defs/{defs}"}
    return Draft202012Validator(schema, format_checker=FormatChecker())


def _check_date_order(name: str, earlier: str | None, later: str | None, what: str, rep: Report) -> None:
    a, b = parse_date(earlier), parse_date(later)
    if a and b and b < a:
        rep.errors.append(f"{name}: {what}")


def _dicts(items: Any) -> list[dict[str, Any]]:
    return [x for x in items if isinstance(x, dict)] if isinstance(items, list) else []


def _studies(source: dict[str, Any] | None) -> list[str]:
    s = (source or {}).get("study") or []
    return [s] if isinstance(s, str) else s


def _shared_studies(fact: Fact, refs: list[str], pkg: Package, sources: dict[str, dict[str, Any]]) -> str | None:
    """A conclusion put together from several sources may count one study twice. A study named in check.note is
    accounted for and gives no warning."""
    d = fact.data
    if d["check"].get("basis") != "synthesis" and not refs:
        return None
    cited = {c["source"] for f in [fact, *(pkg.facts[r] for r in refs if r in pkg.facts)]
             for c in _dicts(f.data.get("citations")) if isinstance(c.get("source"), str)}
    by: dict[str, list[str]] = {}
    for sid in sorted(cited):
        for study in _studies(sources.get(sid)):
            by.setdefault(study, []).append(sid)
    twice = [f"{study} ({', '.join(sids)})" for study, sids in by.items()
             if len(sids) > 1 and study not in (d["check"].get("note") or "")]
    return (f"samma studie finns i flera av källorna: {'; '.join(twice)}. Räkna den en gång och nämn studiens ID i check.note") if twice else None


def validate_package(pkg: Package, today: dt.date) -> Report:
    rep = Report()
    rep.errors.extend(pkg.load_errors)
    m = pkg.manifest

    if not _schema(_validator("manifest.schema.json"), m, "knowledge-package.yaml", rep):
        return rep  # the rest depends on a well-formed manifest
    if m["schema_version"] != SCHEMA_VERSION:
        rep.errors.append(f"knowledge-package.yaml: schema_version {m['schema_version']} stöds inte (motorn stöder {SCHEMA_VERSION})")
    try:
        if Version(__version__) not in SpecifierSet(m["engine"]):
            rep.errors.append(f"knowledge-package.yaml: paketet kräver motorversion {m['engine']}, installerad är {__version__}")
    except InvalidSpecifier:
        rep.errors.append(f"knowledge-package.yaml: engine {m['engine']!r} är ingen giltig versionsangivelse (t.ex. '>=0.1,<0.2')")

    # Each fact type's value_schema must itself be a valid schema.
    value_validators: dict[str, Draft202012Validator] = {}
    assessment_validators: dict[str, Draft202012Validator] = {}
    for tname, tdef in m["fact_types"].items():
        for key, into in (("value_schema", value_validators), ("assessment_schema", assessment_validators)):
            if (vs := tdef.get(key)) is None:
                continue
            try:
                Draft202012Validator.check_schema(vs)
                into[tname] = Draft202012Validator(vs, format_checker=FormatChecker())
            except Exception as exc:  # jsonschema.SchemaError
                rep.errors.append(f"knowledge-package.yaml: fact_types.{tname}.{key} är inget giltigt JSON Schema: {exc}")

    topics = {t["id"] for t in m.get("topics") or []}

    # Sources
    if not _schema(_validator("sources.schema.json"), pkg.sources, "sources.yaml", rep):
        return rep  # the checks below compare dates and follow references
    sources = pkg.source_index()
    seen: dict[str, str] = {}
    for s in pkg.sources if isinstance(pkg.sources, list) else []:
        sid = s.get("id") if isinstance(s, dict) else None
        if not sid:
            continue
        if sid in seen:
            rep.errors.append(f"sources.yaml: käll-ID {sid!r} förekommer mer än en gång")
        seen[sid] = "sources.yaml"
        _check_date_order(f"sources.yaml: {sid}", s.get("accessed_on"), s.get("review_by"),
                          "review_by ligger före accessed_on", rep)
        if parse_date(s.get("accessed_on")) and parse_date(s["accessed_on"]) > today:
            rep.errors.append(f"sources.yaml: {sid}: accessed_on ligger i framtiden")

    # Facts
    fv = _validator("fact.schema.json")
    cited_sources: set[str] = set()
    # A malformed fact gets its schema error below; it has no fingerprint to compare with.
    fingerprints = {fid: fingerprint(f, sources) for fid, f in pkg.facts.items() if fv.is_valid(f.data)}
    for _key, fact in sorted(pkg.facts.items()):
        name = pkg.rel(fact.path)
        d = fact.data
        if not _schema(fv, d, name, rep):
            continue
        fid = d["id"]
        if fact.path.stem != fid:
            rep.errors.append(f"{name}: filnamnet ska vara {fid}.md")
        if fid in seen:
            rep.errors.append(f"{name}: ID {fid!r} används redan i {seen[fid]}")
        seen[fid] = name
        if not fact.statement:
            rep.errors.append(f"{name}: uppgiften saknar text (Markdown-delen efter frontmatter är tom)")
        if d["type"] not in m["fact_types"]:
            rep.errors.append(f"{name}: uppgiftstypen {d['type']!r} finns inte under fact_types i manifestet")
        else:
            tdef = m["fact_types"][d["type"]]
            if "value" in d and d["type"] in value_validators:
                for err in value_validators[d["type"]].iter_errors(d["value"]):
                    path = "/".join(str(p) for p in err.absolute_path) or "(rot)"
                    rep.errors.append(f"{name}: value: {path}: {err.message}")
            elif "value" not in d and tdef.get("value_required"):
                rep.errors.append(f"{name}: typen {d['type']!r} kräver ett strukturerat value")
            if d["type"] in assessment_validators:
                for i, c in enumerate(d["citations"], start=1):
                    for err in assessment_validators[d["type"]].iter_errors(c["assessment"]) if "assessment" in c else []:
                        path = "/".join(str(p) for p in err.absolute_path) or "(rot)"
                        rep.errors.append(f"{name}: källhänvisning {i}: assessment: {path}: {err.message}")
        refs = builds_on(fact, m)
        for r in refs:
            if r == fid or r not in pkg.facts:
                rep.errors.append(f"{name}: value hänvisar till {'sig själv' if r == fid else f'okänd uppgift {r!r}'}")
        changed = basis_changes(d["check"].get("based_on"), refs, fingerprints)
        if changed:
            rep.warnings.append(f"{name}: underlaget har ändrats sedan uppgiften kontrollerades ({', '.join(changed)}) – "
                                f"kontrollera slutsatsen och kör kp basis {fid} --record")
        if check_shared := _shared_studies(fact, refs, pkg, sources):
            rep.warnings.append(f"{name}: {check_shared}")
        if topics:
            for t in d["topics"]:
                if t not in topics:
                    rep.errors.append(f"{name}: ämnet {t!r} finns inte under topics i manifestet")
        for c in d["citations"]:
            cited_sources.add(c["source"])
            if c["source"] not in sources:
                rep.errors.append(f"{name}: hänvisar till okänd källa {c['source']!r}")
        for r in d.get("related") or []:
            if r not in pkg.facts:
                rep.errors.append(f"{name}: related hänvisar till okänd uppgift {r!r}")

        check = d["check"]
        if check["status"] in ("supported", "partially_supported") and not d["citations"]:
            rep.errors.append(f"{name}: check.status {check['status']} kräver minst en källhänvisning")
        if check["status"] in ("unsupported", "conflict", "partially_supported") and not check.get("note"):
            rep.errors.append(f"{name}: check.status {check['status']} kräver en förklaring i check.note")
        if parse_date(check["checked_on"]) > today:
            rep.errors.append(f"{name}: check.checked_on ligger i framtiden")
        if check.get("basis") == "synthesis":
            if len(d["citations"]) < 2:
                rep.errors.append(f"{name}: check.basis synthesis kräver minst två källhänvisningar")
            if not check.get("note"):
                rep.errors.append(f"{name}: check.basis synthesis kräver en förklaring i check.note av hur källorna har sammanställts")
        if d.get("observed_on") and parse_date(d["observed_on"]) > today:
            rep.errors.append(f"{name}: observed_on ligger i framtiden")
        _check_date_order(name, check["checked_on"], d.get("review_by"), "review_by ligger före check.checked_on", rep)
        _check_date_order(name, d.get("valid_from"), d.get("valid_to"), "valid_to ligger före valid_from", rep)
        if check["status"] == "conflict" and not any(fid in (c.get("facts") or []) for c in pkg.conflicts if isinstance(c, dict)):
            rep.warnings.append(f"{name}: check.status är conflict men ingen källkonflikt i notes/conflicts.yaml nämner uppgiften")
        rb = review_by_effective(d, sources)
        if rb is None and check["status"] != "not_checked":
            rep.warnings.append(f"{name}: inget granskningsdatum (review_by på uppgiften eller dess källor)")
        elif needs_recheck(rb, today):
            rep.warnings.append(f"{name}: granskningsdatumet {rb} har passerat – kontrollera mot källan igen")

    in_notes = {s for it in [*_dicts(pkg.open_questions), *_dicts(pkg.conflicts), *_dicts(pkg.watch)]
                for s in [*(it["sources"] if isinstance(it.get("sources"), list) else []), it.get("source"), *(o.get("source") for o in _dicts(it.get("observations")))]
                if isinstance(s, str)}
    for sid in sorted(set(sources) - cited_sources - in_notes):
        rep.warnings.append(f"sources.yaml: källan {sid!r} används inte av någon uppgift")

    # Notes
    for fname, defs, items in (("notes/open-questions.yaml", "open_questions", pkg.open_questions),
                               ("notes/conflicts.yaml", "conflicts", pkg.conflicts),
                               ("notes/watch.yaml", "watch", pkg.watch),
                               ("notes/searches.yaml", "searches", pkg.searches)):
        if not _schema(_validator("notes.schema.json", defs), items, fname, rep):
            continue
        for it in items:
            iid = it["id"]
            if iid in seen:
                rep.errors.append(f"{fname}: ID {iid!r} används redan i {seen[iid]}")
            seen[iid] = fname
            for f in it.get("facts") or []:
                if f not in pkg.facts:
                    rep.errors.append(f"{fname}: {iid}: hänvisar till okänd uppgift {f!r}")
            srcs = list(it.get("sources") or []) + list(it.get("included") or []) + [o["source"] for o in it.get("observations") or []]
            if fname == "notes/watch.yaml":
                srcs.append(it["source"])
                exp = it.get("expected") or {}
                _check_date_order(f"{fname}: {iid}", exp.get("from"), exp.get("to"), "expected.to ligger före expected.from", rep)
            res = it.get("resolution") or {}
            if res.get("preferred_source"):
                srcs.append(res["preferred_source"])
            for s in srcs:
                if s not in sources:
                    rep.errors.append(f"{fname}: {iid}: hänvisar till okänd källa {s!r}")
            if res.get("status") == "resolved" and not (res.get("preferred_source") and res.get("explanation")):
                rep.errors.append(f"{fname}: {iid}: en löst konflikt kräver preferred_source och explanation")
            if it.get("status") == "answered" and not it.get("answer"):
                rep.errors.append(f"{fname}: {iid}: en besvarad fråga kräver answer")

    # Questions in the manifest, when they are tied to facts and open questions
    open_ids = {q["id"] for q in pkg.open_questions if isinstance(q, dict) and "id" in q}
    qseen: set[str] = set()
    for q in questions(m):
        if not q["linked"]:
            continue
        if q["id"] in qseen:
            rep.errors.append(f"knowledge-package.yaml: coverage.questions: ID {q['id']!r} förekommer mer än en gång")
        qseen.add(q["id"])
        for f in q["answered_by"]:
            if f not in pkg.facts:
                rep.errors.append(f"knowledge-package.yaml: coverage.questions {q['id']}: answered_by hänvisar till okänd uppgift {f!r}")
        for o in q["open"]:
            if o not in open_ids:
                rep.errors.append(f"knowledge-package.yaml: coverage.questions {q['id']}: open hänvisar till okänd öppen fråga {o!r}")
        if not q["answered_by"] and not q["open"]:
            rep.warnings.append(f"knowledge-package.yaml: coverage.questions {q['id']}: varken uppgifter eller öppna frågor besvarar frågan")

    # Review records
    rv = _validator("review-record.schema.json")
    for rec in pkg.reviews:
        name = pkg.rel(rec.path)
        if not _schema(rv, rec.data, name, rep):
            continue
        r = rec.data
        if record_id(r) != r["review_id"]:
            rep.errors.append(f"{name}: review_id stämmer inte med innehållet – granskningsposter får inte ändras i efterhand")
        if rec.path.stem != r["review_id"] or rec.path.parent.name != r["fact_id"]:
            rep.errors.append(f"{name}: ska ligga i reviews/{r['fact_id']}/{r['review_id']}.json")
        if r["fact_id"] not in pkg.facts:
            rep.warnings.append(f"{name}: uppgiften {r['fact_id']!r} finns inte längre; granskningen ligger kvar i historiken")
    av = _validator("agent-review.schema.json")
    for rec in pkg.agent_reviews:
        name = pkg.rel(rec.path)
        if _schema(av, rec.data, name, rep) and not (agent_review_id(rec.data) == rec.data["id"] == rec.path.stem):
            rep.errors.append(f"{name}: id stämmer inte med innehållet – granskningsposter får inte ändras i efterhand")
    return rep
