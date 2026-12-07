"""End-to-end check of one package across the MCP server and the review web app (steps 7.2–7.4).

Works on a COPY of the package, with the reviewer 'e2e-test', so the package itself never gets a human
review that no human made. Uses the installed `kp`, a real MCP stdio session and headless Chromium.

    uv run --project engine --extra mcp --group browser python scripts/e2e_review_cycle.py <package> <fact-id> <workdir>
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from playwright.sync_api import sync_playwright

from kpkit.mcp_setup import resolve_entry

PKG, FACT, WORK = Path(sys.argv[1]).resolve(), sys.argv[2], Path(sys.argv[3]).resolve()
KP = shutil.which("kp") or sys.exit("kp finns inte i PATH – kör install.sh")
with socket.socket() as _s:
    _s.bind(("127.0.0.1", 0))
    PORT = _s.getsockname()[1]
log: list[str] = []


def say(msg: str) -> None:
    print(msg)
    log.append(msg)


def kp(*args: str, check: bool = True) -> str:
    # kp writes UTF-8; read it as UTF-8 whatever the system code page is (cp1252 on Windows)
    out = subprocess.run([KP, *args], capture_output=True, encoding="utf-8", env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    if check and out.returncode != 0:
        raise SystemExit(f"kp {' '.join(args)} misslyckades:\n{out.stdout}\n{out.stderr}")
    return out.stdout


def export() -> dict:
    return json.loads((W / "dist" / "knowledge-export.json").read_text(encoding="utf-8"))


def mcp_get_fact() -> dict:
    """A fresh MCP session, as a client would start it from .mcp.json (kp mcp-config)."""
    entry = json.loads(kp("mcp-config", "-C", str(W), "--json"))["entry"]
    command, args, env, cwd = resolve_entry(entry, W)  # expand ${CLAUDE_PROJECT_DIR:-.} as Claude Code does

    async def go():
        async with stdio_client(StdioServerParameters(command=command, args=args, env=env, cwd=cwd)) as (r, w):
            async with ClientSession(r, w) as s:
                await s.initialize()
                res = await s.call_tool("get_fact", {"fact_id": FACT})
                assert not res.is_error, res.content
                return res.structured_content
    box: dict = {}
    t = threading.Thread(target=lambda: box.setdefault("r", asyncio.run(go())))  # Playwright owns this thread's loop
    t.start()
    t.join()
    return box["r"]


def check(cond: bool, what: str) -> None:
    say(f"  [{'OK' if cond else 'FEL'}] {what}")
    if not cond:
        raise SystemExit(f"Kontrollen misslyckades: {what}")


WORK.mkdir(parents=True, exist_ok=True)
W = WORK / PKG.name
if W.exists():
    shutil.rmtree(W)
shutil.copytree(PKG, W, ignore=shutil.ignore_patterns(".mcp.json", "reviews"))
(W / "reviews").mkdir()
say(f"# E2E-granskningscykel för {PKG.name}, uppgift {FACT}\n\nKopia: {W}\n")

say("## 1. Bygg")
say("```\n" + kp("build", "-C", str(W)).strip() + "\n```")
e1 = export()

server = subprocess.Popen([KP, "review-web", "-C", str(W), "--port", str(PORT)], stdout=subprocess.PIPE, encoding="utf-8")
time.sleep(1.0)
URL = f"http://127.0.0.1:{PORT}/"
try:
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_context(accept_downloads=True).new_page()

        def open_fact():
            page.goto(f"{URL}#uppgift/{FACT}")
            page.reload()
            page.wait_for_selector("#detail h2")
            return page.inner_text("#release"), page.inner_text("#detail")

        say("\n## 2. Samma uppgift via MCP och i granskningswebben")
        m = mcp_get_fact()
        rel, detail = open_fact()
        src = m["citations"][0]
        say(f"  MCP: utgåva {m['release_id']}, uppgift {m['fact']['id']}, källa {src['source']} – {src['locator']['value']}, status {m['verification']['status']}")
        say(f"  Webben: utgåva {rel}")
        check(m["release_id"] == rel == e1["release_id"], "samma utgåve-ID i export, MCP och webben")
        check(m["fact"]["id"] == FACT and FACT in detail, "samma uppgifts-ID")
        check(src["source"] in detail and src["locator"]["value"] in detail, "samma källa och plats i källan")
        page.screenshot(path=str(WORK / "1-fore-granskning.png"), full_page=True)

        say("\n## 3. Markera Stämmer, exportera, torrkör, importera, bygg nästa utgåva")
        page.fill("#reviewer", "e2e-test")
        page.dispatch_event("#reviewer", "change")
        page.fill("#comment", "E2E-test: inte en riktig granskning.")
        page.click("button[data-verdict=correct]")
        with page.expect_download() as dl:
            page.click("#export")
        review_file = WORK / "granskning-e2e.json"
        dl.value.save_as(review_file)
        say(f"  Exporterad fil: {review_file.name} ({len(json.loads(review_file.read_text(encoding='utf-8'))['items'])} bedömning)")
        dry = kp("review", "import", str(review_file), "-C", str(W))
        say("```\n" + dry.strip() + "\n```")
        check("Torrkörning: 1" in dry and not list((W / "reviews").rglob("*.json")), "torrkörningen skriver inget")
        say("```\n" + kp("review", "import", str(review_file), "-C", str(W), "--apply").strip() + "\n```")
        kp("build", "-C", str(W))
        e2 = export()
        m2 = mcp_get_fact()
        rel2, detail2 = open_fact()
        say(f"  Ny utgåva {e2['release_id']}; MCP-status {m2['verification']['status']}, webben visar utgåva {rel2}")
        check(e2["release_id"] != e1["release_id"] and m2["release_id"] == rel2 == e2["release_id"], "nästa utgåva syns i båda gränssnitten")
        check(m2["verification"]["human_approved"] and "Granskad och godkänd av människa" in detail2, "mänskligt godkänd i MCP och webben")
        page.screenshot(path=str(WORK / "2-efter-import.png"), full_page=True)

        say("\n## 4a. Upprepa importen")
        again = kp("review", "import", str(review_file), "-C", str(W), "--apply")
        say("```\n" + again.strip() + "\n```")
        kp("build", "-C", str(W))
        check(export()["release_id"] == e2["release_id"] and "Redan införda" in again, "samma slutläge vid upprepad import")

        say("\n## 4b. Ändra källhänvisningen med samma käll-ID och importera den gamla granskningen igen")
        f = W / "facts" / f"{FACT}.md"
        text = f.read_text(encoding="utf-8")
        old_loc = re.search(r'locator: \{kind: (\w+), value: "([^"]+)"\}', text)
        new_text = text.replace(old_loc.group(0), f'locator: {{kind: {old_loc.group(1)}, value: "{old_loc.group(2)} (ändrad i e2e-testet)"}}', 1)
        f.write_text(new_text, encoding="utf-8")
        say(f"  Plats i källan: \"{old_loc.group(2)}\" -> \"{old_loc.group(2)} (ändrad i e2e-testet)\", käll-ID oförändrat")
        kp("build", "-C", str(W))
        stale = kp("review", "import", str(review_file), "-C", str(W), "--apply")
        say("```\n" + stale.strip() + "\n```")
        kp("build", "-C", str(W))
        m3 = mcp_get_fact()
        rel3, detail3 = open_fact()
        v = m3["verification"]
        check(v["needs_rereview"] and not v["human_approved"], "MCP: uppgiften flaggas för ny granskning och är inte längre godkänd")
        check(len(v["human_review"]["history"]) == 1 and not v["human_review"]["history"][0]["concerns_current_version"],
              "historiken finns kvar och gäller en tidigare version")
        check("Ändrad sedan granskningen" in detail3 and "tidigare version" in detail3, "webben visar ändrad uppgift och historiken")
        check("Behöver granskas igen" in stale and "historiken" in stale, "importen visar att den gamla granskningen inte förs in")
        check(m3["release_id"] == rel3, "samma utgåve-ID i MCP och webben")
        page.screenshot(path=str(WORK / "3-efter-andring.png"), full_page=True)
        browser.close()
finally:
    server.terminate()

say("\nAlla kontroller gick igenom.")
(WORK / "e2e-rapport.md").write_text("\n".join(log) + "\n", encoding="utf-8")
