"""Progress, deliveries built from one release, their checks, publication records and MCP over HTTP."""

from __future__ import annotations

import json
import shutil
import zipfile
from pathlib import Path

import pytest
import yaml

from kpkit.cli import main
from kpkit.distribute import check_delivery, list_deliveries, read_publications
from kpkit.loader import load_package
from kpkit.progress import progress

FIXTURE = Path(__file__).parent / "fixtures" / "helgdagar"
TODAY = "2026-12-07"


@pytest.fixture
def pkg_dir(tmp_path: Path) -> Path:
    dst = tmp_path / "pkg"
    shutil.copytree(FIXTURE, dst)
    return dst


def steps(p: Path) -> dict[str, str]:
    import datetime as dt
    return {s["id"]: s["state"] for s in progress(load_package(p), dt.date.fromisoformat(TODAY))["steps"]}


def delivery(p: Path, fmt: str) -> Path:
    (d,) = [Path(x["dir"]) for x in list_deliveries(p) if x["format"] == fmt]
    return d


def test_progress_follows_the_package(pkg_dir, capsys):
    s = steps(pkg_dir)
    assert s["skapat"] == s["underlag"] == s["fragor"] == s["citat"] == "klart"
    assert s["utgava"] == s["leverans"] == s["granskning"] == "kvar" and s["publicerad"] == "valfritt"
    assert main(["progress", "-C", str(pkg_dir), "--today", TODAY]) == 0
    assert "Nästa steg: Låt skillen skriva README-avsnittet och ämnesskillen" in capsys.readouterr().out
    main(["build", "-C", str(pkg_dir), "--today", TODAY])
    assert steps(pkg_dir)["utgava"] == "klart"
    (pkg_dir / "facts" / "datum-paskdagen.md").write_text(
        (pkg_dir / "facts" / "datum-paskdagen.md").read_text(encoding="utf-8").replace("Påskdagen är", "Påskdagen infaller"), encoding="utf-8")
    assert steps(pkg_dir)["utgava"] == "kvar"  # the export no longer matches the package


def test_progress_sees_a_review_file_that_is_not_imported(pkg_dir, capsys):
    main(["build", "-C", str(pkg_dir), "--today", TODAY])
    ex = json.loads((pkg_dir / "dist" / "knowledge-export.json").read_text(encoding="utf-8"))
    f = ex["facts"][0]
    (pkg_dir / "granskning-test.json").write_text(json.dumps({
        "format": "knowledge-review-export", "format_version": "1.0", "package_id": ex["package"]["id"],
        "release_id": ex["release_id"], "reviewer": "Sakkunnig", "exported_at": "2026-12-07T10:00:00Z",
        "items": [{"fact_id": f["id"], "fingerprint": f["fingerprint"], "verdict": "correct",
                   "reviewed_at": "2026-12-07T09:00:00Z"}]}), encoding="utf-8")
    main(["progress", "-C", str(pkg_dir), "--today", TODAY])
    out = capsys.readouterr().out
    assert "granskning-test.json har 1 granskningar som inte är införda" in out and "kp review import" in out


def test_copilot_zip(pkg_dir):
    assert main(["package", "copilot", "-C", str(pkg_dir), "--today", TODAY]) == 0
    d = delivery(pkg_dir, "copilot")
    rec = json.loads((d / "leverans.json").read_text(encoding="utf-8"))
    rid = json.loads((pkg_dir / "dist" / "knowledge-export.json").read_text(encoding="utf-8"))["release_id"]
    assert rec["release"]["release_id"] == rid and rec["release"]["review"]["level"] == "unreviewed"
    with zipfile.ZipFile(d / rec["artifact"]) as z:
        names = set(z.namelist())
        assert {"SKILL.md", "references/kunskap.md", "references/knowledge-export.json"} <= names
        assert z.read("references/knowledge-export.json") == (pkg_dir / "dist" / "knowledge-export.json").read_bytes()
        assert f"Utgåva {rid}" in z.read("SKILL.md").decode()
    assert steps(pkg_dir)["leverans"] == "klart"


