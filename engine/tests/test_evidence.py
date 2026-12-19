"""Format additions in 0.1.10: what follows a hit, facts that build on facts, citations' assessments, source fields, notes by id."""

from __future__ import annotations

import datetime as dt
import json
import shutil
from pathlib import Path

import pytest
import yaml

from kpkit.cli import main
from kpkit.export import build_export
from kpkit.loader import load_package
from kpkit.query import _brief, search, search_notes
from kpkit.rules import fact_refs, release_id
from kpkit.validate import validate_package

FIXTURE = Path(__file__).parent / "fixtures" / "helgdagar"
TODAY = dt.date(2026, 12, 6)
REFS = "known[].facts[]"


@pytest.fixture
def pkg_dir(tmp_path: Path) -> Path:
    dst = tmp_path / "pkg"
    shutil.copytree(FIXTURE, dst)
    return dst


def manifest(p: Path, change) -> None:
    f = p / "knowledge-package.yaml"
    m = yaml.safe_load(f.read_text(encoding="utf-8"))
    change(m)
    f.write_text(yaml.safe_dump(m, allow_unicode=True, sort_keys=False), encoding="utf-8")


def front(p: Path, fid: str, change) -> None:
    f = p / "facts" / f"{fid}.md"
    _, head, body = f.read_text(encoding="utf-8").split("---\n", 2)
    d = yaml.safe_load(head)
    change(d)
    f.write_text("---\n" + yaml.safe_dump(d, allow_unicode=True, sort_keys=False) + "---\n" + body, encoding="utf-8")


def report(p: Path):
    return validate_package(load_package(p), TODAY)


def export(p: Path) -> dict:
    return build_export(load_package(p), TODAY, built_at="x")


def add_summary(p: Path, facts=("datum-paskdagen", "datum-midsommardagen"), **check) -> None:
    manifest(p, lambda m: m["fact_types"].update(samlad={"label": "Samlad bild", "fact_refs": [REFS], "value_schema": {
        "type": "object", "properties": {"support": {"enum": ["rule", "mixed"]}, "binding": {"type": "boolean"}, "why": {"type": "string"}}}}))
    d = yaml.safe_load((p / "facts" / "datum-paskdagen.md").read_text(encoding="utf-8").split("---\n")[1])
    d |= {"id": "samlad", "type": "samlad", "title": "Rörliga helgdagar", "value": {"support": "rule", "binding": True, "why": "x", "known": [{"facts": list(facts)}]}}
    d["check"] |= check
    (p / "facts" / "samlad.md").write_text("---\n" + yaml.safe_dump(d, allow_unicode=True, sort_keys=False) + "---\n\nTvå helgdagar flyttar sig.\n", encoding="utf-8")


def test_a_package_without_the_new_fields_keeps_its_release_id_and_export(pkg_dir):
    assert release_id(load_package(pkg_dir)) == release_id(load_package(FIXTURE))
    f = export(pkg_dir)["facts"][0]
    assert not {"example", "builds_on", "basis_changed", "agent_review"} & set(f)


def test_fact_refs():
    v = {"known": [{"facts": ["a", "b"]}, {"facts": ["b", "c"]}, {}], "main": "d", "deep": {"x": "e"}}
    assert fact_refs(v, [REFS, "main", "deep.x", "nope[].x"]) == ["a", "b", "c", "d", "e"]
    assert fact_refs(None, [REFS]) == []


def test_facts_a_fact_builds_on_must_exist(pkg_dir):
    add_summary(pkg_dir, ("datum-paskdagen", "finns-inte", "samlad"))
    errs = report(pkg_dir).errors
    assert any("okänd uppgift 'finns-inte'" in e for e in errs) and any("sig själv" in e for e in errs)


