"""Serve the review web app for one package (`kp review-web`), or write it as a static site.

The app's files come from this engine (kpkit/review_web), so every package uses the same app and the
same rules. /export.json is the package's export, read from disk at each request, so the page shows a
new release after `kp build` and a reload. The server listens on 127.0.0.1 only.
"""

from __future__ import annotations

import json
import shutil
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from pathlib import Path

from . import EXPORT_FORMAT

APP_FILES = ("index.html", "app.js", "app.css", "dates.js")


def app_dir() -> Path:
    return Path(str(resources.files("kpkit").joinpath("review_web")))


def check_export(path: Path) -> dict:
    if not path.exists():
        raise FileNotFoundError(f"exporten {path} finns inte – kör `kp build` i paketet")
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("format") != EXPORT_FORMAT:
        raise ValueError(f"{path} är ingen kunskapspaketexport")
    return data


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, export: Path, **kwargs):
        self.export = export
        super().__init__(*args, directory=str(app_dir()), **kwargs)

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'")
        super().end_headers()

    def do_GET(self):  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path == "/export.json":
            try:
                body = self.export.read_bytes()
            except FileNotFoundError:
                self.send_error(404, "Exporten finns inte – kör kp build")
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path not in ("/", *(f"/{f}" for f in APP_FILES)):
            self.send_error(404)
            return
        super().do_GET()

    def guess_type(self, path):
        return "text/javascript; charset=utf-8" if str(path).endswith(".js") else super().guess_type(path)

    def log_message(self, fmt, *args):  # quiet by default
        pass


def make_server(export: Path, port: int = 8765) -> ThreadingHTTPServer:
    return ThreadingHTTPServer(("127.0.0.1", port), partial(Handler, export=export))


def serve(export: Path, port: int = 8765) -> None:
    data = check_export(export)
    httpd = make_server(export, port)
    print(f"Granskningswebben för {data['package']['id']} (utgåva {data['release_id']}): http://127.0.0.1:{httpd.server_port}/")
    print("Kör `kp build` och ladda om sidan för att se en ny utgåva. Avsluta med Ctrl-C.")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()


def check(export: Path) -> dict:
    """Start the server on a free port, fetch the page and /export.json, compare the release id, stop."""
    import threading
    import urllib.request

    data = check_export(export)
    httpd = make_server(export, 0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_port}"
    try:
        page = urllib.request.urlopen(base + "/", timeout=5).read().decode("utf-8")
        served = json.loads(urllib.request.urlopen(base + "/export.json", timeout=5).read())
        js = urllib.request.urlopen(base + "/app.js", timeout=5).status
    finally:
        httpd.shutdown()
        httpd.server_close()
    return {"package_id": data["package"]["id"], "release_id_export": data["release_id"],
            "release_id_served": served["release_id"], "facts": len(served["facts"]),
            "page_ok": "<title>" in page and 'src="app.js"' in page, "app_js": js,
            "ok": served["release_id"] == data["release_id"] and js == 200 and 'src="app.js"' in page}


def write_site(export: Path, out: Path) -> Path:
    """The app and export.json in one folder, ready for any static host. Publishing is left to the user."""
    check_export(export)
    out.mkdir(parents=True, exist_ok=True)
    for f in APP_FILES:
        shutil.copyfile(app_dir() / f, out / f)
    shutil.copyfile(export, out / "export.json")
    (out / "robots.txt").write_text("User-agent: *\nDisallow: /\n", encoding="utf-8", newline="\n")
    return out