def test_a_changed_delivery_fails_its_check(pkg_dir):
    main(["package", "copilot", "-C", str(pkg_dir), "--today", TODAY])
    d = delivery(pkg_dir, "copilot")
    zpath = next(d.glob("*.zip"))
    with zipfile.ZipFile(zpath, "a") as z:
        z.writestr("references/extra.exe", b"x")
    res = check_delivery(d)
    failed = {c["check"] for c in res["checks"] if not c["ok"] and c["level"] == "error"}
    assert not res["ok"] and "Filerna är oförändrade sedan leveransen byggdes" in failed
    assert "Bara filtyper som Copilot läser (.md, .json)" in failed
    assert main(["check-delivery", str(d)]) == 1


def test_a_package_that_does_not_validate_gives_no_delivery(pkg_dir):
    (pkg_dir / "sources.yaml").write_text("[]\n", encoding="utf-8")
    assert main(["package", "copilot", "-C", str(pkg_dir), "--today", TODAY]) == 1
    assert not (pkg_dir / "dist" / "leveranser").exists()


def test_require_reviewed(pkg_dir):
    assert main(["package", "copilot", "-C", str(pkg_dir), "--today", TODAY, "--require-reviewed"]) == 1


def test_publication_is_recorded_once_and_only_for_a_checked_delivery(pkg_dir):
    main(["package", "copilot", "-C", str(pkg_dir), "--today", TODAY])
    d = delivery(pkg_dir, "copilot")
    args = ["record-publication", str(d), "-C", str(pkg_dir), "--today", TODAY, "--where", "Copilot, testgruppen"]
    assert main(args) == 0 and main(args) == 0
    pubs = read_publications(pkg_dir)
    assert len(pubs) == 1 and pubs[0]["format"] == "copilot" and pubs[0]["review_level"] == "unreviewed"
    assert steps(pkg_dir)["publicerad"] == "klart"
    (d / "kontroll.json").write_text(json.dumps({"ok": False}), encoding="utf-8")
    assert main([*args[:-1], "Någon annanstans"]) == 1


