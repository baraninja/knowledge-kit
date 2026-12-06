"""Client configuration for the MCP server (`kp mcp-config`) and a real local test call (`kp mcp-check`)."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any

from .export import DEFAULT_OUT


def server_entry(package_root: Path, export: Path | None = None) -> dict[str, Any]:
    """How a client starts the server: this Python (which has kpkit and mcp installed) with the package path."""
    args = ["-m", "kpkit", "mcp", "-C", str(package_root)]
    if export is not None and export.resolve() != (package_root / DEFAULT_OUT).resolve():
        args += ["--export", str(export.resolve())]
    return {"type": "stdio", "command": sys.executable, "args": args}


def merge_config(config_path: Path, name: str, entry: dict[str, Any], write: bool, force: bool = False) -> dict[str, Any]:
    """Add the server to an .mcp.json without touching other servers.

    unchanged   the same entry is already there
    added       the entry was missing
    differs     an entry with this name exists but differs (perhaps edited by hand); left as it is unless force
    updated     it differed and force was given
    """
    data: dict[str, Any] = {}
    if config_path.exists():
        data = json.loads(config_path.read_text(encoding="utf-8") or "{}")
    servers = data.setdefault("mcpServers", {})
    current = servers.get(name)
    if current == entry:
        state = "unchanged"
    elif current is None:
        state = "added"
    elif force:
        state = "updated"
    else:
        state = "differs"
    if state in ("added", "updated"):
        servers[name] = entry
        if write:
            config_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"state": state, "path": str(config_path), "name": name, "entry": entry, "current": current, "written": write and state in ("added", "updated")}


async def _check(entry: dict[str, Any], fact_id: str | None, query: str) -> dict[str, Any]:
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    params = StdioServerParameters(command=entry["command"], args=entry["args"], env={**os.environ})
    out: dict[str, Any] = {}
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            init = await session.initialize()
            out["server"] = {"name": init.server_info.name, "version": init.server_info.version}
            out["tools"] = sorted(t.name for t in (await session.list_tools()).tools)
            info = (await session.call_tool("get_package_info", {})).structured_content
            out["release_id"] = info["release_id"]
            out["facts"] = info["summary"]["facts"]
            search = (await session.call_tool("search_facts", {"query": query, "limit": 3})).structured_content
            out["search"] = {"query": query, "total": search["total"], "first": [r["id"] for r in search["results"]]}
            fid = fact_id or (search["results"][0]["id"] if search["results"] else None)
            if fid:
                fact = (await session.call_tool("get_fact", {"fact_id": fid})).structured_content
                out["get_fact"] = {"id": fact["fact"]["id"], "release_id": fact["release_id"],
                                   "sources": [c["source"] for c in fact["citations"]],
                                   "status": fact["verification"]["status"]}
                if fact["citations"]:
                    src = (await session.call_tool("get_source", {"source_id": fact["citations"][0]["source"]})).structured_content
                    out["get_source"] = {"id": src["source"]["id"], "cited_by": len(src["cited_by"])}
            unknown = await session.call_tool("get_fact", {"fact_id": "finns-inte-xyz"})
            out["unknown_id_is_error"] = bool(unknown.is_error)
            empty = (await session.call_tool("search_facts", {"query": "zzzqqq"})).structured_content
            out["empty_search_has_note"] = empty["total"] == 0 and "note" in empty
    return out


def check(entry: dict[str, Any], fact_id: str | None = None, query: str = "") -> dict[str, Any]:
    return asyncio.run(_check(entry, fact_id, query))
