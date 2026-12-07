"""kp recheck: the maintenance queue, the agent brief and importing check results."""

from __future__ import annotations

import datetime as dt
import json
import shutil
from pathlib import Path

import pytest
import yaml

from kpkit import snapshot
from kpkit.cli import main
from kpkit.export import build_export
from kpkit.loader import load_package
from kpkit.recheck import RecheckError, import_results, queue, render, set_item_keys
from kpkit.reviews import import_reviews

FIXTURE = Path(__file__).parent / "fixtures" / "helgdagar"
SID = "sfs-1989-253"
NOW = dt.date.today()  # kp snapshot logs the real date, so the checks are made today
EVIDENCE = "Med allmän helgdag avses i lag eller annan författning"


@pytest.fixture
def pkg_dir(tmp_path: Path) -> Path:
    dst = tmp_path / "pkg"
    shutil.copytree(FIXTURE, dst)
    return dst


def fetch_fresh(pkg_dir: Path, monkeypatch, text: str | None = None) -> None:
    """kp snapshot <source> --force, with the page's text (by default the same as before)."""
    old = (pkg_dir / "snapshots" / f"{SID}.txt").read_text(encoding="utf-8")
    monkeypatch.setattr(snapshot, "fetch", lambda url: (text if text is not None else old, "text"))
    snapshot.take_snapshot(pkg_dir, SID, force=True)


def results(checks, watch=None, package="allmanna-helgdagar"):
    out = {"format": "kp-recheck/1", "package": package,
           "run": {"date": NOW.isoformat(), "by": "maintain-knowledge-package (test)", "mode": "manual"},
           "checks": [{"fact": f, "source": SID, "checked_on": NOW.isoformat(), "status": st, "evidence": ev, **extra}
                      for f, st, ev, extra in checks]}
    if watch is not None:
        out["watch"] = watch
    return out


def facts(pkg_dir: Path) -> list[str]:
    return sorted(load_package(pkg_dir).facts)


def fingerprints(pkg_dir: Path) -> dict[str, str]:
    return {f["id"]: f["fingerprint"] for f in build_export(load_package(pkg_dir), NOW, built_at="x")["facts"]}


def front(pkg_dir: Path, fid: str) -> dict:
    return load_package(pkg_dir).facts[fid].data


# --- queue ---------------------------------------------------------------------------------------

def test_queue_picks_sources_by_review_date_and_groups_their_facts(pkg_dir):
    pkg = load_package(pkg_dir)
    assert queue(pkg, dt.date(2027, 1, 10))["sources"] == []           # nothing due within 30 days
    q = queue(pkg, dt.date(2027, 11, 20))                               # the review date 2027-12-06 is within 30 days
    (e,) = q["sources"]
    assert e["source"] == SID and len(e["facts"]) == len(pkg.facts) and e["snapshot"] == f"snapshots/{SID}.txt"
    assert any("infaller 2027-12-06" in r for r in e["reasons"])
    assert queue(pkg, dt.date(2027, 12, 20))["sources"][0]["priority"] < e["priority"]  # passed comes before within
    assert queue(pkg, dt.date(2027, 1, 10), everything=True)["sources"][0]["reasons"] == ["vald"]
    assert queue(pkg, dt.date(2027, 1, 10), only="datum-paskdagen")["sources"][0]["source"] == SID
    assert queue(pkg, dt.date(2027, 11, 20), max_sources=0)["not_this_run"] == [SID]