def test_manifest_distribution_block_is_used(pkg_dir):
    m = pkg_dir / "knowledge-package.yaml"
    data = yaml.safe_load(m.read_text(encoding="utf-8"))
    data["distribution"] = {"publisher": "Exempelkommunen", "when_to_use": "röda dagar, helgdagar", "license": "CC-BY-4.0"}
    m.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    assert main(["package", "claude-plugin", "-C", str(pkg_dir), "--today", TODAY, "--no-run"]) == 0
    d = delivery(pkg_dir, "claude-plugin")
    plugin = json.loads((d / "marketplace" / "plugins" / "allmanna-helgdagar" / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    assert plugin["author"] == {"name": "Exempelkommunen"} and plugin["license"] == "CC-BY-4.0"
    skill = (d / "marketplace" / "plugins" / "allmanna-helgdagar" / "skills" / "allmanna-helgdagar" / "SKILL.md").read_text(encoding="utf-8")
    assert 'when_to_use: "röda dagar, helgdagar"' in skill


def test_plugin_with_remote_mcp_points_at_the_service(pkg_dir):
    assert main(["package", "claude-plugin", "-C", str(pkg_dir), "--today", TODAY, "--mcp-url", "https://mcp.example.org/allmanna-helgdagar/mcp",
                 "--token-env", "KP_MCP_TOKEN"]) == 0
    mcp = json.loads((delivery(pkg_dir, "claude-plugin") / "marketplace" / "plugins" / "allmanna-helgdagar" / ".mcp.json").read_text(encoding="utf-8"))
    assert mcp["mcpServers"]["kp-allmanna-helgdagar"] == {"type": "http", "url": "https://mcp.example.org/allmanna-helgdagar/mcp",
                                                          "headers": {"Authorization": "Bearer ${KP_MCP_TOKEN}"}}


def test_public_remote_has_no_credentials_and_no_local_path():
    from kpkit.distribute import public_remote
    assert public_remote("https://user:ghp_secret@github.com/org/repo.git") == "https://github.com/org/repo.git"
    assert public_remote("https://github.com/org/repo") == "https://github.com/org/repo"
    assert public_remote("ssh://git@example.org:22/org/repo.git") == "ssh://example.org:22/org/repo.git"
    assert public_remote("git@github.com:org/repo.git") == "git@github.com:org/repo.git"
    assert public_remote("anna@server.example.org:repo.git") is None  # the builder's own user name
    for local in ("C:/Users/anna/repo", "C:\\Users\\anna\\repo", "/home/anna/repo", "../repo", "file:///home/anna/repo"):
        assert public_remote(local) is None, local


def git_repo(p: Path, remote: str) -> None:
    import subprocess
    def git(*a: str) -> None:
        subprocess.run(["git", "-C", str(p), "-c", "user.name=t", "-c", "user.email=t@example.org",
                        "-c", "commit.gpgsign=false", *a], check=True, capture_output=True)
    git("init", "-q")
    git("add", "-A")
    git("commit", "-q", "-m", "x")
    git("remote", "add", "origin", remote)


def test_release_json_names_the_commit_but_no_local_path(pkg_dir):
    git_repo(pkg_dir, "https://kp:token123@github.com/org/paket.git")
    assert main(["package", "claude-plugin", "-C", str(pkg_dir), "--today", TODAY, "--no-run"]) == 0
    d = delivery(pkg_dir, "claude-plugin")
    rel = json.loads((d / "marketplace" / "plugins" / "allmanna-helgdagar" / "data" / "release.json").read_text(encoding="utf-8"))
    assert set(rel["git"]) == {"commit", "uncommitted_changes", "remote"}
    assert rel["git"]["remote"] == "https://github.com/org/paket.git"
    readme = (d / "marketplace" / "README.md").read_text(encoding="utf-8")
    assert "claude plugin marketplace add ./marketplace" in readme
    for text in (json.dumps(rel), readme):
        assert str(pkg_dir) not in text and pkg_dir.as_posix() not in text
    res = json.loads((d / "kontroll.json").read_text(encoding="utf-8"))
    (paths,) = [c for c in res["checks"] if c["check"].startswith("Leveransen innehåller inga sökvägar")]
    assert paths["ok"]


def test_a_local_path_in_a_delivery_fails_its_check(pkg_dir):
    for fmt in ("copilot", "claude-plugin"):
        assert main(["package", fmt, "-C", str(pkg_dir), "--today", TODAY, "--no-run"]) == 0
    plugin = delivery(pkg_dir, "claude-plugin")
    (plugin / "marketplace" / "anteckning.md").write_text(f"Byggd i {pkg_dir}\n", encoding="utf-8")
    copilot = delivery(pkg_dir, "copilot")
    zpath = next(copilot.glob("*.zip"))
    with zipfile.ZipFile(zpath, "a") as z:
        z.writestr("references/anteckning.md", f"Byggd i {Path.home().as_posix()}/kp".encode())
    for d, name in ((plugin, "anteckning.md"), (copilot, "references/anteckning.md")):
        res = check_delivery(d, run=False)
        (paths,) = [c for c in res["checks"] if c["check"].startswith("Leveransen innehåller inga sökvägar")]
        assert not paths["ok"] and name in paths["detail"]


def test_a_docker_that_does_not_start_containers_fails_the_check_in_time(tmp_path, monkeypatch):
    import subprocess

    from kpkit import distribute
    calls = []

    def fake_run(cmd, **kw):
        calls.append((cmd[1], kw.get("timeout")))
        if cmd[1] == "run":
            raise subprocess.TimeoutExpired(cmd, kw["timeout"])
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(distribute.shutil, "which", lambda exe: "docker")
    monkeypatch.setattr(distribute.subprocess, "run", fake_run)
    c = distribute.Checks()
    distribute._check_docker(tmp_path, "paket", "abc123", "token", c)
    by_name = {i["check"]: i for i in c.items}
    assert not by_name["Containern startar"]["ok"] and "svarade inte inom" in by_name["Containern startar"]["detail"]
    assert [name for name, _ in calls] == ["build", "run", "rm"]  # the container is removed although run never returned
    assert all(t for _, t in calls)  # every docker command has a time limit


def test_a_copilot_description_that_had_to_be_cut_fails_the_check(pkg_dir):
    from kpkit.loader import parse_frontmatter
    from kpkit.topic_skill import size
    assert main(["package", "copilot", "-C", str(pkg_dir), "--today", TODAY]) == 0
    res = json.loads((delivery(pkg_dir, "copilot") / "kontroll.json").read_text(encoding="utf-8"))
    (whole,) = [c for c in res["checks"] if c["check"] == "Beskrivningen får plats utan att kortas"]
    assert whole["ok"] and whole["detail"] == ""  # no explanation when the check passes
    m = pkg_dir / "knowledge-package.yaml"
    data = yaml.safe_load(m.read_text(encoding="utf-8"))
    data["search_aliases"] = [[f"söndagsöverenskommelse{i}", f"helgdagsersättningsnivå{i}"] for i in range(40)]
    m.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    shutil.rmtree(pkg_dir / "dist" / "leveranser")  # one delivery at a time, for delivery()
    assert main(["package", "copilot", "-C", str(pkg_dir), "--today", TODAY]) == 1
    d = delivery(pkg_dir, "copilot")
    with zipfile.ZipFile(next(d.glob("*.zip"))) as z:
        desc = parse_frontmatter(z.read("SKILL.md").decode("utf-8"), "SKILL.md")[0]["description"]
    assert size(desc) <= 1024 and desc.endswith("…") and desc[-2].isdigit()  # whole words only, then the mark
    res = json.loads((d / "kontroll.json").read_text(encoding="utf-8"))
    (short,) = [c for c in res["checks"] if c["check"] == "Beskrivningen får plats utan att kortas"]
    assert not short["ok"] and short["level"] == "error" and "distribution.description" in short["detail"]
    data["distribution"] = {"description": "Allmänna helgdagar.", "when_to_use": "helgdagar, röda dagar"}
    m.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    assert main(["package", "copilot", "-C", str(pkg_dir), "--today", TODAY]) == 0
    # the package's own text may end with "…": only a cut made by kp fails the check
    data["distribution"] = {"description": "Allmänna helgdagar.", "when_to_use": "helgdagar, röda dagar, klämdagar …"}
    m.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    assert main(["package", "copilot", "-C", str(pkg_dir), "--today", TODAY]) == 0


mcp = pytest.importorskip("mcp")


def test_plugin_starts_its_own_mcp_server(pkg_dir):
    if not shutil.which("kp"):
        pytest.skip("kp finns inte i PATH")
    assert main(["package", "claude-plugin", "-C", str(pkg_dir), "--today", TODAY, "--runner", "kp"]) == 0
    res = json.loads((delivery(pkg_dir, "claude-plugin") / "kontroll.json").read_text(encoding="utf-8"))
    (started,) = [c for c in res["checks"] if c["check"].startswith("MCP-servern startar")]
    assert started["ok"] and res["release_id"] in started["detail"]


def test_remote_kit_serves_mcp_over_http_with_a_token(pkg_dir):
    assert main(["package", "remote-mcp", "-C", str(pkg_dir), "--today", TODAY, "--url", "https://mcp.example.org"]) == 0
    d = delivery(pkg_dir, "remote-mcp")
    res = json.loads((d / "kontroll.json").read_text(encoding="utf-8"))
    names = {c["check"]: c["ok"] for c in res["checks"]}
    assert names["Lokalt (kp mcp-http): anrop utan token avvisas (401)"]
    assert names["Lokalt (kp mcp-http): MCP över HTTP svarar med utgåvans ID"]
    conn = json.loads((d / "kit" / "connect" / "claude-code.mcp.json").read_text(encoding="utf-8"))
    assert conn["mcpServers"]["kp-allmanna-helgdagar"]["url"] == "https://mcp.example.org/allmanna-helgdagar/mcp"
    assert "kp\", \"mcp-http\"" in (d / "kit" / "Dockerfile").read_text(encoding="utf-8")


def test_kp_mcp_runs_from_an_export_alone(pkg_dir, tmp_path):
    import asyncio

    from kpkit.mcp_setup import _check
    main(["build", "-C", str(pkg_dir), "--today", TODAY])
    alone = tmp_path / "alone" / "knowledge-export.json"
    alone.parent.mkdir()
    shutil.copyfile(pkg_dir / "dist" / "knowledge-export.json", alone)
    import sys
    entry = {"command": sys.executable, "args": ["-m", "kpkit", "mcp", "--export", "${DATA}/knowledge-export.json"]}
    res = asyncio.run(_check(entry, tmp_path, None, "påskdagen", {"DATA": str(alone.parent)}))
    assert res["search"]["first"][0] == "datum-paskdagen"


def test_one_service_serves_several_packages(pkg_dir, tmp_path):
    import socket
    import subprocess
    import sys
    import time
    import urllib.request

    from kpkit.mcp_setup import check_http
    main(["build", "-C", str(pkg_dir), "--today", TODAY])
    other = tmp_path / "other"
    shutil.copytree(pkg_dir, other)
    m = other / "knowledge-package.yaml"
    m.write_text(m.read_text(encoding="utf-8").replace("id: allmanna-helgdagar", "id: andra-paketet", 1), encoding="utf-8")
    main(["build", "-C", str(other), "--today", TODAY])
    data = tmp_path / "data"
    for p in (pkg_dir, other):
        pid = yaml.safe_load((p / "knowledge-package.yaml").read_text(encoding="utf-8"))["id"]
        (data / pid).mkdir(parents=True)
        shutil.copyfile(p / "dist" / "knowledge-export.json", data / pid / "knowledge-export.json")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    proc = subprocess.Popen([sys.executable, "-m", "kpkit", "mcp-http", "--export-dir", str(data), "--port", str(port)],
                            stderr=subprocess.DEVNULL)
    try:
        for _ in range(60):
            try:
                health = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=2).read())
                break
            except OSError:
                time.sleep(0.3)
        assert {p["id"] for p in health["packages"]} == {"allmanna-helgdagar", "andra-paketet"}
        assert check_http(f"http://127.0.0.1:{port}/andra-paketet/mcp", None, query="påskdagen")["server"]["name"] == "kp-andra-paketet"
    finally:
        proc.terminate()
        proc.wait(10)


