"""Engine rules: validation, fingerprints, release id, review import and review state."""

from __future__ import annotations

import datetime as dt
import json
import re
import shutil
from pathlib import Path

import pytest
import yaml

from kpkit.cli import main
from kpkit.export import ValidationFailed, build_export
from kpkit.loader import load_package
from kpkit.reviews import import_reviews
from kpkit.rules import needs_recheck, release_id, validity
from kpkit.validate import validate_package

HERE = Path(__file__).parent
FIXTURE = HERE / "fixtures" / "helgdagar"
TODAY = dt.date(2026, 12, 6)


@pytest.fixture
def pkg_dir(tmp_path: Path) -> Path:
    dst = tmp_path / "pkg"
    shutil.copytree(FIXTURE, dst)
    return dst


def load(p: Path):
    return load_package(p)


def edit_fact(p: Path, fid: str, old: str, new: str) -> None:
    f = p / "facts" / f"{fid}.md"
    text = f.read_text(encoding="utf-8")
    assert old in text, old
    f.write_text(text.replace(old, new, 1), encoding="utf-8")


def errors_after(p: Path) -> list[str]:
    return validate_package(load(p), TODAY).errors


def review_export(pkg, items, reviewer="e2e-test"):
    exp = build_export(pkg, TODAY, built_at="x")
    fps = {f["id"]: f["fingerprint"] for f in exp["facts"]}
    return {"format": "knowledge-review-export", "format_version": "1.0", "package_id": pkg.id,
            "release_id": exp["release_id"], "reviewer": reviewer, "exported_at": "2026-12-06T10:00:00",
            "items": [{"fact_id": fid, "fingerprint": fps.get(fid, "0" * 16), "verdict": v, "comment": c,
                       "reviewed_at": at} for fid, v, c, at in items]}


def fact_of(pkg, fid):
    return next(f for f in build_export(pkg, TODAY, built_at="x")["facts"] if f["id"] == fid)


# --- validation -------------------------------------------------------------------------------

def test_fixture_is_valid(pkg_dir):
    rep = validate_package(load(pkg_dir), TODAY)
    assert rep.ok, rep.errors


@pytest.mark.parametrize("fid,old,new,expect", [
    ("datum-paskdagen", "source: sfs-1989-253", "source: finns-inte", "okänd källa"),
    ("datum-paskdagen", "type: date_rule", "type: okand_typ", "finns inte under fact_types"),
    ("datum-paskdagen", "rule: computed", "rule: gissad", "value"),
    ("datum-paskdagen", "topics: [datum]", "topics: [okant-amne]", "ämnet 'okant-amne'"),
    ("datum-paskdagen", "checked_on: 2026-12-06", "checked_on: 2027-01-01", "framtiden"),
    ("datum-paskdagen", "id: datum-paskdagen", "id: helgdagar-vilka", "ID"),
    ("helgdagar-aftnar", "  note: Lagen", "  hint: Lagen", "schema"),
    ("helgdagar-aftnar", "related: [helgdagar-vilka]", "related: [saknas]", "okänd uppgift 'saknas'"),
])
def test_validation_catches(pkg_dir, fid, old, new, expect):
    edit_fact(pkg_dir, fid, old, new)
    errs = errors_after(pkg_dir)
    assert any(expect in e for e in errs), errs


def test_value_required(pkg_dir):
    edit_fact(pkg_dir, "datum-paskdagen", "value: {holiday: påskdagen, rule: computed}\n", "")
    assert any("kräver ett strukturerat value" in e for e in errors_after(pkg_dir))


def test_dates_in_order(pkg_dir):
    edit_fact(pkg_dir, "datum-paskdagen", "check:", "valid_from: 2027-01-01\nvalid_to: 2026-01-01\ncheck:")
    assert any("valid_to ligger före valid_from" in e for e in errors_after(pkg_dir))


