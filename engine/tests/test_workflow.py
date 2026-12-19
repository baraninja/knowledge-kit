"""kp agent-review, diff, merge, test and fact-types, and the fetching and place checks added in 0.1.10."""

from __future__ import annotations

import datetime as dt
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from kpkit import snapshot
from kpkit.agent_review import AgentReviewError, import_round, queue, summary
from kpkit.cli import main
from kpkit.export import build_export
from kpkit.jats import jats_to_text
from kpkit.loader import load_package
from kpkit.quotes import check_place, content_hash, verify_quotes
from kpkit.rules import agent_review_state, release_id
from kpkit.snapshot import SnapshotError, html_to_text, looks_blocked, take_snapshot
from kpkit.validate import validate_package
from kpkit.versions import same_place

FIXTURE = Path(__file__).parent / "fixtures" / "helgdagar"
TODAY = dt.date(2026, 12, 6)
FID = "datum-paskdagen"


@pytest.fixture
def pkg_dir(tmp_path: Path) -> Path:
    dst = tmp_path / "pkg"
    shutil.copytree(FIXTURE, dst)
    return dst


def edit(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text, old
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


# --- agent review -------------------------------------------------------------------------------

def answer(p: Path, **verdicts) -> dict:
    items = [i for part in queue(load_package(p))["parts"] for i in part]
    return {"reviewer": "modell x", "independent": True, "items": [
        {"fact_id": i["fact_id"], "fingerprint": i["fingerprint"], "verdict": (v := verdicts.get(i["fact_id"].replace("-", "_"), "ok")),
         **({"comment": "Fel paragraf."} if v != "ok" else {})} for i in items]}


def test_agent_review_remark_correction_and_new_review(pkg_dir):
    base = release_id(load_package(pkg_dir))
    assert queue(load_package(pkg_dir))["total"] == 6
    data = answer(pkg_dir, datum_paskdagen="wrong")
    assert import_round(load_package(pkg_dir), data, TODAY)["state"] == "new" and not (pkg_dir / "agent-reviews").exists()
    assert import_round(load_package(pkg_dir), data, TODAY, apply=True)["state"] == "written"
    pkg = load_package(pkg_dir)
    assert validate_package(pkg, TODAY).ok and release_id(pkg) != base
    assert import_round(pkg, data, TODAY, apply=True)["state"] == "already"
    q = queue(pkg)
    assert q["total"] == 0 and q["open_remarks"] == [FID]
    f = next(x for x in build_export(pkg, TODAY)["facts"] if x["id"] == FID)
    assert f["agent_review"]["state"] == "remark" and f["status"] == "agent_supported" and not f["review"]["human_approved"]
    edit(pkg_dir / "facts" / f"{FID}.md", "Påskdagen är", "Påskdagen infaller på")
    q = queue(load_package(pkg_dir))
    assert q["total"] == 1 and q["parts"][0][0]["earlier"] == {"verdict": "wrong", "comment": "Fel paragraf."}
    assert import_round(load_package(pkg_dir), data, TODAY)["stale"] == [FID]  # a verdict on the old version does not count
    import_round(load_package(pkg_dir), answer(pkg_dir), TODAY, apply=True)
    s = summary(load_package(pkg_dir))
    assert s["states"] == {"ok": 6, "remark": 0, "changed": 0, "never": 0}
    assert s["first_verdicts"] == {"ok": 5, "wrong": 1} and s["latest_verdicts"] == {"ok": 6}


def test_agent_review_must_be_independent_and_is_not_changed_afterwards(pkg_dir):
    data = answer(pkg_dir)
    with pytest.raises(AgentReviewError):
        import_round(load_package(pkg_dir), {**data, "independent": False}, TODAY)
    with pytest.raises(AgentReviewError):
        import_round(load_package(pkg_dir), {**data, "items": [{**data["items"][0], "verdict": "wrong"}]}, TODAY)  # no comment
    rep = import_round(load_package(pkg_dir), data, TODAY, apply=True)
    edit(pkg_dir / rep["file"], "modell x", "modell y")
    assert any("får inte ändras i efterhand" in e for e in validate_package(load_package(pkg_dir), TODAY).errors)


def test_agent_review_queue_is_split_without_losing_any(pkg_dir, tmp_path, capsys):
    s = pkg_dir / "sources.yaml"
    one = yaml.safe_load(s.read_text(encoding="utf-8"))[0]
    s.write_text(yaml.safe_dump([one, {**one, "id": "kalla-b"}], allow_unicode=True), encoding="utf-8")
    edit(pkg_dir / "facts" / f"{FID}.md", "source: sfs-1989-253", "source: kalla-b")
    q = queue(load_package(pkg_dir), parts=4)
    assert len(q["parts"]) == 2 and sorted(i["fact_id"] for p in q["parts"] for i in p) == sorted(load_package(pkg_dir).facts)
    assert main(["agent-review", "queue", "--parts", "2", "--out", str(tmp_path / "ut"), "-C", str(pkg_dir)]) == 0
    assert "Du har inte skrivit eller rättat någon av dem" in (tmp_path / "ut" / "granskning-del-1.md").read_text(encoding="utf-8")
    assert agent_review_state("x", "0" * 16, []) is None


# --- diff ---------------------------------------------------------------------------------------

def git(p: Path, *a: str) -> None:
    subprocess.run(["git", "-C", str(p), "-c", "user.name=t", "-c", "user.email=t@example.org", *a], check=True, capture_output=True)


def test_diff_against_a_tag_in_a_subfolder(tmp_path, capsys):
    p = tmp_path / "repo" / "paket"
    shutil.copytree(FIXTURE, p)
    git(tmp_path / "repo", "init", "-q")
    git(tmp_path / "repo", "add", "-A")
    git(tmp_path / "repo", "commit", "-qm", "x")
    git(tmp_path / "repo", "tag", "v1")
    edit(p / "facts" / f"{FID}.md", "Påskdagen är", "Påskdagen infaller på")
    edit(p / "facts" / "datum-midsommardagen.md", "topics: [datum]", "topics: [datum]\naliases: [midsommar]")  # not a change in the fact
    (p / "facts" / "helgdagar-aftnar.md").unlink()
    assert main(["diff", "v1", "--json", "-C", str(p)]) == 0
    d = json.loads(capsys.readouterr().out)
    assert d["changed"] == [{"id": FID, "changed": ["text"]}] and d["removed"] == ["helgdagar-aftnar"] and not d["new"]
    assert main(["diff", "v1", "--ids", "-C", str(p)]) == 0 and capsys.readouterr().out.strip() == FID
    assert main(["diff", "finns-inte", "-C", str(p)]) == 1
    assert main(["diff", "--json", "-C", str(p), "--", "--output=x"]) == 1


# --- merge --------------------------------------------------------------------------------------

def work_copy(src: Path, name: str, fid: str, source: str, url: str) -> Path:
    dst = src.parent / name
    shutil.copytree(src, dst)
    with (dst / "sources.yaml").open("a", encoding="utf-8") as f:
        f.write(f"# källa från {name}\n- id: {source}\n  publisher: U\n  title: T\n  url: {url}\n  kind: web_page\n  accessed_on: 2026-12-01\n  review_by: 2027-12-01\n")
    text = (dst / "facts" / f"{FID}.md").read_text(encoding="utf-8")
    (dst / "facts" / f"{fid}.md").write_text(text.replace(f"id: {FID}", f"id: {fid}").replace("source: sfs-1989-253", f"source: {source}"), encoding="utf-8")
    (dst / "snapshots" / f"{source}.txt").write_text("text", encoding="utf-8")
    return dst


def test_merge_two_copies_with_the_same_source_under_two_ids(pkg_dir, capsys):
    a = work_copy(pkg_dir, "a", "ny-a", "kalla-a", "https://www.example.org/x/")
    b = work_copy(pkg_dir, "b", "ny-b", "kalla-b", "http://example.org/x")
    before = (pkg_dir / "sources.yaml").read_text(encoding="utf-8")
    assert main(["merge", str(a), str(b), "-C", str(pkg_dir)]) == 0
    assert "Samma adress under två ID: kalla-b" in capsys.readouterr().out and not (pkg_dir / "facts" / "ny-a.md").exists()
    assert main(["merge", str(a), str(b), "--unify-sources", "--apply", "-C", str(pkg_dir)]) == 0
    pkg = load_package(pkg_dir)
    assert validate_package(pkg, TODAY).ok and {"ny-a", "ny-b"} <= set(pkg.facts) and [s["id"] for s in pkg.sources] == ["sfs-1989-253", "kalla-a"]
    assert pkg.facts["ny-b"].data["citations"][0]["source"] == "kalla-a"
    assert (pkg_dir / "sources.yaml").read_text(encoding="utf-8").startswith(before)  # what was there is untouched
    assert (pkg_dir / "snapshots" / "kalla-a.txt").exists() and not (pkg_dir / "snapshots" / "kalla-b.txt").exists()
    capsys.readouterr()
    assert main(["merge", str(a), "--json", "-C", str(pkg_dir)]) == 0 and not json.loads(capsys.readouterr().out)["added"]  # nothing twice


def test_merge_conflicts_stop_everything_and_base_tells_who_changed(pkg_dir, capsys):
    base, a, b = (pkg_dir.parent / n for n in ("base", "a", "b"))
    for d in (base, a, b):
        shutil.copytree(pkg_dir, d)
    edit(a / "facts" / f"{FID}.md", "Påskdagen är", "Påskdagen infaller på")
    work = work_copy(pkg_dir, "c", "ny-c", "kalla-c", "https://example.org/c")
    assert main(["merge", str(a), str(work), "--apply", "-C", str(pkg_dir)]) == 1  # without base: which one is right?
    assert "KROCK facts: datum-paskdagen" in capsys.readouterr().out and not (pkg_dir / "facts" / "ny-c.md").exists()
    assert main(["merge", str(a), "--base", str(base), "--apply", "-C", str(pkg_dir)]) == 0
    assert "infaller på" in load_package(pkg_dir).facts[FID].statement
    assert main(["merge", str(b), "--base", str(base), "--apply", "-C", str(pkg_dir)]) == 0  # b has not touched the fact
    assert "infaller på" in load_package(pkg_dir).facts[FID].statement
    edit(b / "facts" / f"{FID}.md", "Påskdagen är", "Påskdagen blir")
    assert main(["merge", str(b), "--base", str(base), "--apply", "-C", str(pkg_dir)]) == 1


def test_same_place():
    assert same_place("https://doi.org/10.1/AB") == same_place("http://dx.doi.org/10.1/ab")
    assert same_place("https://www.a.se/x/#y") == same_place("http://a.se/x") != same_place("https://a.se/X?y=1")


# --- test questions -----------------------------------------------------------------------------

CASES = [{"id": "q1", "question": "När är påskdagen?", "searches": ["påskdagen"], "facts": [FID], "must": ["datum"], "category": "fakta"},
         {"id": "q2", "question": "Är julafton helgdag?", "facts": ["helgdagar-aftnar"], "notes": ["oq-aftnar-avtal"], "category": "fakta"},
         {"id": "q3", "question": "Vad kostar en ombudsman?", "outside": True, "must_not": ["anger pris"], "category": "utanför"}]


def write_cases(p: Path, name: str, cases=CASES) -> Path:
    f = p / "tests" / name
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(yaml.safe_dump(cases, allow_unicode=True), encoding="utf-8")
    return f


def test_questions_run_and_a_locked_file_is_never_printed(pkg_dir, capsys):
    write_cases(pkg_dir, "fragor.yaml")
    assert main(["test", "run", "-C", str(pkg_dir)]) == 0
    assert "2 av 2 frågor" in capsys.readouterr().out
    locked = write_cases(pkg_dir, "jamforelse/j.yaml", [{**CASES[0], "facts": ["datum-midsommardagen"]}])
    assert main(["test", "lock", str(locked), "-C", str(pkg_dir)]) == 0 and main(["test", "lock", str(locked), "-C", str(pkg_dir)]) == 0
    assert main(["test", "run", "--file", str(locked), "--json", "-C", str(pkg_dir)]) == 1
    out = capsys.readouterr().out
    assert "q1" not in out and "midsommar" not in out and "påskdagen" not in out
    locked.write_text(locked.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    assert main(["test", "run", "-C", str(pkg_dir)]) == 1 and "har ändrats" in capsys.readouterr().err
    assert main(["test", "lock", str(locked), "-C", str(pkg_dir)]) == 1  # a lock is not renewed
    assert main(["test", "lock", str(pkg_dir / "tests" / "fragor.yaml"), "-C", str(pkg_dir)]) == 1


def test_questions_report_what_is_missing(pkg_dir, capsys):
    write_cases(pkg_dir, "fragor.yaml", [{**CASES[0], "facts": ["helgdagar-aftnar"]}, {**CASES[1], "facts": ["okand"]}])
    assert main(["test", "run", "--top", "1", "-C", str(pkg_dir)]) == 1
    out = capsys.readouterr().out
    assert "FEL q1: hittades inte: helgdagar-aftnar" in out and "FEL q2: okänt ID okand" in out


def test_blind_grading_hides_the_version_and_tally_finds_it_again(pkg_dir, tmp_path, capsys):
    write_cases(pkg_dir, "fragor.yaml")
    out = tmp_path / "ut"
    assert main(["test", "questions", "--out", str(out), "--parts", "2", "-C", str(pkg_dir)]) == 0
    assert "must" not in (out / "fragor-1.yaml").read_text(encoding="utf-8") and (out / "fragor-2.yaml").exists()
    for v, rid in (("a", "352613476071"), ("b", "84014aa256c7")):
        (tmp_path / f"{v}.md").write_text("".join(f"## {c['id']}\nSvar från {v}x. Utgåva {rid} med {len(v) * 247} uppgifter.\n\n" for c in CASES), encoding="utf-8")
    args = ["test", "blind", "--a", str(tmp_path / "a.md"), "--b", str(tmp_path / "b.md"), "--out", str(out), "--seed", "3", "-C", str(pkg_dir)]
    assert main(args) == 0
    text = (out / "bedomare" / "svar.md").read_text(encoding="utf-8")
    assert "352613476071" not in text and "84014aa256c7" not in text and "247" not in text and not (out / "bedomare" / "nyckel.json").exists()
    key = json.loads((out / "nyckel.json").read_text(encoding="utf-8"))
    grades = [{"id": i, "A": "ok" if k == "b" else "fail", "B": "ok" if k == "a" else "fail", "better": "A" if k == "b" else "B"} for i, k in key.items()]
    for n in (1, 2):
        (tmp_path / f"g{n}.yaml").write_text(yaml.safe_dump(grades), encoding="utf-8")
    capsys.readouterr()
    tally = ["test", "tally", "--key", str(out / "nyckel.json"), "--json", "-C", str(pkg_dir), "--grades"]
    assert main([*tally, str(tmp_path / "g1.yaml"), str(tmp_path / "g2.yaml")]) == 0
    t = json.loads(capsys.readouterr().out)
    assert t["graders"][0]["b"] == {"ok": 3, "partial": 0, "fail": 0} and t["graders"][1]["better"]["b"] == 3 and t["agreement"] == "6 av 6"
    assert t["categories"]["fakta"]["questions"] == 2 and t["categories"]["fakta"]["b"]["ok"] == 4
    (tmp_path / "g1.yaml").write_text(yaml.safe_dump(grades[:-1]), encoding="utf-8")
    assert main([*tally, str(tmp_path / "g1.yaml")]) == 1
    (tmp_path / "b.md").write_text("## q1\nx\n", encoding="utf-8")
    assert main(args) == 1


# --- fact types ---------------------------------------------------------------------------------

def test_fact_types_can_be_added_and_work(pkg_dir, capsys):
    assert main(["fact-types"]) == 0 and "synthesis: Samlad bild" in capsys.readouterr().out
    assert main(["fact-types", "nej"]) == 2
    assert main(["fact-types", "finding", "measure", "legal_rule", "synthesis", "--add", "-C", str(pkg_dir)]) == 0
    assert main(["fact-types", "finding", "--add", "-C", str(pkg_dir)]) == 0 and "Fanns redan: finding" in capsys.readouterr().out
    pkg = load_package(pkg_dir)
    assert validate_package(pkg, TODAY).ok and pkg.manifest["fact_types"]["synthesis"]["fact_refs"] == ["known[].facts[]"]
    value = {"claim_kind": "causal_effect", "design": "cross_sectional", "certainty": "not_graded", "certainty_basis": "none", "population": "p", "outcome": "o", "read_basis": "abstract"}
    f = pkg_dir / "facts" / f"{FID}.md"
    text = f.read_text(encoding="utf-8")
    kind = load_package(pkg_dir).facts[FID].data["type"]
    head = yaml.safe_load(text.split("---\n")[1])
    f.write_text("---\n" + yaml.safe_dump({**head, "type": "finding", "value": value}, allow_unicode=True) + "---\n" + text.split("---\n", 2)[2], encoding="utf-8")
    assert kind != "finding" and any("value: design" in e for e in validate_package(load_package(pkg_dir), TODAY).errors)


# --- fetching -----------------------------------------------------------------------------------

JATS = """<?xml version="1.0"?><pmc-articleset><article><front><journal-meta><journal-title>J</journal-title></journal-meta><article-meta>
<article-id pub-id-type="doi">10.1234/Abc</article-id><title-group><article-title>Titel</article-title></title-group><volume>33</volume>
<abstract><p>Kort.</p></abstract></article-meta></front><body><sec><title>Results</title><p>Text med <italic>kursiv</italic> text.</p>
<table-wrap><label>Table 1</label><caption><p>Antal</p></caption><table><thead><tr><th rowspan="2">Grupp</th><th colspan="2">Dagar</th></tr>
<tr><th>Före</th><th>Efter</th></tr></thead><tbody><tr><td>K</td><td>10</td><td>8</td></tr></tbody></table></table-wrap></sec></body>
<back><ref-list><ref><article-title>Annan</article-title></ref></ref-list></back></article></pmc-articleset>"""


def test_article_xml_keeps_its_tables():
    text, full = jats_to_text(JATS)
    assert full and "Text med kursiv text." in text and "Annan" not in text and "33" not in text
    assert "Grupp | Dagar | \n | Före | Efter\nK | 10 | 8" in text
    assert jats_to_text(JATS.split("<body>")[0] + "</article></pmc-articleset>")[1] is False


def test_doi_must_be_the_articles_own(pkg_dir, monkeypatch):
    pages = {"esearch": (b'{"esearchresult": {"idlist": ["1"]}}', "application/json", "utf-8"), "efetch": (JATS.encode(), "text/xml", "utf-8")}
    monkeypatch.setattr(snapshot, "_download", lambda url: next(v for k, v in pages.items() if k in url))
    res = take_snapshot(pkg_dir, "artikel", doi="https://doi.org/10.1234/abc")
    assert res["content_type"] == "jats" and "K | 10 | 8" in (pkg_dir / res["snapshot"]).read_text(encoding="utf-8")
    for bad in ("10.1234/annan", "inte-en-doi"):
        with pytest.raises(SnapshotError):
            take_snapshot(pkg_dir, "artikel-2", doi=bad)
    assert not (pkg_dir / "snapshots" / "artikel-2.txt").exists()


def test_robot_pages_are_refused_and_short_pages_warned_about(pkg_dir, monkeypatch, capsys):
    page = ["Cookies must be enabled\nEnable cookies and reload this page to continue."]
    monkeypatch.setattr(snapshot, "fetch", lambda url: (page[0], "html"))
    args = ["snapshot", "ny", "--url", "https://example.org", "-C", str(pkg_dir)]
    assert main(args) == 1 and "--accept-short" in capsys.readouterr().err and not (pkg_dir / "snapshots" / "ny.txt").exists()
    assert main([*args, "--accept-short"]) == 0
    page[0] = "Kort men riktig text."
    assert main([*args, "--force"]) == 0 and "varning: texten är bara" in capsys.readouterr().out
    assert looks_blocked("En rapport om captcha. " + "Löptext. " * 600, "html") is None and looks_blocked("captcha", "text") is None


def test_snapshot_url_is_used_before_url(pkg_dir, monkeypatch):
    edit(pkg_dir / "sources.yaml", "  publisher:", "  snapshot_url: https://example.org/text\n  publisher:")
    seen = []
    monkeypatch.setattr(snapshot, "fetch", lambda url: (seen.append(url), ("text " * 200, "html"))[1])
    take_snapshot(pkg_dir, "sfs-1989-253", force=True)
    assert seen == ["https://example.org/text"] and validate_package(load_package(pkg_dir), TODAY).ok


def test_table_cells_are_kept_apart_without_changing_the_hash():
    text = html_to_text("<table><tr><td> a </td><td>b&nbsp;c</td></tr></table><p>x</p>")
    assert "a\tb c" in text and content_hash(text) == content_hash("a b c\n\nx\n")


def test_missing_pypdf_says_what_to_do(monkeypatch):
    monkeypatch.setitem(sys.modules, "pypdf", None)
    with pytest.raises(SnapshotError, match="install.sh"):
        snapshot.pdf_to_text(b"%PDF-1.4")
    monkeypatch.undo()
    with pytest.raises(SnapshotError, match="--file"):
        snapshot.pdf_to_text(b"%PDF-1.4 trasig")


def test_parallel_snapshots_all_reach_the_log(pkg_dir):
    for i in range(6):
        (pkg_dir.parent / f"{i}.txt").write_text(f"text {i}", encoding="utf-8")
    procs = [subprocess.Popen([sys.executable, "-m", "kpkit", "snapshot", f"k-{i}", "--file", str(pkg_dir.parent / f"{i}.txt"), "-C", str(pkg_dir)],
                              stdout=subprocess.DEVNULL) for i in range(6)]
    assert [p.wait(60) for p in procs] == [0] * 6
    assert {f"k-{i}" for i in range(6)} <= set(snapshot.read_log(pkg_dir)) and not list((pkg_dir / "snapshots").glob("*.lock"))


# --- places -------------------------------------------------------------------------------------

def test_quotes_are_checked_against_page_and_provision(pkg_dir, capsys):
    pages = "[sida 1]\nförsta sidan\n\n[sida 2]\nandra sidan som går\n\n[sida 3]\nvidare hit\n"
    at = lambda q, v, t=pages, k="page": check_place(q, {"kind": k, "value": v}, t)  # noqa: E731
    assert at("andra sidan", "2") == at("sidan som går vidare", "s. 2") == at("andra", "1–2") == {"place": "ok"}
    assert at("första", "3") == {"place": "elsewhere", "found_at": "sida 1"} and at("första", "x") is None and at("x", "1", "utan sidor") is None
    law = "1 kap. Inledning\n1 § Lagen gäller\n2 § mottagandelagen gäller inte.\n2 § Andra regeln.\n2 kap. Mer\n1 § Tredje regeln.\n2 § Fjärde regeln.\n"
    prov = lambda q, v: at(q, v, law, "provision")  # noqa: E731
    assert prov("Andra regeln", "1 kap. 2 § första stycket") == prov("mottagandelagen gäller inte", "1 §") == {"place": "ok"}
    assert prov("Fjärde regeln", "1 kap. 2 §") == {"place": "elsewhere", "found_at": "2 kap. 2 §"} and prov("Andra", "1–2 §§") is None
    assert verify_quotes(load_package(pkg_dir))["misplaced"] == []
    f = pkg_dir / "facts" / "datum-paskdagen.md"
    edit(f, "2 §", "99 §")
    assert main(["verify-quotes", "-C", str(pkg_dir)]) == 0 and "står inte på provision 99 § utan på 2 §" in capsys.readouterr().out
    assert main(["verify-quotes", "--strict-places", "-C", str(pkg_dir)]) == 1
