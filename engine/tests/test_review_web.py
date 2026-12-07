"""The review web app in a real (headless) browser, together with `kp review import` and `kp build`.

Needs Playwright: `uv run --group browser pytest`. Skipped otherwise.
"""

from __future__ import annotations

import json
import shutil
import threading
from pathlib import Path

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from kpkit.cli import main  # noqa: E402
from kpkit.review_web_server import make_server, write_site  # noqa: E402

FIXTURE = Path(__file__).parent / "fixtures" / "helgdagar"
DAY = "2026-12-06"


def build(pkg: Path) -> dict:
    assert main(["build", "-C", str(pkg), "--today", DAY]) == 0
    return json.loads((pkg / "dist" / "knowledge-export.json").read_text(encoding="utf-8"))


@pytest.fixture
def site(tmp_path):
    pkg = tmp_path / "pkg"
    shutil.copytree(FIXTURE, pkg)
    f = pkg / "facts" / "helgdagar-vilka.md"
    f.write_text(f.read_text(encoding="utf-8") + "\n<img src=x onerror=\"document.body.dataset.xss=1\"> <b>fet</b>\n", encoding="utf-8")
    build(pkg)
    httpd = make_server(pkg / "dist" / "knowledge-export.json", port=0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield pkg, f"http://127.0.0.1:{httpd.server_port}/?idag={DAY}"
    httpd.shutdown()
    httpd.server_close()


@pytest.fixture
def page():
    with sync_api.sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(accept_downloads=True)
        pg = ctx.new_page()
        errors: list[str] = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.errors = errors
        yield pg
        browser.close()


def open_fact(page, url, fid):
    page.goto(f"{url}#uppgift/{fid}")
    page.wait_for_selector("#detail h2")


def test_review_cycle_in_browser(site, page, tmp_path):
    pkg, url = site
    export = json.loads((pkg / "dist" / "knowledge-export.json").read_text(encoding="utf-8"))

    # Same fact, source and release id as the export (and so as the MCP server reading it).
    open_fact(page, url, "datum-paskdagen")
    assert page.inner_text("#release") == export["release_id"]
    assert page.inner_text("#today") == DAY
    detail = page.inner_text("#detail")
    assert "datum-paskdagen" in detail and "sfs-1989-253 · bestämmelse 2 §" in detail and "Sveriges riksdag" in detail
    assert "Ingen mänsklig granskning ännu." in detail

    # Content is shown as text, never run as HTML.
    open_fact(page, url, "helgdagar-vilka")
    assert "<b>fet</b>" in page.inner_text(".statement")
    assert page.query_selector(".statement b") is None and page.evaluate("document.body.dataset.xss") is None

    # Filters.
    page.select_option("#topic", "datum")
    assert page.inner_text("#count").startswith("4 av 6")
    page.select_option("#topic", "")
    page.select_option("#status", "agent_partially_supported")
    assert page.inner_text("#count").startswith("1 av 6")
    page.select_option("#status", "")
    page.fill("#q", "fullmåne")
    assert page.inner_text("#count").startswith("1 av 6")
    page.fill("#q", "")

    # Mark: one Stämmer, one Oklart with a comment. Export refuses without a reviewer name.
    open_fact(page, url, "datum-paskdagen")
    page.click("button[data-verdict=correct]")
    open_fact(page, url, "helgdagar-aftnar")
    page.fill("#comment", "Formulera försiktigare.")
    page.click("button[data-verdict=unclear]")
    page.click("#export")
    assert "Skriv ditt namn" in page.inner_text("#msg")
    page.fill("#reviewer", "e2e-test")
    page.dispatch_event("#reviewer", "change")

    # Marks survive a reload (localStorage).
    page.reload()
    page.wait_for_selector("#detail h2")
    assert page.get_attribute("button[data-verdict=unclear]", "aria-pressed") == "true"
    assert page.inner_text("#progress").startswith("2 av 6")

    with page.expect_download() as dl:
        page.click("#export")
    review_file = tmp_path / "granskning.json"
    dl.value.save_as(review_file)
    review = json.loads(review_file.read_text(encoding="utf-8"))
    assert review["reviewer"] == "e2e-test" and review["release_id"] == export["release_id"]
    by_id = {i["fact_id"]: i for i in review["items"]}
    assert set(by_id) == {"datum-paskdagen", "helgdagar-aftnar"}
    assert by_id["helgdagar-aftnar"]["comment"] == "Formulera försiktigare."
    fps = {f["id"]: f["fingerprint"] for f in export["facts"]}
    assert all(i["fingerprint"] == fps[i["fact_id"]] for i in review["items"])

    # Dry run, apply, next release: both statuses show in the app.
    assert main(["review", "import", str(review_file), "-C", str(pkg), "--today", DAY]) == 0
    assert not list((pkg / "reviews").rglob("*.json"))
    assert main(["review", "import", str(review_file), "-C", str(pkg), "--today", DAY, "--apply"]) == 0
    export2 = build(pkg)
    assert export2["release_id"] != export["release_id"]
    open_fact(page, url, "datum-paskdagen")
    page.reload()
    page.wait_for_selector("#detail h2")
    assert page.inner_text("#release") == export2["release_id"]
    detail = page.inner_text("#detail")
    assert "Granskad och godkänd av människa" in detail and "e2e-test" in detail and "aktuell version" in detail

    # A repeated import changes nothing.
    assert main(["review", "import", str(review_file), "-C", str(pkg), "--today", DAY, "--apply"]) == 0
    assert build(pkg)["release_id"] == export2["release_id"]

    # Change the locator under the same source id: flagged for a new review, history kept, mark stale.
    f = pkg / "facts" / "datum-paskdagen.md"
    f.write_text(f.read_text(encoding="utf-8").replace('value: "2 §"', 'value: "2 § fjärde strecksatsen"'), encoding="utf-8")
    build(pkg)
    assert main(["review", "import", str(review_file), "-C", str(pkg), "--today", DAY, "--apply"]) == 0
    page.reload()
    page.wait_for_selector("#detail h2")
    detail = page.inner_text("#detail")
    assert "Ändrad sedan granskningen" in detail and "tidigare version" in detail
    assert "gällde en tidigare version" in detail  # the reviewer's own mark no longer counts
    page.select_option("#review", "attention")
    assert "datum-paskdagen" in page.inner_text("#facts")
    assert not page.errors, page.errors


def test_missing_export_is_explained(tmp_path, page):
    httpd = make_server(tmp_path / "finns-inte.json", port=0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        page.goto(f"http://127.0.0.1:{httpd.server_port}/")
        page.wait_for_selector("#detail .notice")
        assert "Kunde inte läsa exporten" in page.inner_text("#detail")
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_static_site(tmp_path):
    pkg = tmp_path / "pkg"
    shutil.copytree(FIXTURE, pkg)
    build(pkg)
    out = write_site(pkg / "dist" / "knowledge-export.json", tmp_path / "site")
    assert {p.name for p in out.iterdir()} == {"index.html", "app.js", "app.css", "dates.js", "export.json", "robots.txt"}


def test_markdown_lists_and_emphasis_are_shown_safely(tmp_path, page):
    pkg = tmp_path / "pkg"
    shutil.copytree(FIXTURE, pkg)
    f = pkg / "facts" / "datum-paskdagen.md"
    f.write_text(f.read_text(encoding="utf-8") + (
        "\nVillkoren är:\n\n- **minst** sex månader\n- utan *fackets* samtycke,\n  fortsatt rad\n\n"
        "1. första `steg`\n2. andra <script>document.body.dataset.xss=1</script>\n"), encoding="utf-8")
    text = f.read_text(encoding="utf-8")
    f.write_text(text.replace("  checked_by: agent\n", "  checked_by: agent\n  basis: synthesis\n  note: Två ställen.\n")
                 .replace("citations:\n", 'citations:\n  - source: sfs-1989-253\n    locator: {kind: provision, value: "1 §"}\n')
                 .replace("title: Hur påskdagen bestäms\n", "title: Hur påskdagen bestäms\nobserved_on: 2026-12-01\n"),
                 encoding="utf-8")
    build(pkg)
    httpd = make_server(pkg / "dist" / "knowledge-export.json", port=0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        open_fact(page, f"http://127.0.0.1:{httpd.server_port}/?idag={DAY}", "datum-paskdagen")
        items = page.locator(".statement ul li").all_inner_texts()
        assert items == ["minst sex månader", "utan fackets samtycke, fortsatt rad"]
        assert page.inner_text(".statement ul li strong") == "minst" and page.inner_text(".statement ul li em") == "fackets"
        assert page.locator(".statement ol li").count() == 2 and page.inner_text(".statement ol li code") == "steg"
        assert "<script>" in page.inner_text(".statement ol") and page.evaluate("document.body.dataset.xss") is None
        assert "**" not in page.inner_text(".statement")
        detail = page.inner_text("#detail")
        assert "bestämmelse 2 §" in detail and "lagrum" not in detail
        assert "Sammanställd ur flera källhänvisningar" in detail and "Beskriver läget den 2026-12-01" in detail
        assert page.errors == []
    finally:
        httpd.shutdown()
        httpd.server_close()