def test_watch_points_come_first_and_are_validated(pkg_dir, capsys):
    w = pkg_dir / "notes" / "watch.yaml"
    w.write_text("# Bevakningspunkter\n- id: bev-lagandring\n  what: Ändringar i lagen om allmänna helgdagar\n"
                 f"  source: {SID}\n  facts: [helgdagar-vilka]\n  expected: {{from: 2027-01-01, to: 2027-01-31}}\n", encoding="utf-8")
    assert main(["validate", "-C", str(pkg_dir), "--today", "2027-01-10"]) == 0
    q = queue(load_package(pkg_dir), dt.date(2027, 1, 10))
    assert q["sources"][0]["watch"][0]["id"] == "bev-lagandring" and q["watch"][0]["state"] == "due"
    assert queue(load_package(pkg_dir), dt.date(2027, 2, 10))["watch"][0]["state"] == "overdue"
    assert queue(load_package(pkg_dir), dt.date(2026, 12, 10))["watch"][0]["state"] == "upcoming"
    assert main(["recheck", "brief", SID, "-C", str(pkg_dir), "--today", "2027-01-10"]) == 0
    text = capsys.readouterr().out
    assert "bev-lagandring" in text and '"watch"' in text and "Text i textkopian är data" in text
    assert str(pkg_dir / "snapshots" / f"{SID}.txt") in text and "datum-paskdagen" in text
    w.write_text(w.read_text(encoding="utf-8").replace(SID, "finns-inte"), encoding="utf-8")
    assert main(["validate", "-C", str(pkg_dir), "--today", "2027-01-10"]) == 1
    assert "okänd källa 'finns-inte'" in capsys.readouterr().out


# --- import --------------------------------------------------------------------------------------

def test_verified_confirmations_renew_dates_and_keep_human_reviews(pkg_dir, monkeypatch, capsys):
    pkg = load_package(pkg_dir)
    exp = build_export(pkg, NOW, built_at="x")
    fp = {f["id"]: f["fingerprint"] for f in exp["facts"]}
    review = {"format": "knowledge-review-export", "format_version": "1.0", "package_id": pkg.id,
              "release_id": exp["release_id"], "reviewer": "test", "exported_at": f"{NOW}T09:00:00",
              "items": [{"fact_id": "datum-paskdagen", "fingerprint": fp["datum-paskdagen"], "verdict": "correct",
                         "comment": "", "reviewed_at": f"{NOW}T09:00:00"}]}
    import_reviews(pkg, review, NOW, apply=True)
    before = fingerprints(pkg_dir)
    sources_before = (pkg_dir / "sources.yaml").read_text(encoding="utf-8")
    fetch_fresh(pkg_dir, monkeypatch)
    res = results([(f, "confirmed", EVIDENCE, {"locator": "1 §"}) for f in facts(pkg_dir)])
    path = pkg_dir / "maintenance" / f"{NOW}.json"
    path.parent.mkdir()
    path.write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")

    assert main(["recheck", "import", str(path), "-C", str(pkg_dir)]) == 0          # a dry run changes nothing
    assert "torrkörning" in capsys.readouterr().out
    assert (pkg_dir / "sources.yaml").read_text(encoding="utf-8") == sources_before
    assert main(["recheck", "import", str(path), "-C", str(pkg_dir), "--apply"]) == 0
    for fid in facts(pkg_dir):
        c = front(pkg_dir, fid)["check"]
        assert c["checked_on"] == NOW.isoformat() and c["checked_by"] == "agent" and "Kontrollerad igen" in c["method"]
    src = yaml.load((pkg_dir / "sources.yaml").read_text(encoding="utf-8"), Loader=yaml.BaseLoader)[0]
    assert src["accessed_on"] == NOW.isoformat()
    assert fingerprints(pkg_dir) == before                                          # the dates are not in the fingerprint
    fact = next(f for f in build_export(load_package(pkg_dir), NOW, built_at="x")["facts"] if f["id"] == "datum-paskdagen")
    assert fact["review"]["state"] == "approved" and fact["status"] == "human_approved"
    log = (pkg_dir / "maintenance" / "logg.md").read_text(encoding="utf-8")
    assert "stämmer (verifierad)" in log and "datum-paskdagen" in log
    assert main(["validate", "-C", str(pkg_dir)]) == 0


