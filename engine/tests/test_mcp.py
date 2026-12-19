"""The MCP server, called for real over stdio, and the client configuration."""

from __future__ import annotations

import asyncio
import json
import shutil
import sys
from pathlib import Path

import pytest

pytest.importorskip("mcp")

from mcp import ClientSession, StdioServerParameters  # noqa: E402
from mcp.client.stdio import stdio_client  # noqa: E402

from kpkit.cli import main  # noqa: E402
from kpkit.mcp_setup import expand, merge_config, resolve_entry, server_entry  # noqa: E402

FIXTURE = Path(__file__).parent / "fixtures" / "helgdagar"


@pytest.fixture
def pkg_dir(tmp_path: Path) -> Path:
    dst = tmp_path / "pkg"
    shutil.copytree(FIXTURE, dst)
    assert main(["build", "-C", str(dst), "--today", "2026-12-06"]) == 0
    return dst


def run(coro):
    return asyncio.run(coro)


async def session_calls(pkg: Path, calls, today: str = "2026-12-06", between=None):
    """Start `kp mcp` from the portable .mcp.json entry, as Claude Code would, and make the calls in one session."""
    command, args, env, cwd = resolve_entry(server_entry(pkg), pkg)
    params = StdioServerParameters(command=command, args=args, env={**env, "KP_TODAY": today}, cwd=cwd)
    results = []
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as s:
            await s.initialize()
            for i, (tool, args) in enumerate(calls):
                if between and i in between:
                    between[i]()
                results.append(await s.call_tool(tool, args))
    return results


def test_tools_and_release_id(pkg_dir):
    export = json.loads((pkg_dir / "dist" / "knowledge-export.json").read_text(encoding="utf-8"))
    info, search, fact, src = run(session_calls(pkg_dir, [
        ("get_package_info", {}),
        ("search_facts", {"query": "midsommardagen"}),
        ("get_fact", {"fact_id": "datum-midsommardagen"}),
        ("get_source", {"source_id": "sfs-1989-253"}),
    ]))
    rid = export["release_id"]
    for r in (info, search, fact, src):
        assert not r.is_error and r.structured_content["release_id"] == rid
    assert info.structured_content["coverage"]["out_of_scope"]
    assert search.structured_content["results"][0]["id"] == "datum-midsommardagen"
    f = fact.structured_content
    assert f["citations"][0]["source"] == "sfs-1989-253" and f["citations"][0]["locator"] == {"kind": "provision", "value": "2 §"}
    assert f["citations"][0]["source_entry"]["publisher"] == "Sveriges riksdag"
    v = f["verification"]
    assert v["status"] == "agent_supported" and v["human_approved"] is False and v["needs_rereview"] is False
    assert v["needs_recheck"] is False and v["review_by"] == "2027-12-06"
    assert {c["fact_id"] for c in src.structured_content["cited_by"]} >= {"datum-midsommardagen", "helgdagar-vilka"}


def test_unknown_ids_and_empty_search(pkg_dir):
    unknown_fact, unknown_src, empty, filtered = run(session_calls(pkg_dir, [
        ("get_fact", {"fact_id": "datum-paskdag"}),
        ("get_source", {"source_id": "nope"}),
        ("search_facts", {"query": "semesterlagen"}),
        ("search_facts", {"query": "", "topic": "datum"}),
    ]))
    assert unknown_fact.is_error and "datum-paskdagen" in unknown_fact.content[0].text  # suggestion
    assert unknown_src.is_error and "nope" in unknown_src.content[0].text
    e = empty.structured_content
    assert e["total"] == 0 and "note" in e and e["out_of_scope"]
    assert filtered.structured_content["total"] == 4


def test_notes_are_found_and_can_be_read(pkg_dir):
    search, note, unknown = run(session_calls(pkg_dir, [
        ("search_facts", {"query": "aftnar kollektivavtal"}), ("get_note", {"note_id": "oq-aftnar-avtal"}), ("get_note", {"note_id": "oq-aftnar"})]))
    assert "oq-aftnar-avtal" in [n["id"] for n in search.structured_content["notes"]]
    assert not note.is_error and "aftnar" in json.dumps(note.structured_content, ensure_ascii=False)
    assert unknown.is_error and "oq-aftnar-avtal" in unknown.content[0].text


def test_needs_recheck_is_computed_at_call_time(pkg_dir):
    late, = run(session_calls(pkg_dir, [("search_facts", {"query": "", "needs_review": True, "limit": 50})], today="2028-01-01"))
    r = late.structured_content
    assert r["total"] == 6 and all(x["verification"]["needs_recheck"] for x in r["results"])
    early, = run(session_calls(pkg_dir, [("search_facts", {"query": "", "needs_review": True})]))
    assert early.structured_content["total"] == 0


def test_new_export_is_picked_up_without_restart(pkg_dir):
    def change_and_rebuild():
        f = pkg_dir / "facts" / "datum-paskdagen.md"
        f.write_text(f.read_text(encoding="utf-8").replace("Påskdagen är", "Påskdagen infaller på"), encoding="utf-8")
        assert main(["build", "-C", str(pkg_dir), "--today", "2026-12-06"]) == 0

    before, after = run(session_calls(pkg_dir, [("get_fact", {"fact_id": "datum-paskdagen"}),
                                                ("get_fact", {"fact_id": "datum-paskdagen"})],
                                      between={1: change_and_rebuild}))
    assert before.structured_content["release_id"] != after.structured_content["release_id"]
    assert after.structured_content["fact"]["statement"].startswith("Påskdagen infaller på")