def test_engine_version_is_enforced(pkg_dir):
    m = pkg_dir / "knowledge-package.yaml"
    text = m.read_text(encoding="utf-8")
    m.write_text(re.sub(r'^engine: .*$', 'engine: ">=9"', text, flags=re.M), encoding="utf-8")
    assert any("kräver motorversion" in e for e in errors_after(pkg_dir))


def test_duplicate_source_id(pkg_dir):
    s = pkg_dir / "sources.yaml"
    entries = yaml.safe_load(s.read_text(encoding="utf-8"))
    s.write_text(yaml.safe_dump(entries + entries, allow_unicode=True), encoding="utf-8")
    assert any("förekommer mer än en gång" in e for e in errors_after(pkg_dir))


def test_note_references_checked(pkg_dir):
    q = pkg_dir / "notes" / "open-questions.yaml"
    q.write_text(q.read_text(encoding="utf-8").replace("facts: [helgdagar-aftnar]", "facts: [saknas]"), encoding="utf-8")
    assert any("okänd uppgift 'saknas'" in e for e in errors_after(pkg_dir))


def test_build_refuses_invalid(pkg_dir):
    edit_fact(pkg_dir, "datum-paskdagen", "source: sfs-1989-253", "source: finns-inte")
    with pytest.raises(ValidationFailed):
        build_export(load(pkg_dir), TODAY)


# --- fingerprint and release id --------------------------------------------------------------

def test_fingerprint_ignores_bookkeeping(pkg_dir):
    before = fact_of(load(pkg_dir), "datum-paskdagen")["fingerprint"]
    edit_fact(pkg_dir, "datum-paskdagen", "checked_on: 2026-12-06", "checked_on: 2026-12-05")
    edit_fact(pkg_dir, "datum-paskdagen", "check:", "review_by: 2027-06-01\ncheck:")
    s = pkg_dir / "sources.yaml"
    s.write_text(s.read_text(encoding="utf-8").replace("accessed_on: 2026-12-06", "accessed_on: 2026-12-01"), encoding="utf-8")
    assert fact_of(load(pkg_dir), "datum-paskdagen")["fingerprint"] == before


@pytest.mark.parametrize("change", ["locator", "quote", "statement", "value", "source_url", "source_edition"])
def test_fingerprint_follows_content_and_support(pkg_dir, change):
    before = fact_of(load(pkg_dir), "datum-paskdagen")["fingerprint"]
    if change == "locator":
        edit_fact(pkg_dir, "datum-paskdagen", 'value: "2 §"', 'value: "2 § första stycket"')
    elif change == "quote":
        edit_fact(pkg_dir, "datum-paskdagen", 'quote: "söndagen', 'quote: "Söndagen')
    elif change == "statement":
        edit_fact(pkg_dir, "datum-paskdagen", "Påskdagen är", "Påskdagen infaller")
    elif change == "value":
        edit_fact(pkg_dir, "datum-paskdagen", "rule: computed", "rule: fixed_date")
    else:
        s = pkg_dir / "sources.yaml"
        old, new = (("riksdagen.se/sv/", "riksdagen.se/en/") if change == "source_url"
                    else ("t.o.m. SFS 2004:1320", "t.o.m. SFS 2030:1"))
        s.write_text(s.read_text(encoding="utf-8").replace(old, new), encoding="utf-8")
    assert fact_of(load(pkg_dir), "datum-paskdagen")["fingerprint"] != before


def test_release_id_is_content_hash(pkg_dir):
    a = build_export(load(pkg_dir), TODAY, built_at="2026-01-01T00:00:00+00:00")
    b = build_export(load(pkg_dir), TODAY, built_at="2026-06-01T00:00:00+00:00")
    assert a["release_id"] == b["release_id"]
    edit_fact(pkg_dir, "datum-paskdagen", "Påskdagen är", "Påskdagen infaller")
    assert build_export(load(pkg_dir), TODAY)["release_id"] != a["release_id"]


# --- reviews ---------------------------------------------------------------------------------