def test_snapshot_turns_html_into_text_and_records_hashes(pkg_dir, monkeypatch, capsys):
    from kpkit import snapshot
    from kpkit.snapshot import html_to_text
    html = "<html><head><style>x{}</style><script>bad()</script></head><body><nav>Meny</nav><h1>Lag</h1>" \
           "<p>Med allmän helgdag avses i lag eller annan författning&nbsp;söndag.</p><ul><li>ett</li><li>två</li></ul></body></html>"
    text = html_to_text(html)
    assert "bad()" not in text and "x{}" not in text and "Med allmän helgdag avses i lag eller annan författning söndag." in text
    assert "ett\n" in text and text.endswith("\n")
    monkeypatch.setattr(snapshot, "fetch", lambda url: (text, "html"))
    shutil.rmtree(pkg_dir / "snapshots")
    s = pkg_dir / "sources.yaml"
    s.write_text("".join(ln for ln in s.read_text(encoding="utf-8").splitlines(True) if "content_hash" not in ln), encoding="utf-8")
    assert main(["snapshot", "sfs-1989-253", "-C", str(pkg_dir)]) == 0
    assert (pkg_dir / "snapshots" / "sfs-1989-253.txt").read_text(encoding="utf-8") == text
    assert main(["snapshot", "sfs-1989-253", "-C", str(pkg_dir)]) == 0 and "oförändrad" in capsys.readouterr().out
    main(["verify-quotes", "-C", str(pkg_dir), "--record-hashes"])
    entry = yaml.safe_load(s.read_text(encoding="utf-8"))[0]
    assert entry["content_hash"].startswith("sha256:")
    assert main(["validate", "-C", str(pkg_dir), "--today", TODAY]) == 0
    assert main(["snapshot", "Fel_ID", "-C", str(pkg_dir), "--url", "https://example.org"]) == 1