def test_basis_is_recorded_and_a_change_under_it_is_reported(pkg_dir, capsys):
    add_summary(pkg_dir)
    assert main(["basis", "-C", str(pkg_dir)]) == 0 and "inte noterat" in capsys.readouterr().out
    assert main(["basis", "--record", "-C", str(pkg_dir)]) == 0
    once = (pkg_dir / "facts" / "samlad.md").read_text(encoding="utf-8")
    assert main(["basis", "--record", "-C", str(pkg_dir)]) == 0
    assert (pkg_dir / "facts" / "samlad.md").read_text(encoding="utf-8") == once and once.count("based_on") == 1
    assert report(pkg_dir).ok and not any("underlaget har ändrats" in w for w in report(pkg_dir).warnings)
    front(pkg_dir, "datum-paskdagen", lambda d: d.update(title="Påskdagen, ändrad"))
    assert any("samlad.md: underlaget har ändrats" in w and "datum-paskdagen" in w for w in report(pkg_dir).warnings)
    ex = export(pkg_dir)
    f = next(x for x in ex["facts"] if x["id"] == "samlad")
    assert f["builds_on"] == ["datum-paskdagen", "datum-midsommardagen"] and f["basis_changed"] == ["datum-paskdagen"]
    assert "ändrats" in _brief(f, ex, TODAY)["verification"]["basis_changed_label"]
    capsys.readouterr()
    assert main(["basis", "-C", str(pkg_dir)]) == 1
    assert main(["basis", "--record", "samlad", "-C", str(pkg_dir)]) == 0
    assert not export(pkg_dir)["facts"][-1].get("basis_changed")


def test_a_hit_carries_its_reservations(pkg_dir):
    add_summary(pkg_dir)
    (pkg_dir / "notes" / "conflicts.yaml").write_text(yaml.safe_dump([{
        "id": "konflikt-rorliga", "subject": "Vilka helgdagar som är rörliga", "facts": ["samlad"],
        "observations": [{"source": "sfs-1989-253", "value": "två"}, {"source": "sfs-1989-253", "value": "fem"}], "resolution": {"status": "open"}}],
        allow_unicode=True), encoding="utf-8")
    front(pkg_dir, "samlad", lambda d: d["check"].update(status="partially_supported", note="Vår slutsats."))
    ex = export(pkg_dir)
    hit = _brief(search(ex, TODAY, "rörliga helgdagar")[0], ex, TODAY)
    assert hit["id"] == "samlad" and hit["value"] == {"support": "rule", "binding": True}  # enum and boolean by default
    assert hit["check_note"] == "Vår slutsats." and hit["conflicts"][0]["state"] == "open" and len(hit["builds_on"]) == 2
    assert [n["id"] for n in search_notes(ex, "rörliga helgdagar")][:1] == ["konflikt-rorliga"]
    plain = _brief(next(f for f in ex["facts"] if f["id"] == "datum-paskdagen"), ex, TODAY)
    assert not {"check_note", "conflicts", "builds_on"} & set(plain)
    for fields, want in ((["why"], {"why": "x"}), ([], None)):
        manifest(pkg_dir, lambda m, fields=fields: m["fact_types"]["samlad"].update(search_fields=fields))
        ex = export(pkg_dir)
        assert _brief(next(f for f in ex["facts"] if f["id"] == "samlad"), ex, TODAY).get("value") == want


def test_citation_assessment_is_checked_against_the_type(pkg_dir, capsys):
    kind = yaml.safe_load((pkg_dir / "facts" / "datum-paskdagen.md").read_text(encoding="utf-8").split("---\n")[1])["type"]
    manifest(pkg_dir, lambda m: m["fact_types"][kind].update(assessment_schema={"type": "object", "required": ["certainty"], "properties": {"certainty": {"enum": ["high", "low"]}}}))
    front(pkg_dir, "datum-paskdagen", lambda d: d["citations"][0].update(assessment={"certainty": "kanske"}))
    assert any("assessment: certainty" in e for e in report(pkg_dir).errors)
    front(pkg_dir, "datum-paskdagen", lambda d: d["citations"][0].update(assessment={"certainty": "low"}))
    ex = export(pkg_dir)
    assert _brief(search(ex, TODAY, "påskdagen")[0], ex, TODAY)["sources"][0]["assessment"] == {"certainty": "low"}
    main(["show", "datum-paskdagen", "-C", str(pkg_dir)])
    assert "Bedömning i källan" in capsys.readouterr().out


def test_example_is_shown_apart_and_not_searched(pkg_dir, capsys):
    front(pkg_dir, "datum-paskdagen", lambda d: d.update(example="Anta att zebran väger 100 kilo."))
    ex = export(pkg_dir)
    assert search(ex, TODAY, "zebran") == []
    main(["show", "datum-paskdagen", "-C", str(pkg_dir)])
    assert "Påhittat räkneexempel, inte en uppgift ur källan: Anta" in capsys.readouterr().out