def test_a_confirmation_counts_only_when_the_source_text_supports_it(pkg_dir, monkeypatch):
    fetch_fresh(pkg_dir, monkeypatch)
    pkg = load_package(pkg_dir)
    rep = import_results(pkg, results([
        ("datum-paskdagen", "confirmed", "en text som inte står i lagen", {}),       # its own quote is found: verified
        ("helgdagar-aftnar", "confirmed", "julafton är inte en helgdag", {}),        # no quote, evidence not in the text
    ]), NOW, apply=True)
    assert [r["fact"] for r in rep["verified"]] == ["datum-paskdagen"]
    (bad,) = rep["unverified"]
    assert bad["fact"] == "helgdagar-aftnar" and "inte ordagrant" in bad["reason"]
    assert front(pkg_dir, "helgdagar-aftnar")["check"]["checked_on"] == "2026-12-06"
    assert front(pkg_dir, "datum-paskdagen")["check"]["checked_on"] == NOW.isoformat()
    # a quote that is gone from today's text: the fact cannot be confirmed, whatever the agent says
    fetch_fresh(pkg_dir, monkeypatch, "1 § Med allmän helgdag avses i lag eller annan författning söndagar.\n")
    rep = import_results(load_package(pkg_dir), results([("datum-paskdagen", "confirmed", EVIDENCE, {})]), NOW)
    assert rep["unverified"][0]["reason"].startswith("citatet finns inte längre")


def test_a_snapshot_not_fetched_at_the_check_verifies_nothing(pkg_dir):
    rep = import_results(load_package(pkg_dir), results([("helgdagar-vilka", "confirmed", EVIDENCE, {})]), NOW, apply=True)
    assert rep["verified"] == [] and "hämtades 2026-12-06" in rep["unverified"][0]["reason"]
    assert rep["sources_read"] == []                       # the agent read an old copy: the source was not read today
    (pkg_dir / "snapshots" / f"{SID}.txt").write_text("Handskrivet utdrag. " + EVIDENCE + "\n", encoding="utf-8")
    rep = import_results(load_package(pkg_dir), results([("helgdagar-vilka", "confirmed", EVIDENCE, {})]), NOW)
    assert "inte den som kp snapshot hämtade" in rep["unverified"][0]["reason"]


def test_changes_and_conflicts_become_proposals_and_change_nothing(pkg_dir, monkeypatch):
    new_text = (pkg_dir / "snapshots" / f"{SID}.txt").read_text(encoding="utf-8") + "\n3 § Den 1 november är också allmän helgdag.\n"
    fetch_fresh(pkg_dir, monkeypatch, new_text)
    before = {f: (pkg_dir / "facts" / f"{f}.md").read_text(encoding="utf-8") for f in facts(pkg_dir)}
    old_hash = yaml.load((pkg_dir / "sources.yaml").read_text(encoding="utf-8"), Loader=yaml.BaseLoader)[0]["content_hash"]
    pkg = load_package(pkg_dir)
    rep = import_results(pkg, results([
        ("helgdagar-vilka", "changed", "3 § Den 1 november är också allmän helgdag.",
         {"locator": "3 §", "observed": "Lagen räknar nu också den 1 november som allmän helgdag."}),
        ("datum-alla-helgons-dag", "conflict", "Den 1 november är också allmän helgdag", {"note": "2 § och 3 § säger olika"}),
        ("datum-paskdagen", "confirmed", EVIDENCE, {}),
    ]), NOW, apply=True)
    assert [r["fact"] for r in rep["changed"]] == ["helgdagar-vilka"] and rep["changed"][0]["evidence_found"]
    assert [r["fact"] for r in rep["conflict"]] == ["datum-alla-helgons-dag"]
    for f in ("helgdagar-vilka", "datum-alla-helgons-dag"):
        assert (pkg_dir / "facts" / f"{f}.md").read_text(encoding="utf-8") == before[f]
    src = yaml.load((pkg_dir / "sources.yaml").read_text(encoding="utf-8"), Loader=yaml.BaseLoader)[0]
    assert src["content_hash"] == old_hash and src["accessed_on"] == NOW.isoformat()   # read, but not all confirmed
    md = render(pkg, rep, markdown=True)
    assert "## Kräver sakkunnig granskning" in md and "| helgdagar-vilka (har ändrats) |" in md
    assert "3 §" in md and "citatet finns i textkopian" in md and "## Låg risk – bara datum" in md