def test_progress_needs_hashes_readme_and_topic_skill(pkg_dir):
    s = pkg_dir / "sources.yaml"
    s.write_text("".join(ln for ln in s.read_text(encoding="utf-8").splitlines(True) if "content_hash" not in ln), encoding="utf-8")
    st = steps(pkg_dir)
    assert st["citat"] == "delvis" and st["beskrivning"] in ("kvar", "delvis")
    (pkg_dir / "README.md").write_text("# Paket\n\nOm paketet: helgdagar.\n", encoding="utf-8")
    skill = pkg_dir / ".claude" / "skills" / "allmanna-helgdagar" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("x", encoding="utf-8")
    assert steps(pkg_dir)["beskrivning"] == "klart"


def test_a_snapshot_not_fetched_by_kp_is_flagged(pkg_dir):
    from kpkit.quotes import verify_quotes
    assert verify_quotes(load_package(pkg_dir))["not_fetched"] == []
    snap = pkg_dir / "snapshots" / "sfs-1989-253.txt"
    snap.write_text("# Utdrag\n" + snap.read_text(encoding="utf-8"), encoding="utf-8")  # e.g. written by hand
    assert verify_quotes(load_package(pkg_dir))["not_fetched"] == ["sfs-1989-253"]
    assert steps(pkg_dir)["citat"] != "klart"  # also changed since content_hash was recorded


