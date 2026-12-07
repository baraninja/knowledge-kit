"""Client configuration for the MCP server (`kp mcp-config`) and a real local test call (`kp mcp-check`)."""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import sys
from pathlib import Path
from typing import Any

from .export import DEFAULT_OUT

# Claude Code sets CLAUDE_PROJECT_DIR in a stdio server's environment, not in its own, so an entry in a
# project's .mcp.json needs the default: ${CLAUDE_PROJECT_DIR:-.} (the server also starts in the project root).
PROJECT_DIR = "${CLAUDE_PROJECT_DIR:-.}"


def server_entry(package_root: Path, export: Path | None = None, absolute: bool = False) -> dict[str, Any]:
    """How a client starts the server.

    Portable (default), for the package's own .mcp.json: `kp mcp -C ${CLAUDE_PROJECT_DIR:-.}`. It holds no
    path from this computer, so the file can be checked in and works for anyone who has `kp` installed.

    absolute=True, for a client outside the package (Claude Desktop, a user-wide config): this Python, which
    has kpkit and mcp installed, with the package's absolute path.
    """
    custom = export is not None and export.resolve() != (package_root / DEFAULT_OUT).resolve()
    if absolute:
        args = ["-m", "kpkit", "mcp", "-C", str(package_root.resolve())]
        if custom:
            args += ["--export", str(export.resolve())]
        return {"type": "stdio", "command": sys.executable, "args": args}
    args = ["mcp", "-C", PROJECT_DIR]
    if custom:
        try:
            rel = export.resolve().relative_to(package_root.resolve()).as_posix()
            args += ["--export", f"{PROJECT_DIR}/{rel}"]
        except ValueError:
            args += ["--export", str(export.resolve())]
    return {"type": "stdio", "command": "kp", "args": args}


def _generated_by_older_kp(entry: Any) -> bool:
    """An entry that kp 0.1.0–0.1.1 wrote: a Python path with `-m kpkit mcp` and a path from that computer."""
    return isinstance(entry, dict) and list(entry.get("args") or [])[:3] == ["-m", "kpkit", "mcp"] and set(entry) <= {"type", "command", "args"}


_VAR = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-([^}]*))?\}")


def expand(value: str, env: dict[str, str]) -> str:
    """${VAR} and ${VAR:-default}, as Claude Code expands them in .mcp.json."""
    return _VAR.sub(lambda m: env.get(m.group(1)) or (m.group(2) if m.group(2) is not None else ""), value)


def resolve_entry(entry: dict[str, Any], package_root: Path,
                  extra_env: dict[str, str] | None = None) -> tuple[str, list[str], dict[str, str], str]:
    """Command, args, environment and working directory, as Claude Code would start the entry for this package.
    extra_env adds variables such as CLAUDE_PLUGIN_ROOT for an entry in a plugin."""
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(package_root.resolve()), **(extra_env or {}), **(entry.get("env") or {})}
    command = expand(entry["command"], env)
    found = shutil.which(command) if not Path(command).is_absolute() else command
    if not found:
        raise FileNotFoundError(f"{command!r} finns inte i PATH. Installera knowledge-kit (install.sh eller install.ps1) "
                                "eller lägg uv-verktygens mapp i PATH (`uv tool update-shell`).")
    return found, [expand(a, env) for a in entry.get("args") or []], env, str(package_root.resolve())


def merge_config(config_path: Path, name: str, entry: dict[str, Any], write: bool, force: bool = False) -> dict[str, Any]:
    """Add the server to an .mcp.json without touching other servers.

    unchanged   the same entry is already there
    added       the entry was missing
    differs     an entry with this name exists but differs (perhaps edited by hand); left as it is unless force
    updated     it differed and force was given, or it was an entry an older kp wrote (machine-specific paths)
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
    elif force or _generated_by_older_kp(current):
        state = "updated"
    else:
        state = "differs"
    if state in ("added", "updated"):
        servers[name] = entry
        if write:
            config_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    return {"state": state, "path": str(config_path), "name": name, "entry": entry, "current": current, "written": write and state in ("added", "updated")}


async def _probe(session, fact_id: str | None, query: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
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
            out["get_source"] = {"id": src["source"]["id"], "citations": len(src["cited_by"]),
                                    "facts": len({c["fact_id"] for c in src["cited_by"]})}
    unknown = await session.call_tool("get_fact", {"fact_id": "finns-inte-xyz"})
    out["unknown_id_is_error"] = bool(unknown.is_error)
    empty = (await session.call_tool("search_facts", {"query": "zzzqqq"})).structured_content
    out["empty_search_has_note"] = empty["total"] == 0 and "note" in empty
    return out


async def _check(entry: dict[str, Any], package_root: Path, fact_id: str | None, query: str,
                 extra_env: dict[str, str] | None = None) -> dict[str, Any]:
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    command, args, env, cwd = resolve_entry(entry, package_root, extra_env)
    params = StdioServerParameters(command=command, args=args, env=env, cwd=cwd)
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            return await _probe(session, fact_id, query)


async def _check_http(url: str, token: str | None, fact_id: str | None, query: str) -> dict[str, Any]:
    import httpx2
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    headers = {"Authorization": f"Bearer {token}"} if token else {}
    async with httpx2.AsyncClient(headers=headers, timeout=httpx2.Timeout(30, read=300)) as http:
        async with streamable_http_client(url, http_client=http) as (read, write):
            async with ClientSession(read, write) as session:
                return await _probe(session, fact_id, query)


def check_http(url: str, token: str | None = None, fact_id: str | None = None, query: str = "") -> dict[str, Any]:
    """The same real MCP calls as check(), against a server over streamable HTTP."""
    return asyncio.run(_check_http(url, token, fact_id, query))


def check(entry: dict[str, Any], package_root: Path, fact_id: str | None = None, query: str = "",
          extra_env: dict[str, str] | None = None) -> dict[str, Any]:
    return asyncio.run(_check(entry, package_root, fact_id, query, extra_env))
