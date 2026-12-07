"""Format additions in 0.1.2: synthesis facts, observed_on, questions tied to answers, search, quote check."""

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
from kpkit.query import search, stem
from kpkit.quotes import content_hash, find_quote, normalise, verify_quotes
from kpkit.rules import fingerprint
from kpkit.validate import validate_package

FIXTURE = Path(__file__).parent / "fixtures" / "helgdagar"
TODAY = dt.date(2026, 12, 6)


@pytest.fixture
def pkg_dir(tmp_path: Path) -> Path:
    dst = tmp_path / "pkg"
    shutil.copytree(FIXTURE, dst)
    return dst


def edit(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text, old
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


def manifest_set(p: Path, key: str, value) -> None:
    m = yaml.safe_load((p / "knowledge-package.yaml").read_text(encoding="utf-8"))
    m.update({key: value}) if key != "coverage.questions" else m["coverage"].update({"questions": value})
    (p / "knowledge-package.yaml").write_text(yaml.safe_dump(m, allow_unicode=True, sort_keys=False), encoding="utf-8")


def errors(p: Path) -> list[str]:
    return validate_package(load_package(p), TODAY).errors


# --- synthesis (check.basis) and observed_on ---------------------------------------------------------

def test_synthesis_needs_two_citations_and_a_note(pkg_dir):
    f = pkg_dir / "facts" / "datum-paskdagen.md"
    edit(f, "  status: supported\n", "  status: supported\n  basis: synthesis\n")
    errs = errors(pkg_dir)
    assert any("minst två källhänvisningar" in e for e in errs) and any("hur källorna har sammanställts" in e for e in errs)


def test_synthesis_is_shown_and_does_not_change_the_fingerprint(pkg_dir):
    f = pkg_dir / "facts" / "helgdagar-vilka.md"
    edit(f, "citations:\n", 'citations:\n  - source: sfs-1989-253\n    locator: {kind: provision, value: "2 §"}\n')
    pkg = load_package(pkg_dir)
    before = fingerprint(pkg.facts["helgdagar-vilka"], pkg.source_index())
    edit(f, "  checked_by: agent\n", "  checked_by: agent\n  basis: synthesis\n  note: 1 § och 2 § läses tillsammans.\n")
    assert errors(pkg_dir) == []
    pkg = load_package(pkg_dir)
    assert fingerprint(pkg.facts["helgdagar-vilka"], pkg.source_index()) == before  # check.* is not content
    ex = build_export(pkg, TODAY)
    assert next(x for x in ex["facts"] if x["id"] == "helgdagar-vilka")["check"]["basis"] == "synthesis"


def test_observed_on_is_content_and_cannot_be_in_the_future(pkg_dir):
    f = pkg_dir / "facts" / "datum-paskdagen.md"
    before = fingerprint(load_package(pkg_dir).facts["datum-paskdagen"], load_package(pkg_dir).source_index())
    edit(f, "title: Hur påskdagen bestäms\n", "title: Hur påskdagen bestäms\nobserved_on: 2026-12-01\n")
    pkg = load_package(pkg_dir)
    assert fingerprint(pkg.facts["datum-paskdagen"], pkg.source_index()) != before
    assert build_export(pkg, TODAY)["facts"][3]["observed_on"] == "2026-12-01"
    edit(f, "observed_on: 2026-12-01", "observed_on: 2027-01-01")
    assert any("observed_on ligger i framtiden" in e for e in errors(pkg_dir))


# --- coverage.questions tied to facts and open questions ---------------------------------------------

def test_plain_questions_still_validate(pkg_dir):
    """Packages made before 0.1.2 have questions as plain text; they still validate and get ids q1, q2 …"""
    manifest_set(pkg_dir, "coverage.questions", ["Vilka dagar är allmänna helgdagar i Sverige?", "Hur bestäms påskdagen?",
                                                  "När infaller midsommardagen?"])
    assert errors(pkg_dir) == []
    ex = build_export(load_package(pkg_dir), TODAY)
    assert [q["id"] for q in ex["questions"]] == ["q1", "q2", "q3"] and ex["questions"][0]["state"] == "not_linked"


def test_linked_questions_are_checked_and_reported(pkg_dir, capsys):
    manifest_set(pkg_dir, "coverage.questions", [
        {"id": "vilka", "text": "Vilka dagar är allmänna helgdagar?", "answered_by": ["helgdagar-vilka"]},
        {"id": "aftnar", "text": "Hur behandlas aftnar i avtal?", "open": ["oq-aftnar-avtal"]},
        "En fråga utan koppling",
    ])
    assert errors(pkg_dir) == []
    ex = build_export(load_package(pkg_dir), TODAY)
    states = {q["id"]: q["state"] for q in ex["questions"]}
    assert states == {"vilka": "answered", "aftnar": "partly", "q3": "not_linked"}
    assert main(["status", "-C", str(pkg_dir), "--today", "2026-12-06"]) == 0
    out = capsys.readouterr().out
    assert "[vilka] Vilka dagar är allmänna helgdagar? – besvarad" in out and "öppen fråga oq-aftnar-avtal (open)" in out


def test_linked_questions_with_unknown_ids_fail(pkg_dir):
    manifest_set(pkg_dir, "coverage.questions", [{"id": "x", "text": "?", "answered_by": ["finns-inte"], "open": ["oq-nej"]}])
    errs = errors(pkg_dir)
    assert any("okänd uppgift 'finns-inte'" in e for e in errs) and any("okänd öppen fråga 'oq-nej'" in e for e in errs)


# --- search -----------------------------------------------------------------------------------------

def export_of(p: Path) -> dict:
    return build_export(load_package(p), TODAY)


def ids(hits) -> list[str]:
    return [f["id"] for f in hits]


def test_stem():
    assert stem("helgdagarna") == stem("helgdagar") == "helgdag"
    assert stem("lag") == "lag"  # too short to cut


def test_search_finds_inflected_and_compound_words(pkg_dir):
    ex = export_of(pkg_dir)
    assert "helgdagar-vilka" in ids(search(ex, TODAY, "helgdagarna"))
    edit(pkg_dir / "facts" / "datum-paskdagen.md", "Påskdagen är söndagen", "Påskdagen (personalkostnader) är söndagen")
    assert "datum-paskdagen" in ids(search(export_of(pkg_dir), TODAY, "lönekostnader"))
    assert ids(search(ex, TODAY, "semesterlagen")) == []  # a bare last part ("lagen") is not a compound match


def test_search_aliases_in_manifest_and_fact(pkg_dir):
    manifest_set(pkg_dir, "search_aliases", [])
    assert ids(search(export_of(pkg_dir), TODAY, "fridagar")) == []
    manifest_set(pkg_dir, "search_aliases", [["fridag", "helgdag"]])
    assert "helgdagar-vilka" in ids(search(export_of(pkg_dir), TODAY, "fridagar"))  # inflected word in the group
    edit(pkg_dir / "facts" / "datum-paskdagen.md", "topics: [datum]\n", "topics: [datum]\naliases: [påsk]\n")
    assert ids(search(export_of(pkg_dir), TODAY, "påsk"))[0] == "datum-paskdagen"


# --- quotes -----------------------------------------------------------------------------------------

def test_normalise_pdf_text():
    raw = "söndagen när-\nmast efter den full­måne som\ninfaller ”på”"
    assert normalise(raw) == 'söndagen närmast efter den fullmåne som infaller "på"'


def test_find_quote_with_ellipsis_and_case():
    text = "Allmänna helgdagar är söndagarna, nyårsdagen, trettondedag jul och långfredagen."
    assert find_quote("Allmänna helgdagar är … nyårsdagen", text) == "found"
    assert find_quote("nyårsdagen [...] långfredagen", text) == "found"
    assert find_quote("långfredagen … nyårsdagen", text) == "not_found"  # parts out of order
    assert find_quote("allmänna helgdagar är söndagarna", text) == "found_ignoring_case"


def test_find_quote_across_a_page_break():
    # pdftotext: the page number on a line of its own in the footer, then a form feed
    footer = ("Arbetstagaren väljer själv om han eller hon vill ansöka om studieledighet och\n\n"
              "                                               17\n"
              "\fstudiestöd för en utbildning (oavsett om utbildningen är en förebyggande insats\n")
    assert find_quote("väljer själv om han eller hon vill ansöka om studieledighet och studiestöd för en utbildning",
                      footer) == "found"
    # the page number in the header after the form feed, and a word split by a hyphen across the break
    header = "ansöka om studie-\n\f   18\nledighet och studiestöd"
    assert find_quote("ansöka om studieledighet och studiestöd", header) == "found"
    # a number in the running text is kept: it is not on a line of its own next to a form feed
    text = "beloppet är\n17\nkronor per dag\fNästa sida"
    assert find_quote("beloppet är kronor per dag", text) == "not_found"
    assert find_quote("beloppet är 17 kronor per dag", text) == "found"
    # a quote that keeps the page number is still found in the text as it is
    assert find_quote("studieledighet och 17 studiestöd", footer) == "found"


def test_content_hash_keeps_page_numbers():
    """Page numbers are dropped only when quotes are looked up, so recorded hashes stay valid."""
    assert content_hash("sida ett\n\n 1\n\fsida två") != content_hash("sida ett\n\fsida två")


def write_snapshot(p: Path, text: str) -> None:
    (p / "snapshots").mkdir(exist_ok=True)
    (p / "snapshots" / "sfs-1989-253.txt").write_text(text, encoding="utf-8")


def all_quotes(p: Path) -> str:
    return "\n\n".join(c["quote"] for f in load_package(p).facts.values() for c in f.data["citations"] if c.get("quote"))


def drop_snapshots(p: Path) -> None:
    shutil.rmtree(p / "snapshots", ignore_errors=True)
    edit(p / "sources.yaml", next(ln for ln in (p / "sources.yaml").read_text(encoding="utf-8").splitlines(True)
                                  if "content_hash:" in ln), "")


def test_example_quotes_are_in_the_law_text(pkg_dir):
    rep = verify_quotes(load_package(pkg_dir))
    assert rep["counts"].get("found", 0) >= 2 and rep["sources"]["sfs-1989-253"]["hash_state"] == "same"
    assert main(["verify-quotes", "-C", str(pkg_dir)]) == 0


def test_verify_quotes(pkg_dir, capsys):
    drop_snapshots(pkg_dir)
    assert main(["verify-quotes", "-C", str(pkg_dir)]) == 1  # no copy of the source
    assert main(["verify-quotes", "-C", str(pkg_dir), "--allow-missing"]) == 0
    write_snapshot(pkg_dir, all_quotes(pkg_dir))
    capsys.readouterr()
    assert main(["verify-quotes", "-C", str(pkg_dir)]) == 0
    assert "content_hash saknas" in capsys.readouterr().out
    edit(pkg_dir / "facts" / "datum-paskdagen.md", "söndagen närmast efter", "måndagen närmast efter")
    rep = verify_quotes(load_package(pkg_dir))
    assert [c["fact_id"] for c in rep["citations"] if c["result"] == "not_found"] == ["datum-paskdagen"]
    assert main(["verify-quotes", "-C", str(pkg_dir)]) == 1


def test_verify_quotes_reports_a_changed_source(pkg_dir):
    drop_snapshots(pkg_dir)
    text = all_quotes(pkg_dir)
    write_snapshot(pkg_dir, text)
    edit(pkg_dir / "sources.yaml", "  accessed_on:", f"  content_hash: {content_hash(text)}\n  accessed_on:")
    assert errors(pkg_dir) == []
    assert main(["verify-quotes", "-C", str(pkg_dir)]) == 0
    write_snapshot(pkg_dir, text + "\nEn ny mening.")
    rep = verify_quotes(load_package(pkg_dir))
    assert rep["changed_sources"] == ["sfs-1989-253"]
    assert main(["verify-quotes", "-C", str(pkg_dir), "--json"]) == 1


def test_snapshot_outside_the_package_is_refused(pkg_dir):
    edit(pkg_dir / "sources.yaml", "  accessed_on:", "  snapshot: ../hemligt.txt\n  accessed_on:")
    assert main(["verify-quotes", "-C", str(pkg_dir)]) == 1


def test_export_has_no_new_keys_in_old_places(pkg_dir):
    """Additions are new keys only: an export reader for format 1.0 keeps working."""
    manifest_set(pkg_dir, "coverage.questions", ["En fråga"])
    ex = export_of(pkg_dir)
    assert ex["format_version"] == "1.0" and isinstance(ex["package"]["coverage"]["questions"][0], str)
    json.dumps(ex)