def second_source(p: Path, **fields) -> None:
    f = p / "sources.yaml"
    s = yaml.safe_load(f.read_text(encoding="utf-8"))
    s[0] |= {k: v for k, v in fields.items() if k != "only_new"}
    s.append({**s[0], "id": "kopia", "url": "https://example.org/kopia"})
    s[1].pop("content_hash", None)
    f.write_text(yaml.safe_dump(s, allow_unicode=True, sort_keys=False), encoding="utf-8")


def test_one_study_in_two_sources_is_warned_about_in_a_synthesis_only(pkg_dir):
    second_source(pkg_dir, study="studie-a")
    cite = lambda d: d["citations"].append({"source": "kopia", "locator": {"kind": "page", "value": "1"}})  # noqa: E731
    front(pkg_dir, "datum-paskdagen", cite)
    assert not any("samma studie" in w for w in report(pkg_dir).warnings)
    front(pkg_dir, "datum-paskdagen", lambda d: d["check"].update(basis="synthesis", note="Läses ihop."))
    assert any("samma studie finns i flera av källorna: studie-a" in w for w in report(pkg_dir).warnings)
    front(pkg_dir, "datum-paskdagen", lambda d: d["check"].update(note="studie-a räknas en gång."))
    assert not any("samma studie" in w for w in report(pkg_dir).warnings)


def test_interest_follows_the_source_and_a_source_in_a_note_is_used(pkg_dir):
    second_source(pkg_dir, interest="Säljer kalendrar")
    ex = export(pkg_dir)
    assert _brief(ex["facts"][0], ex, TODAY)["sources"][0]["interest"] == "Säljer kalendrar"
    assert any("'kopia' används inte" in w for w in report(pkg_dir).warnings)
    q = pkg_dir / "notes" / "open-questions.yaml"
    items = yaml.safe_load(q.read_text(encoding="utf-8"))
    items[0]["sources"] = ["kopia"]
    q.write_text(yaml.safe_dump(items, allow_unicode=True), encoding="utf-8")
    assert not any("används inte" in w for w in report(pkg_dir).warnings)


def test_searches_are_validated_and_do_not_change_the_release(pkg_dir):
    before = release_id(load_package(pkg_dir))
    f = pkg_dir / "notes" / "searches.yaml"
    f.write_text("- {id: s-1, where: PubMed, query: 'sick leave', searched_on: 2026-12-01, hits: 12, included: [sfs-1989-253]}\n", encoding="utf-8")
    assert report(pkg_dir).ok and release_id(load_package(pkg_dir)) == before
    f.write_text("- {id: s-1, where: PubMed, query: 'sick leave', searched_on: 2026-12-01, included: [okand]}\n", encoding="utf-8")
    assert any("okänd källa 'okand'" in e for e in report(pkg_dir).errors)


def test_an_invalid_date_is_reported_and_does_not_crash(pkg_dir):
    f = pkg_dir / "sources.yaml"
    f.write_text(f.read_text(encoding="utf-8").replace("accessed_on: ", "accessed_on: okänt # ", 1), encoding="utf-8")
    assert any("accessed_on" in e for e in report(pkg_dir).errors)


def test_show_takes_several_ids_and_notes(pkg_dir, capsys):
    assert main(["show", "datum-paskdagen", "oq-aftnar-avtal", "-C", str(pkg_dir)]) == 0
    out = capsys.readouterr().out
    assert "datum-paskdagen –" in out and "[öppen fråga, öppen]" in out
    assert main(["show", "oq-aftnar-avtall", "-C", str(pkg_dir)]) == 2
    assert "Menade du: oq-aftnar-avtal" in capsys.readouterr().err


def test_search_weighs_rare_words_and_type_weight(pkg_dir):
    ex = export(pkg_dir)
    for f in ex["facts"]:
        f["statement"] += " Helgdag."
    assert search(ex, TODAY, "vilken helgdag är midsommardagen")[0]["id"] == "datum-midsommardagen"
    assert len(search(ex, TODAY, "vad gäller för midsommardagen")) < len(ex["facts"])  # function words do not bring in everything
    ex = json.loads(json.dumps(ex))
    t = next(f["type"] for f in ex["facts"] if f["id"] == "helgdagar-aftnar")
    others = [f for f in ex["facts"] if f["type"] != t]
    if others:
        ex["package"]["fact_types"][t]["search_weight"] = 5
        assert search(ex, TODAY, "helgdag")[0]["type"] == t