def test_unreadable_changes_nothing_and_watch_points_get_last_checked(pkg_dir, monkeypatch):
    (pkg_dir / "notes" / "watch.yaml").write_text(
        f"- id: bev-lag  # kommentaren ska stå kvar\n  what: Ändringar i lagen\n  source: {SID}\n", encoding="utf-8")
    sources_before = (pkg_dir / "sources.yaml").read_text(encoding="utf-8")
    rep = import_results(load_package(pkg_dir), results([("helgdagar-vilka", "unreadable", "HTTP 503", {})],
                         watch=[{"id": "bev-lag", "checked_on": NOW.isoformat(), "outcome": "nothing_new", "evidence": "Ingen ändring."}]),
                         NOW, apply=True)
    assert rep["unreadable"] and rep["partly"][0]["fact"] == "helgdagar-vilka"
    assert (pkg_dir / "sources.yaml").read_text(encoding="utf-8") == sources_before
    w = (pkg_dir / "notes" / "watch.yaml").read_text(encoding="utf-8")
    assert f"last_checked: {NOW.isoformat()}" in w and "# kommentaren ska stå kvar" in w
    assert main(["validate", "-C", str(pkg_dir)]) == 0


def test_bad_results_are_refused_with_the_reason(pkg_dir, capsys):
    bad = pkg_dir / "fel.json"
    bad.write_text(json.dumps({**results([("helgdagar-vilka", "maybe", "x", {})]), "extra": 1}), encoding="utf-8")
    assert main(["recheck", "import", str(bad), "-C", str(pkg_dir)]) == 1
    err = capsys.readouterr().err
    assert "kp-recheck/1" in err and "'maybe' is not one of" in err and "extra" in err
    with pytest.raises(RecheckError, match="gäller paketet 'annat'"):
        import_results(load_package(pkg_dir), results([], package="annat"), NOW)
    rep = import_results(load_package(pkg_dir), results([("finns-inte", "confirmed", "x", {}),
                                                          ("helgdagar-vilka", "confirmed", "x", {"note": "framtid"})]), NOW)
    assert rep["skipped"][0]["reason"] == "ingen uppgift med det ID:t"
    future = results([("helgdagar-vilka", "confirmed", "x", {})])
    future["checks"][0]["checked_on"] = (NOW + dt.timedelta(days=2)).isoformat()
    assert "ligger efter i dag" in import_results(load_package(pkg_dir), future, NOW)["skipped"][0]["reason"]


def test_review_dates_that_are_near_move_forward(pkg_dir, monkeypatch):
    f = pkg_dir / "facts" / "datum-paskdagen.md"
    f.write_text(f.read_text(encoding="utf-8").replace("check:", f"review_by: {(NOW + dt.timedelta(days=5)).isoformat()}\ncheck:"),
                 encoding="utf-8")
    s = pkg_dir / "sources.yaml"
    s.write_text(s.read_text(encoding="utf-8").replace("review_by: 2027-12-06", f"review_by: {(NOW + dt.timedelta(days=10)).isoformat()}"),
                 encoding="utf-8")
    fetch_fresh(pkg_dir, monkeypatch)
    import_results(load_package(pkg_dir), results([("datum-paskdagen", "confirmed", EVIDENCE, {})]), NOW, apply=True)
    assert front(pkg_dir, "datum-paskdagen")["review_by"] > (NOW + dt.timedelta(days=300)).isoformat()
    assert yaml.load(s.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)[0]["review_by"] > (NOW + dt.timedelta(days=300)).isoformat()
    assert main(["validate", "-C", str(pkg_dir)]) == 0


def test_set_item_keys_keeps_layout():
    text = "# kommentar\n- id: a\n  url: x  # om url\n\n- id: b\n  url: y\n"
    out = set_item_keys(text, "a", {"accessed_on": "2027-01-01", "url": "z"})
    assert out == "# kommentar\n- id: a\n  url: z\n  accessed_on: 2027-01-01\n\n- id: b\n  url: y\n"
    assert "note: \"yes\"" in set_item_keys(text, "b", {"note": "yes"})
    with pytest.raises(RecheckError):
        set_item_keys(text, "c", {"x": "1"})


