"""The read-only MCP server over streamable HTTP, for a remote service (`kp mcp-http`).

One service can serve several packages: each export gets its own endpoint, /<package-id>/mcp, so an
organisation can run a shared service for many packages. /healthz lists the packages with their release
ids. With KP_MCP_TOKEN set, every request except /healthz needs `Authorization: Bearer <token>`.
The server is stateless and answers with JSON, so it runs behind any reverse proxy and scales out.
"""

from __future__ import annotations

import contextlib
import hmac
import json
from pathlib import Path
from typing import Any

from .mcp_server import ExportStore, create_server


def find_exports(paths: list[Path], export_dir: Path | None) -> list[Path]:
    found = list(paths)
    if export_dir:
        found += sorted(export_dir.glob("*/knowledge-export.json"))
        if (export_dir / "knowledge-export.json").exists():
            found.append(export_dir / "knowledge-export.json")
    if not found:
        raise FileNotFoundError("ingen export att visa – ange --export, --export-dir eller -C <paket>")
    return found


class _BearerAuth:
    """Plain ASGI middleware, so that streamed responses pass through untouched."""

    def __init__(self, app: Any, token: str, open_paths: tuple[str, ...]):
        self.app, self.token, self.open = app, ("Bearer " + token).encode(), open_paths

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["path"] not in self.open:
            given = dict(scope.get("headers") or []).get(b"authorization", b"")
            if not hmac.compare_digest(given, self.token):
                body = json.dumps({"error": "unauthorized", "detail": "Authorization: Bearer <token> krävs"}).encode()
                await send({"type": "http.response.start", "status": 401,
                            "headers": [(b"content-type", b"application/json"), (b"www-authenticate", b"Bearer")]})
                await send({"type": "http.response.body", "body": body})
                return
        await self.app(scope, receive, send)


def create_app(exports: list[Path], token: str | None = None, host: str = "127.0.0.1"):
    from starlette.applications import Starlette
    from starlette.responses import JSONResponse
    from starlette.routing import Mount, Route

    servers, stores, routes = [], {}, []
    for path in exports:
        store = ExportStore(path)
        pid = store.get()["package"]["id"]
        if pid in stores:
            raise ValueError(f"paketet {pid} finns två gånger ({path})")
        server = create_server(path)
        app = server.streamable_http_app(stateless_http=True, json_response=True, host=host)
        servers.append(server)
        stores[pid] = store
        routes.append(Mount(f"/{pid}", app=app))

    def packages() -> list[dict[str, Any]]:
        out = []
        for pid, store in stores.items():
            ex = store.get()
            out.append({"id": pid, "title": ex["package"]["title"], "release_id": ex["release_id"],
                        "built_at": ex["built_at"], "endpoint": f"/{pid}/mcp"})
        return out

    async def health(request):
        return JSONResponse({"status": "ok", "packages": packages()})

    @contextlib.asynccontextmanager
    async def lifespan(app):
        async with contextlib.AsyncExitStack() as stack:
            for s in servers:  # a mounted app's own lifespan never runs: start each session manager here
                await stack.enter_async_context(s.session_manager.run())
            yield

    app = Starlette(routes=[Route("/healthz", health), Route("/", health), *routes], lifespan=lifespan)
    return _BearerAuth(app, token, ("/healthz",)) if token else app


def serve(exports: list[Path], host: str, port: int, token: str | None) -> None:
    import uvicorn

    uvicorn.run(create_app(exports, token, host), host=host, port=port, log_level="warning")