def test_dry_run_writes_nothing(pkg_dir):
    pkg = load(pkg_dir)
    exp = review_export(pkg, [("datum-paskdagen", "correct", "", "2026-12-06T10:00:00")])
    rep = import_reviews(pkg, exp, TODAY, apply=False)
    assert [r["fact_id"] for r in rep["new"]] == ["datum-paskdagen"]
    assert not list((pkg_dir / "reviews").rglob("*.json"))


def test_full_review_cycle(pkg_dir):
    pkg = load(pkg_dir)
    rid0 = release_id(pkg)
    exp = review_export(pkg, [
        ("datum-paskdagen", "correct", "Stämmer med 2 §.", "2026-12-06T10:00:00"),
        ("helgdagar-aftnar", "unclear", "Bör formuleras försiktigare.", "2026-12-06T10:01:00"),
        ("datum-midsommardagen", "wrong", "Testkommentar.", "2026-12-06T10:02:00"),
        ("finns-inte", "correct", "", "2026-12-06T10:03:00"),
    ])
    rep = import_reviews(pkg, exp, TODAY, apply=True)
    assert len(rep["new"]) == 3 and [r["fact_id"] for r in rep["unknown"]] == ["finns-inte"]

    pkg = load(pkg_dir)
    assert validate_package(pkg, TODAY).ok
    rid1 = release_id(pkg)
    assert rid1 != rid0
    assert fact_of(pkg, "datum-paskdagen")["status"] == "human_approved"
    assert fact_of(pkg, "helgdagar-aftnar")["status"] == "human_unclear"
    assert fact_of(pkg, "datum-midsommardagen")["status"] == "human_disputed"
    assert fact_of(pkg, "datum-alla-helgons-dag")["status"] == "agent_supported"

    # A repeated import changes nothing.
    rep2 = import_reviews(pkg, exp, TODAY, apply=True)
    assert not rep2["new"] and len(rep2["already"]) == 3
    assert release_id(load(pkg_dir)) == rid1

    # Change the locator under the same source id: the approval no longer counts.
    edit_fact(pkg_dir, "datum-paskdagen", 'value: "2 §"', 'value: "2 § fjärde strecksatsen"')
    pkg = load(pkg_dir)
    f = fact_of(pkg, "datum-paskdagen")
    assert f["status"] == "agent_supported" and f["review"]["state"] == "needs_rereview"
    assert f["review"]["needs_rereview"] and len(f["review"]["history"]) == 1
    assert f["review"]["history"][0]["concerns_current_version"] is False

    # The old review cannot be imported again against the changed fact.
    rep3 = import_reviews(pkg, exp, TODAY, apply=True)
    [row] = rep3["needs_rereview"]
    assert row["fact_id"] == "datum-paskdagen" and row["in_history"] is True
    assert sorted(r["fact_id"] for r in rep3["already"]) == ["datum-midsommardagen", "helgdagar-aftnar"]
    f = fact_of(load(pkg_dir), "datum-paskdagen")
    assert f["review"]["state"] == "needs_rereview" and len(f["review"]["history"]) == 1


def test_old_review_of_changed_fact_is_not_imported(pkg_dir):
    pkg = load(pkg_dir)
    exp = review_export(pkg, [("datum-paskdagen", "correct", "", "2026-12-06T10:00:00")])
    edit_fact(pkg_dir, "datum-paskdagen", 'value: "2 §"', 'value: "2 § fjärde strecksatsen"')
    rep = import_reviews(load(pkg_dir), exp, TODAY, apply=True)
    assert [r["fact_id"] for r in rep["needs_rereview"]] == ["datum-paskdagen"] and not rep["new"]
    assert not list((pkg_dir / "reviews").rglob("*.json"))