def test_kp_connect_updates_an_unedited_section_and_keeps_an_edited_one(pkg_dir):
    from kpkit.scaffold import MCP_SECTION, MCP_SECTION_PREVIOUS, connect_mcp
    readme = pkg_dir / "README.md"
    name = "kp-allmanna-helgdagar"
    old = MCP_SECTION_PREVIOUS[0].format(name=name).strip()
    # as engine 0.1.1 wrote it: no hash in the marker
    readme.write_text(f"# Paket\n\n<!-- kp:mcp -->\n{old}\n<!-- /kp:mcp -->\n\nSlut.\n", encoding="utf-8")
    assert connect_mcp(pkg_dir, name)["readme"] == "updated"
    text = readme.read_text(encoding="utf-8")
    assert MCP_SECTION.format(name=name).strip() in text and old not in text and text.endswith("Slut.\n")
    assert "<!-- kp:mcp sha256=" in text and text.count("<!-- kp:mcp") == 1
    assert connect_mcp(pkg_dir, name)["readme"] == "unchanged"
    readme.write_text(text.replace("## MCP-server", "## MCP-server\n\nVår egen anteckning."), encoding="utf-8")
    assert connect_mcp(pkg_dir, name)["readme"] == "edited"
    assert "Vår egen anteckning." in readme.read_text(encoding="utf-8")


def test_progress_sees_the_review_web_section_with_a_hash(pkg_dir):
    from kpkit.scaffold import connect_review_web
    connect_review_web(pkg_dir)
    assert steps(pkg_dir)["granskningswebb"] == "klart"


def test_a_question_whose_answer_is_the_open_questions(pkg_dir, capsys):
    from kpkit.rules import question_state
    q = {"linked": True, "answered_by": [], "open": ["oq-a"]}
    assert question_state(q, {"oq-a": "open"}) == "partly"
    assert question_state({**q, "open_as_answer": True}, {"oq-a": "open"}) == "answered"
    assert question_state({**q, "open_as_answer": True, "open": []}, {}) == "unanswered"
    assert question_state({**q, "answered_by": ["f"]}, {"oq-a": "answered"}) == "answered"
    m = pkg_dir / "knowledge-package.yaml"
    data = yaml.safe_load(m.read_text(encoding="utf-8"))
    oq = yaml.safe_load((pkg_dir / "notes" / "open-questions.yaml").read_text(encoding="utf-8"))
    assert oq, "the fixture has an open question"
    data["coverage"]["questions"].append({"id": "ta-reda-pa", "text": "Vad behöver man ta reda på?",
                                          "open": [oq[0]["id"]], "open_as_answer": True})
    m.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    assert main(["validate", "-C", str(pkg_dir), "--today", TODAY]) == 0
    main(["status", "-C", str(pkg_dir), "--today", TODAY])
    assert "ta-reda-pa] Vad behöver man ta reda på? – besvarad (svaret är de öppna frågorna)" in capsys.readouterr().out
    main(["build", "-C", str(pkg_dir), "--today", TODAY])
    export = json.loads((pkg_dir / "dist" / "knowledge-export.json").read_text(encoding="utf-8"))
    q = next(q for q in export["questions"] if q["id"] == "ta-reda-pa")
    assert q["state"] == "answered" and q["open_as_answer"] is True


def test_package_guidance_reaches_topic_skill_and_every_delivery(pkg_dir, capsys):
    from kpkit.topic_skill import GUIDANCE_FILE, GUIDANCE_HEADING
    rule = "Räkna aldrig om helgdagar mellan kalendrar."
    (pkg_dir / GUIDANCE_FILE).write_text(f"- {rule}\n", encoding="utf-8")
    assert main(["topic-skill", "-C", str(pkg_dir)]) == 0
    out = capsys.readouterr().out
    assert GUIDANCE_HEADING in out and rule in out
    for fmt in ("copilot", "claude-plugin", "remote-mcp"):  # the skill text is what is tested, not the server
        assert main(["package", fmt, "-C", str(pkg_dir), "--today", TODAY, *(["--no-run"] if fmt != "copilot" else [])]) == 0
    with zipfile.ZipFile(next(delivery(pkg_dir, "copilot").glob("*.zip"))) as z:
        assert rule in z.read("SKILL.md").decode()
    for fmt, pattern in (("claude-plugin", "marketplace/plugins/*/skills/*/SKILL.md"), ("remote-mcp", "**/connect/skills/*/SKILL.md")):
        (skill,) = delivery(pkg_dir, fmt).glob(pattern)
        assert rule in skill.read_text(encoding="utf-8")