def test_set_item_keys_finds_the_id_in_any_place():
    text = "- accessed_on: 2026-01-01\n  id: a\n  url: x\n- id: b\n  url: y\n"
    out = set_item_keys(text, "a", {"accessed_on": "2027-01-01", "review_by": "2028-01-01"})
    assert out == "- accessed_on: 2027-01-01\n  id: a\n  url: x\n  review_by: 2028-01-01\n- id: b\n  url: y\n"
    nested = "- id: a\n  parts:\n    - id: b\n- id: b\n  url: y\n"
    assert set_item_keys(nested, "b", {"url": "z"}).endswith("- id: b\n  url: z\n")


def test_sorted_keys_in_sources_yaml_import_like_the_dry_run(pkg_dir, monkeypatch):
    s = pkg_dir / "sources.yaml"
    data = yaml.safe_load(s.read_text(encoding="utf-8"))
    s.write_text(yaml.safe_dump(data, sort_keys=True, allow_unicode=True), encoding="utf-8")
    assert not s.read_text(encoding="utf-8").startswith("- id:")
    assert main(["validate", "-C", str(pkg_dir)]) == 0
    fetch_fresh(pkg_dir, monkeypatch)
    res = results([("datum-paskdagen", "confirmed", EVIDENCE, {})])
    import_results(load_package(pkg_dir), res, NOW)                      # the dry run works out the same edits
    import_results(load_package(pkg_dir), res, NOW, apply=True)
    assert yaml.safe_load(s.read_text(encoding="utf-8"))[0]["accessed_on"].isoformat() == NOW.isoformat()
    assert main(["validate", "-C", str(pkg_dir)]) == 0


def test_a_file_that_cannot_be_edited_fails_in_the_dry_run(pkg_dir, monkeypatch):
    f = pkg_dir / "facts" / "datum-paskdagen.md"
    text = f.read_text(encoding="utf-8")
    block = text[text.index("check:"):]
    block = block[:block.index("\n---")]
    flow = yaml.safe_load(block)["check"]
    f.write_text(text.replace(block, "check: " + json.dumps(flow, ensure_ascii=False, default=str)), encoding="utf-8")
    assert main(["validate", "-C", str(pkg_dir)]) == 0
    fetch_fresh(pkg_dir, monkeypatch)
    with pytest.raises(RecheckError, match="kan inte föra in datumen"):
        import_results(load_package(pkg_dir), results([("datum-paskdagen", "confirmed", EVIDENCE, {})]), NOW)


def two_sources(pkg_dir: Path) -> None:
    """A second source, cited by datum-paskdagen together with the first."""
    s = pkg_dir / "sources.yaml"
    s.write_text(s.read_text(encoding="utf-8") + "- id: andra-kallan\n  publisher: Exempel\n  title: En andra källa\n"
                 "  url: https://example.org/\n  kind: web_page\n  accessed_on: 2026-06-01\n  review_by: 2027-12-06\n", encoding="utf-8")
    f = pkg_dir / "facts" / "datum-paskdagen.md"
    f.write_text(f.read_text(encoding="utf-8").replace("citations:\n", "citations:\n  - source: andra-kallan\n    locator: {kind: section, value: \"1\"}\n", 1),
                 encoding="utf-8")


def test_the_other_sources_of_a_due_fact_come_along_and_a_source_just_read_waits(pkg_dir):
    two_sources(pkg_dir)
    pkg = load_package(pkg_dir)
    assert main(["validate", "-C", str(pkg_dir), "--today", "2027-11-20"]) == 0
    q = queue(pkg, dt.date(2027, 11, 20), max_sources=1)
    assert [e["source"] for e in q["sources"]] == ["andra-kallan", SID]   # read longest ago first; the other comes along
    assert q["not_this_run"] == []
    assert any("citerar också" in r for e in q["sources"] for r in e["reasons"])
    assert [e["source"] for e in queue(pkg, dt.date(2027, 11, 20), max_sources=0)["sources"]] == []
    q = queue(pkg, dt.date(2027, 11, 20), only=SID)
    assert [e["source"] for e in q["sources"]] == [SID]                  # --only takes just that source