def test_latest_review_of_current_version_decides(pkg_dir):
    pkg = load(pkg_dir)
    import_reviews(pkg, review_export(pkg, [("datum-paskdagen", "correct", "", "2026-12-06T10:00:00")]), TODAY, apply=True)
    pkg = load(pkg_dir)
    import_reviews(pkg, review_export(pkg, [("datum-paskdagen", "wrong", "Ändrat mig.", "2026-12-06T11:00:00")],
                                      reviewer="annan"), TODAY, apply=True)
    f = fact_of(load(pkg_dir), "datum-paskdagen")
    assert f["status"] == "human_disputed" and len(f["review"]["history"]) == 2


def test_tampered_review_record_is_an_error(pkg_dir):
    pkg = load(pkg_dir)
    import_reviews(pkg, review_export(pkg, [("datum-paskdagen", "wrong", "x", "2026-12-06T10:00:00")]), TODAY, apply=True)
    rec = next((pkg_dir / "reviews").rglob("*.json"))
    data = json.loads(rec.read_text(encoding="utf-8"))
    data["verdict"] = "correct"
    rec.write_text(json.dumps(data), encoding="utf-8")
    assert any("får inte ändras" in e for e in errors_after(pkg_dir))


def test_wrong_package_is_refused(pkg_dir):
    pkg = load(pkg_dir)
    exp = review_export(pkg, [])
    exp["package_id"] = "annat-paket"
    with pytest.raises(ValueError, match="annat-paket"):
        import_reviews(pkg, exp, TODAY)


# --- dates, shared with the web app -------------------------------------------------------------

VECTORS = json.loads((HERE / "vectors" / "recheck.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("case", VECTORS["needs_recheck"])
def test_needs_recheck_vectors(case):
    assert needs_recheck(case["review_by"], dt.date.fromisoformat(case["today"])) is case["expected"]


@pytest.mark.parametrize("case", VECTORS["validity"])
def test_validity_vectors(case):
    fact = {k: case[k] for k in ("valid_from", "valid_to") if case[k]}
    assert validity(fact, dt.date.fromisoformat(case["today"])) == case["expected"]


# --- CLI ---------------------------------------------------------------------------------------

def test_cli_build_and_import(pkg_dir, tmp_path, capsys):
    assert main(["build", "-C", str(pkg_dir), "--today", "2026-12-06"]) == 0
    export = json.loads((pkg_dir / "dist" / "knowledge-export.json").read_text(encoding="utf-8"))
    assert export["format"] == "knowledge-package-export" and export["summary"]["facts"] == 6
    review = review_export(load(pkg_dir), [("datum-paskdagen", "correct", "", "2026-12-06T10:00:00")])
    f = tmp_path / "granskning.json"
    f.write_text(json.dumps(review), encoding="utf-8")
    assert main(["review", "import", str(f), "-C", str(pkg_dir), "--today", "2026-12-06"]) == 0
    assert "Torrkörning" in capsys.readouterr().out
    assert main(["review", "import", str(f), "-C", str(pkg_dir), "--today", "2026-12-06", "--apply"]) == 0
    assert main(["show", "datum-paskdagen", "-C", str(pkg_dir), "--today", "2026-12-06"]) == 0
    assert "Granskad och godkänd av människa" in capsys.readouterr().out
    assert main(["show", "okand", "-C", str(pkg_dir)]) == 2


TEMPLATE = HERE.parents[2] / "knowledge-package-template"


@pytest.mark.skipif(not TEMPLATE.exists(), reason="mallen ligger inte bredvid verktygslådan")
@pytest.mark.parametrize("rel", [".", "examples/allmanna-helgdagar"])
def test_template_validates(rel):
    rep = validate_package(load_package(TEMPLATE / rel), TODAY)
    assert rep.ok, rep.errors


@pytest.mark.skipif(not TEMPLATE.exists(), reason="mallen ligger inte bredvid verktygslådan")
def test_fixture_matches_template_example():
    ex = TEMPLATE / "examples" / "allmanna-helgdagar"
    for f in sorted(FIXTURE.rglob("*")):
        if f.is_file() and f.name != ".gitkeep":
            assert (ex / f.relative_to(FIXTURE)).read_text(encoding="utf-8") == f.read_text(encoding="utf-8"), f