def test_review_state_reaches_mcp(pkg_dir, tmp_path):
    export = json.loads((pkg_dir / "dist" / "knowledge-export.json").read_text(encoding="utf-8"))
    fp = {f["id"]: f["fingerprint"] for f in export["facts"]}
    review = {"format": "knowledge-review-export", "format_version": "1.0", "package_id": "allmanna-helgdagar",
              "release_id": export["release_id"], "reviewer": "e2e-test", "exported_at": "2026-12-06T12:00:00",
              "items": [{"fact_id": "datum-paskdagen", "fingerprint": fp["datum-paskdagen"], "verdict": "correct",
                         "comment": "", "reviewed_at": "2026-12-06T12:00:00"}]}
    (tmp_path / "g.json").write_text(json.dumps(review), encoding="utf-8")
    assert main(["review", "import", str(tmp_path / "g.json"), "-C", str(pkg_dir), "--today", "2026-12-06", "--apply"]) == 0
    assert main(["build", "-C", str(pkg_dir), "--today", "2026-12-06"]) == 0
    fact, = run(session_calls(pkg_dir, [("get_fact", {"fact_id": "datum-paskdagen"})]))
    v = fact.structured_content["verification"]
    assert v["status"] == "human_approved" and v["human_review"]["history"][0]["reviewer"] == "e2e-test"


def test_missing_export_stops_the_server(tmp_path):
    dst = tmp_path / "pkg"
    shutil.copytree(FIXTURE, dst)  # not built
    assert main(["mcp", "-C", str(dst)]) == 1


def test_config_is_merged_not_duplicated(tmp_path):
    cfg = tmp_path / ".mcp.json"
    cfg.write_text(json.dumps({"mcpServers": {"other": {"command": "x"}}}), encoding="utf-8")
    entry = server_entry(tmp_path)
    assert merge_config(cfg, "kp-test", entry, write=False)["state"] == "added"
    assert "kp-test" not in json.loads(cfg.read_text(encoding="utf-8"))["mcpServers"]  # dry run
    assert merge_config(cfg, "kp-test", entry, write=True)["state"] == "added"
    assert merge_config(cfg, "kp-test", entry, write=True)["state"] == "unchanged"
    data = json.loads(cfg.read_text(encoding="utf-8"))
    assert set(data["mcpServers"]) == {"other", "kp-test"}
    # A hand-edited entry is left alone unless --force.
    data["mcpServers"]["kp-test"]["env"] = {"KP_TODAY": "2027-01-01"}
    cfg.write_text(json.dumps(data), encoding="utf-8")
    assert merge_config(cfg, "kp-test", entry, write=True)["state"] == "differs"
    assert json.loads(cfg.read_text(encoding="utf-8"))["mcpServers"]["kp-test"]["env"] == {"KP_TODAY": "2027-01-01"}
    assert merge_config(cfg, "kp-test", entry, write=True, force=True)["state"] == "updated"


def test_server_entry_is_portable(tmp_path):
    """The package's .mcp.json holds no path from this computer, so it can be checked in."""
    e = server_entry(tmp_path)
    assert e == {"type": "stdio", "command": "kp", "args": ["mcp", "-C", "${CLAUDE_PROJECT_DIR:-.}"]}
    assert str(tmp_path) not in json.dumps(e)
    custom = server_entry(tmp_path, tmp_path / "ut" / "export.json")
    assert custom["args"][-2:] == ["--export", "${CLAUDE_PROJECT_DIR:-.}/ut/export.json"]


def test_server_entry_absolute_uses_this_python(tmp_path):
    e = server_entry(tmp_path, absolute=True)
    assert e["command"] == sys.executable and e["args"][:3] == ["-m", "kpkit", "mcp"]
    assert e["args"][-1] == str(tmp_path.resolve())


def test_expand_like_claude_code():
    assert expand("${CLAUDE_PROJECT_DIR:-.}", {}) == "."
    assert expand("${CLAUDE_PROJECT_DIR:-.}/x", {"CLAUDE_PROJECT_DIR": "/p"}) == "/p/x"
    assert expand("${NOPE}", {}) == ""


def test_entry_from_older_kp_is_updated(tmp_path):
    """kp 0.1.0–0.1.1 wrote this Python and an absolute path; such an entry is replaced without --force."""
    cfg = tmp_path / ".mcp.json"
    old = {"type": "stdio", "command": "/Users/x/.local/share/uv/tools/k/bin/python", "args": ["-m", "kpkit", "mcp", "-C", "/Users/x/p"]}
    cfg.write_text(json.dumps({"mcpServers": {"kp-test": old}}), encoding="utf-8")
    res = merge_config(cfg, "kp-test", server_entry(tmp_path), write=True)
    assert res["state"] == "updated" and json.loads(cfg.read_text(encoding="utf-8"))["mcpServers"]["kp-test"]["command"] == "kp"


def test_mcp_without_expansion_uses_claude_project_dir(pkg_dir, monkeypatch):
    """A client that passes ${CLAUDE_PROJECT_DIR:-.} through unexpanded still finds the package."""
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(pkg_dir))
    command, args, env, _ = resolve_entry(server_entry(pkg_dir), pkg_dir)
    raw = server_entry(pkg_dir)["args"]
    params = StdioServerParameters(command=command, args=raw, env={**env, "CLAUDE_PROJECT_DIR": str(pkg_dir)}, cwd=str(pkg_dir.parent))

    async def go():
        async with stdio_client(params) as (r, w):
            async with ClientSession(r, w) as s:
                await s.initialize()
                return (await s.call_tool("get_package_info", {})).structured_content
    assert run(go())["package_id"] == "allmanna-helgdagar"
