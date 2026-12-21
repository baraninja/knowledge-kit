"""Deliveries of one release: a Copilot skill ZIP, a Claude Code plugin and a remote MCP kit.

Every delivery is built from the same export (dist/knowledge-export.json, byte for byte) and carries the
release id in its skill text, in release.json and in leverans.json. Building and checking are one step;
publishing is a separate step the user takes, and `kp record-publication` notes it in the package.

dist/leveranser/<release-id>/<format>/leverans.json   what was built, from which release, and the checks
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import zipfile
from pathlib import Path
from typing import Any

from . import __version__
from .export import DEFAULT_OUT, build_export, write_export
from .loader import Package, parse_frontmatter
from .topic_skill import check_text, description_was_shortened, is_shortened, read_guidance, render, size, skill_name

FORMATS = {"copilot": "Copilot-ZIP", "claude-plugin": "Claude Code-plugin", "remote-mcp": "Fjärr-MCP"}
DELIVERIES = Path("dist") / "leveranser"
DELIVERY_FILE = "leverans.json"
PUBLICATIONS = Path("distribution") / "publiceringar.yaml"
ENGINE_SOURCE = f"https://github.com/baraninja/knowledge-kit/archive/refs/tags/v{__version__}.tar.gz#subdirectory=engine"
# Microsoft 365 Copilot skill resources that the ZIP uses; ZIPs for Agent Builder may be at most 50 MB.
COPILOT_TYPES = {".md", ".json"}
COPILOT_MAX_BYTES = 50 * 1024 * 1024
LOCATOR = {"section": "avsnitt", "provision": "bestämmelse", "table": "tabell", "api_field": "API-fält",
           "page": "sida", "paragraph": "stycke", "figure": "figur", "other": ""}


def default_engine_source() -> str:
    """Where a recipient gets the engine that built the delivery. kp installed from a git checkout of a
    GitHub repo (install.sh) gives that exact commit, if it is on GitHub; otherwise the release tag."""
    here = Path(__file__).resolve().parent
    try:
        def git(*a: str) -> str:
            return subprocess.run(["git", "-C", str(here), *a], capture_output=True, encoding="utf-8", check=True).stdout.strip()
        remote = git("config", "--get", "remote.origin.url")
        commit = git("rev-parse", "HEAD")
        if git("status", "--porcelain", "--", ".") or not git("branch", "-r", "--contains", commit):
            return ENGINE_SOURCE  # local changes or a commit that is not pushed: a recipient could not get it
    except (OSError, subprocess.CalledProcessError):
        return ENGINE_SOURCE
    import re as _re
    m = _re.match(r"^(?:https://github\.com/|git@github\.com:)([^/]+)/([^/]+?)(?:\.git)?$", remote)
    return f"https://github.com/{m.group(1)}/{m.group(2)}/archive/{commit}.tar.gz#subdirectory=engine" if m else ENGINE_SOURCE


DOCKER_BUILD_TIMEOUT = 900  # seconds; the first build downloads the base image and the engine
DOCKER_RUN_TIMEOUT = 120
DOCKER_STOP_TIMEOUT = 60


class DeliveryError(RuntimeError):
    pass


def sha256(path: Path) -> str:
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def public_remote(url: str) -> str | None:
    """A git remote as it may be published: no user name or token in an http(s) or ssh:// address, and never a
    local path, which would show the builder's file system."""
    url = url.strip()
    m = re.match(r"^(https?|ssh)://(?:[^@/]*@)?(.+)$", url, re.I)
    if m:
        return f"{m.group(1)}://{m.group(2)}"
    # git@github.com:org/repo. Only the shared user "git": any other user name is the builder's own.
    if re.match(r"^git@[\w.-]+:(?!//)[^\\]", url):
        return url
    return None


def _git(root: Path) -> dict[str, Any] | None:
    """The commit of the release, for leverans.json and release.json. These files are published with the delivery,
    so they hold no path on the builder's computer."""
    def git(*a: str) -> str:
        return subprocess.run(["git", "-C", str(root), *a], capture_output=True, encoding="utf-8", check=True).stdout.strip()
    try:
        commit = git("rev-parse", "HEAD")
        dirty = git("status", "--porcelain", "--", ".")
    except (OSError, subprocess.CalledProcessError):
        return None
    info: dict[str, Any] = {"commit": commit, "uncommitted_changes": bool(dirty)}
    try:
        remote = public_remote(git("remote", "get-url", "origin"))
    except (OSError, subprocess.CalledProcessError):
        remote = None
    if remote:
        info["remote"] = remote
    return info


def review_summary(export: dict[str, Any]) -> dict[str, Any]:
    facts = export["facts"]
    n = len(facts)
    approved = sum(1 for f in facts if f["review"]["human_approved"])
    level = "reviewed" if n and approved == n else "partly_reviewed" if approved else "unreviewed"
    return {"facts": n, "human_approved": approved, "level": level,
            "human_disputed": sum(1 for f in facts if f["status"] == "human_disputed"),
            "human_unclear": sum(1 for f in facts if f["status"] == "human_unclear"),
            "needs_rereview": sum(1 for f in facts if f["review"]["needs_rereview"])}


def release_info(pkg: Package, export: dict[str, Any], export_path: Path) -> dict[str, Any]:
    return {"package_id": pkg.id, "title": export["package"]["title"], "release_id": export["release_id"],
            "built_at": export["built_at"], "engine_version": export["engine_version"],
            "export_sha256": sha256(export_path), "git": _git(pkg.root), "review": review_summary(export),
            "open_questions": export["summary"]["open_questions"],
            "conflicts_unresolved": export["summary"]["conflicts_unresolved"]}


def prepare(pkg: Package, today: dt.date) -> tuple[dict[str, Any], Path, dict[str, Any]]:
    """Validate and build the export once; every delivery copies this file."""
    export = build_export(pkg, today)
    path = pkg.root / DEFAULT_OUT
    current = json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
    if current and current.get("release_id") == export["release_id"]:
        export = current  # same content: keep the file, and with it its built_at and checksum
    else:
        write_export(export, path)
    return export, path, release_info(pkg, export, path)


# --- the knowledge as Markdown, for clients without MCP ----------------------------------------

def _locator(loc: dict[str, Any]) -> str:
    kind = LOCATOR.get(loc.get("kind", ""), "")
    return f"{kind} {loc.get('value', '')}".strip()


def knowledge_markdown(export: dict[str, Any]) -> dict[str, str]:
    lab = export["labels"]
    pkg = export["package"]
    sources = {s["id"]: s for s in export["sources"]}
    oq = {q["id"]: q for q in export["open_questions"]}
    cf = {c["id"]: c for c in export["conflicts"]}
    head = (f"Utgåva {export['release_id']} av kunskapspaketet `{pkg['id']}`, byggd {export['built_at'][:10]} med "
            f"motorn {export['engine_version']}.\n")
    topics = {t["id"]: t["label"] for t in pkg.get("topics") or [] if isinstance(t, dict)}
    groups: dict[str, list[dict[str, Any]]] = {}
    for f in export["facts"]:
        groups.setdefault((f["topics"] or ["övrigt"])[0], []).append(f)

    out = [f"# {pkg['title']}: uppgifter\n", head,
           "Varje uppgift har ett ID, ett påstående, en status och källhänvisningar med exakt plats. "
           "Ange ID och källa när du använder en uppgift.\n"]
    for tid in sorted(groups, key=lambda t: list(topics).index(t) if t in topics else len(topics)):
        out.append(f"\n## {topics.get(tid, tid)}\n")
        for f in groups[tid]:
            rows = [f"\n### {f['title']} (`{f['id']}`)\n", f"{f['statement'].strip()}\n",
                    f"- Status: {lab['status'][f['status']]}"]
            if f["check"].get("basis") == "synthesis":
                rows.append(f"- Grund: {lab.get('basis', {}).get('synthesis', 'sammanställning')}")
            if f.get("value") is not None:
                rows.append(f"- Värde: `{json.dumps(f['value'], ensure_ascii=False)}`")
            if f.get("example"):
                rows.append(f"- {lab['example']}: {f['example']}")
            if f.get("builds_on"):
                rows.append("- Bygger på: " + ", ".join(f"`{r}`" for r in f["builds_on"]))
            if f.get("basis_changed"):
                rows.append(f"- {lab['basis_changed']}")
            if f["check"]["status"] != "supported" and f["check"].get("note"):
                rows.append(f"- Förbehåll: {f['check']['note']}")
            if f.get("valid_from") or f.get("valid_to"):
                rows.append(f"- Gäller: {f.get('valid_from') or '…'} – {f.get('valid_to') or '…'}")
            if f.get("observed_on"):
                rows.append(f"- Läget den {f['observed_on']}")
            if f.get("review_by_effective"):
                rows.append(f"- Granskas senast: {f['review_by_effective']}")
            if f["review"]["needs_rereview"]:
                rows.append(f"- {lab['review']['needs_rereview']}")
            for c in f["citations"]:
                s = sources.get(c["source"], {})
                cite = f"- Källa `{c['source']}`: {s.get('publisher', '')}, *{s.get('title', '')}*, {_locator(c['locator'])}"
                if s.get("url"):
                    cite += f", {s['url']}"
                if c.get("quote"):
                    cite += f". Citat: ”{c['quote']}”"
                if c.get("assessment"):
                    cite += f". Bedömning i källan: `{json.dumps(c['assessment'], ensure_ascii=False)}`"
                rows.append(cite)
            for qid in f["open_questions"]:
                rows.append(f"- Öppen fråga `{qid}`: {oq[qid]['question']}" if qid in oq else f"- Öppen fråga `{qid}`")
            for cid in f["conflicts"]:
                rows.append(f"- Källkonflikt `{cid}`: {cf[cid]['subject']}" if cid in cf else f"- Källkonflikt `{cid}`")
            out.append("\n".join(rows) + "\n")

    src = [f"# {pkg['title']}: källor\n", head]
    for s in export["sources"]:
        line = f"- `{s['id']}`: {s.get('publisher', '')}, *{s.get('title', '')}*"
        for key, label in (("edition", "utgåva"), ("url", None), ("accessed_on", "läst"), ("review_by", "granskas senast")):
            if s.get(key):
                line += f", {label} {s[key]}" if label else f", {s[key]}"
        if s.get("interest"):
            line += f". Utgivarens intresse: {s['interest']}"
        src.append(line)

    notes = [f"# {pkg['title']}: öppna frågor och källkonflikter\n", head, "## Öppna frågor\n"]
    notes += [f"- `{q['id']}` ({q['status']}): {q['question']}" + (f" {q['note']}" if q.get("note") else "")
              for q in export["open_questions"]] or ["- Inga."]
    notes.append("\n## Källkonflikter\n")
    for c in export["conflicts"]:
        obs = "; ".join(f"`{o['source']}` säger {o['value']}" for o in c["observations"])
        res = c["resolution"]
        notes.append(f"- `{c['id']}`: {c['subject']}. {obs}. Läge: {res['status']}"
                     + (f", företräde för `{res['preferred_source']}`" if res.get("preferred_source") else "")
                     + (f". {res['explanation']}" if res.get("explanation") else ""))
    if not export["conflicts"]:
        notes.append("- Inga.")
    notes.append("\n## Frågor som paketet ska besvara\n")
    state = {"answered": "besvarad", "partly": "delvis besvarad", "unanswered": "inte besvarad", "not_linked": "inte kopplad"}
    for q in export.get("questions") or []:
        ids = ", ".join(f"`{a['id']}`" for a in q["answered_by"])
        opens = ", ".join(f"`{o['id']}`" for o in q.get("open") or [])
        if q.get("open_as_answer"):
            notes.append(f"- {q['text']} – svaret är de öppna frågorna ({opens or 'inga kopplade'})"
                         + (f"; se också {ids}" if ids else ""))
        else:
            notes.append(f"- {q['text']} – {state[q['state']]}" + (f" ({ids})" if ids else "")
                         + (f"; öppna frågor: {opens}" if opens else ""))
    return {"kunskap.md": "\n".join(out), "kallor.md": "\n".join(src) + "\n", "oppna-fragor.md": "\n".join(notes) + "\n"}


# --- building ----------------------------------------------------------------------------------

def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _json(path: Path, data: Any) -> None:
    _write(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def _files(root: Path) -> list[dict[str, str]]:
    return [{"path": p.relative_to(root).as_posix(), "sha256": sha256(p)}
            for p in sorted(root.rglob("*")) if p.is_file() and p.name != DELIVERY_FILE]


def delivery_dir(pkg: Package, release: dict[str, Any], fmt: str, out: Path | None) -> Path:
    d = (out or pkg.root / DELIVERIES / release["release_id"]) / fmt
    if d.exists():
        shutil.rmtree(d)  # a delivery is always rebuilt whole from the release
    d.mkdir(parents=True)
    return d


def _record(d: Path, fmt: str, release: dict[str, Any], artifact: str, extra: dict[str, Any] | None = None) -> dict[str, Any]:
    rec = {"format": fmt, "format_label": FORMATS[fmt], "artifact": artifact, "release": release,
           "built_on": dt.datetime.now(dt.UTC).replace(microsecond=0).isoformat(), "kp_version": __version__,
           **(extra or {}), "files": _files(d)}
    _json(d / DELIVERY_FILE, rec)
    return rec


def build_copilot(pkg: Package, export: dict[str, Any], export_path: Path, release: dict[str, Any],
                  out: Path | None = None) -> dict[str, Any]:
    d = delivery_dir(pkg, release, "copilot", out)
    name = skill_name(pkg.id)
    stage = d / ".bygg"
    skill = render(pkg.manifest, "copilot", release, read_guidance(pkg.root))
    _write(stage / "SKILL.md", skill)
    # Whether kp had to cut the description, noted when it is built: a description that the package's own
    # distribution.description ends with "…" is not a cut one.
    cut = description_was_shortened(pkg.manifest, "copilot")
    for fname, text in knowledge_markdown(export).items():
        _write(stage / "references" / fname, text)
    shutil.copyfile(export_path, stage / "references" / "knowledge-export.json")
    _json(stage / "references" / "release.json", release)
    zpath = d / f"{name}-{release['release_id']}.zip"
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(stage.rglob("*")):
            if p.is_file():
                z.write(p, p.relative_to(stage).as_posix())  # SKILL.md at the root, no enclosing folder
    shutil.rmtree(stage)
    _write(d / "README.md", COPILOT_README.format(zip=zpath.name, **release))
    return _record(d, "copilot", release, zpath.name, {"description_shortened": cut})


def plugin_mcp_entry(pid: str, runner: str, engine_source: str | None, mcp_url: str | None,
                     token_env: str | None) -> dict[str, Any]:
    if mcp_url:
        entry: dict[str, Any] = {"type": "http", "url": mcp_url.rstrip("/")}
        if token_env:
            entry["headers"] = {"Authorization": f"Bearer ${{{token_env}}}"}
        return entry
    export = "${CLAUDE_PLUGIN_ROOT}/data/knowledge-export.json"
    if runner == "kp":
        return {"command": "kp", "args": ["mcp", "--export", export]}
    return {"command": "uvx", "args": ["--from", f"knowledge-kit-engine[mcp] @ {engine_source or default_engine_source()}",
                                       "kp", "mcp", "--export", export]}


def build_plugin(pkg: Package, export: dict[str, Any], export_path: Path, release: dict[str, Any],
                 out: Path | None = None, runner: str = "uvx", engine_source: str | None = None,
                 mcp_url: str | None = None, token_env: str | None = None) -> dict[str, Any]:
    d = delivery_dir(pkg, release, "claude-plugin", out)
    m = pkg.manifest
    dist = m.get("distribution") or {}
    name = skill_name(pkg.id)
    market = f"{name}-katalog"
    owner = m.get("owner") if m.get("owner") and not str(m["owner"]).startswith("Organisationen som") else None
    publisher = dist.get("publisher") or owner or "Okänd utgivare"
    version = f"{release['built_at'][:10]}+{release['release_id']}"
    root = d / "marketplace"
    plugin = root / "plugins" / name
    desc = (f"{m['title']}: källbelagd ämnesskill och skrivskyddad MCP-server. Utgåva {release['release_id']}.")
    manifest: dict[str, Any] = {"name": name, "version": version, "description": desc, "author": {"name": publisher},
                                "keywords": ["kunskapspaket", *[t["id"] for t in m.get("topics") or [] if isinstance(t, dict)]]}
    for key in ("homepage", "license"):
        if dist.get(key):
            manifest[key] = dist[key]
    _json(plugin / ".claude-plugin" / "plugin.json", manifest)
    _write(plugin / "skills" / name / "SKILL.md", render(m, "plugin", release, read_guidance(pkg.root)))
    _json(plugin / ".mcp.json", {"mcpServers": {f"kp-{pkg.id}": plugin_mcp_entry(pkg.id, runner, engine_source, mcp_url, token_env)}})
    (plugin / "data").mkdir(parents=True)
    shutil.copyfile(export_path, plugin / "data" / "knowledge-export.json")
    _write(plugin / "data" / "kunskap.md", knowledge_markdown(export)["kunskap.md"])
    _json(plugin / "data" / "release.json", release)
    _json(root / ".claude-plugin" / "marketplace.json", {
        "name": market, "owner": {"name": publisher},
        "plugins": [{"name": name, "source": f"./plugins/{name}", "description": desc, "version": version}]})
    _write(root / "README.md", PLUGIN_README.format(name=name, market=market, pid=pkg.id,
                                                    runner_note=RUNNER_NOTE[("url" if mcp_url else runner)], **release))
    return _record(d, "claude-plugin", release, "marketplace",
                   {"plugin": name, "marketplace": market, "mcp": "remote" if mcp_url else runner})


def build_remote(pkg: Package, export: dict[str, Any], export_path: Path, release: dict[str, Any],
                 out: Path | None = None, url: str | None = None, engine_source: str | None = None) -> dict[str, Any]:
    d = delivery_dir(pkg, release, "remote-mcp", out)
    kit = d / "kit"
    name = skill_name(pkg.id)
    (kit / "data" / pkg.id).mkdir(parents=True)
    shutil.copyfile(export_path, kit / "data" / pkg.id / "knowledge-export.json")
    _json(kit / "release.json", release)
    src = engine_source or default_engine_source()
    _write(kit / "Dockerfile", DOCKERFILE.format(engine_source=src, **release))
    _write(kit / "compose.yaml", COMPOSE.format(name=name, **release))
    _write(kit / ".dockerignore", "connect/\nREADME.md\n")
    base = (url or "${KP_MCP_URL:-http://127.0.0.1:8000}").rstrip("/")
    _json(kit / "connect" / "claude-code.mcp.json", {"mcpServers": {f"kp-{pkg.id}": {
        "type": "http", "url": f"{base}/{pkg.id}/mcp", "headers": {"Authorization": "Bearer ${KP_MCP_TOKEN:-}"}}}})
    _write(kit / "connect" / "skills" / name / "SKILL.md", render(pkg.manifest, "remote", release, read_guidance(pkg.root)))
    _write(kit / "README.md", REMOTE_README.format(name=name, pid=pkg.id,
                                                   url=url or "https://<er-tjänst>", engine_source=src, **release))
    return _record(d, "remote-mcp", release, "kit", {"url": url})


BUILDERS = {"copilot": build_copilot, "claude-plugin": build_plugin, "remote-mcp": build_remote}


# --- checking ----------------------------------------------------------------------------------

class Checks:
    def __init__(self) -> None:
        self.items: list[dict[str, Any]] = []

    def add(self, name: str, ok: bool, detail: str = "", warn: bool = False) -> bool:
        self.items.append({"check": name, "ok": bool(ok), "level": "warning" if warn else "error", "detail": detail})
        return bool(ok)

    @property
    def ok(self) -> bool:
        return all(i["ok"] for i in self.items if i["level"] == "error")


def _load_record(d: Path) -> dict[str, Any]:
    f = d / DELIVERY_FILE
    if not f.exists():
        raise DeliveryError(f"{d} är ingen leverans: {DELIVERY_FILE} saknas")
    return json.loads(f.read_text(encoding="utf-8"))


def _check_files(d: Path, rec: dict[str, Any], c: Checks) -> None:
    now = {f["path"]: f["sha256"] for f in _files(d)}
    then = {f["path"]: f["sha256"] for f in rec["files"]}
    changed = sorted(p for p in then if now.get(p) != then[p])
    extra = sorted(set(now) - set(then))
    c.add("Filerna är oförändrade sedan leveransen byggdes", not changed and not extra,
          "ändrade eller borttagna: " + ", ".join(changed) + ("; tillagda: " + ", ".join(extra) if extra else "") if changed or extra else "")


def _local_paths(d: Path) -> list[str]:
    """The builder's home directory and the package folder, in the forms they can take in a text or JSON file."""
    d = d.resolve()
    roots = [Path.home(), next((p for p in d.parents if (p / "knowledge-package.yaml").exists()), d)]
    forms = set()
    for r in roots:
        for s in (str(r), r.as_posix(), str(r).replace("\\", "\\\\")):
            if len(s.strip("/\\")) >= 4:  # never a bare root such as / or C:\
                forms.add(s.casefold())
    return sorted(forms, key=len, reverse=True)


def _published_texts(artifact: Path) -> list[tuple[str, str]]:
    if artifact.is_file() and artifact.suffix == ".zip":
        with zipfile.ZipFile(artifact) as z:
            return [(n, z.read(n).decode("utf-8", "replace")) for n in z.namelist() if not n.endswith("/")]
    if artifact.is_dir():
        return [(p.relative_to(artifact).as_posix(), p.read_text(encoding="utf-8", errors="replace"))
                for p in sorted(artifact.rglob("*")) if p.is_file()]
    return []


def _check_no_local_paths(d: Path, rec: dict[str, Any], c: Checks) -> None:
    """Nothing that is published may show the builder's user name or folders."""
    forms = _local_paths(d)
    hits = sorted({name for name, text in _published_texts(d / rec["artifact"])
                   if any(f in text.casefold() for f in forms)})
    c.add("Leveransen innehåller inga sökvägar från datorn där den byggdes", not hits,
          "sökväg till hemkatalogen eller paketets mapp i: " + ", ".join(hits) if hits else "")


def _check_export(raw: bytes, rec: dict[str, Any], c: Checks, where: str) -> dict[str, Any] | None:
    rel = rec["release"]
    c.add(f"{where}: exporten är byte för byte densamma som utgåvans", "sha256:" + hashlib.sha256(raw).hexdigest() == rel["export_sha256"])
    try:
        ex = json.loads(raw.decode("utf-8"))
    except ValueError as exc:
        c.add(f"{where}: exporten går att läsa", False, str(exc))
        return None
    c.add(f"{where}: utgåve-ID {rel['release_id']} i exporten", ex.get("release_id") == rel["release_id"], str(ex.get("release_id")))
    return ex


def check_copilot(d: Path, rec: dict[str, Any], c: Checks) -> None:
    zpath = d / rec["artifact"]
    if not c.add("ZIP-filen finns", zpath.exists(), str(zpath)):
        return
    zip_bytes = zpath.stat().st_size
    c.add("ZIP-filen är under 50 MB (gränsen i Agent Builder)", zip_bytes < COPILOT_MAX_BYTES, f"{zip_bytes} byte")
    with zipfile.ZipFile(zpath) as z:
        names = z.namelist()
        c.add("SKILL.md ligger i ZIP-filens rot, utan omslutande mapp", "SKILL.md" in names, ", ".join(names[:5]))
        if "SKILL.md" not in names:
            return
        skill = z.read("SKILL.md").decode("utf-8")
        problems = check_text(skill, "copilot")
        c.add("SKILL.md följer Copilots regler (name, description, under 20 000 tecken)", not problems, "; ".join(problems))
        if not problems:
            # Copilot chooses the skill from the description alone, so a description that was cut is an error:
            # what Copilot should recognise has to be chosen in the manifest, not left to the cut.
            desc = parse_frontmatter(skill, "SKILL.md")[0].get("description") or ""
            # leverans.json says whether kp cut it; a delivery from before that field is judged by its ending
            whole = not rec.get("description_shortened", is_shortened(desc))
            c.add("Beskrivningen får plats utan att kortas", whole,
                  "" if whole else f"den blev för lång och kortades till {size(desc)} byte. Skriv en kort "
                  "distribution.description och distribution.when_to_use i knowledge-package.yaml")
        c.add("SKILL.md anger utgåve-ID:t", rec["release"]["release_id"] in skill)
        bad = [n for n in names if not n.endswith("/") and Path(n).suffix.lower() not in COPILOT_TYPES]
        c.add("Bara filtyper som Copilot läser (.md, .json)", not bad, ", ".join(bad))
        refs = ["references/kunskap.md", "references/kallor.md", "references/oppna-fragor.md", "references/knowledge-export.json"]
        missing = [r for r in refs if r not in names]
        c.add("Alla filer som SKILL.md hänvisar till finns", not missing, ", ".join(missing))
        if "references/knowledge-export.json" in names:
            ex = _check_export(z.read("references/knowledge-export.json"), rec, c, "ZIP")
            if ex and "references/kunskap.md" in names:
                md = z.read("references/kunskap.md").decode("utf-8")
                absent = [f["id"] for f in ex["facts"] if f"`{f['id']}`" not in md]
                c.add("Varje uppgift i exporten finns i kunskap.md", not absent, ", ".join(absent))


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def check_plugin(d: Path, rec: dict[str, Any], c: Checks, run: bool = True) -> None:
    from .mcp_setup import check as mcp_check

    root = d / "marketplace"
    try:
        market = json.loads((root / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8"))
        entry = market["plugins"][0]
        plugin = (root / entry["source"]).resolve()
        manifest = json.loads((plugin / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
        mcp = json.loads((plugin / ".mcp.json").read_text(encoding="utf-8"))["mcpServers"]
    except (OSError, KeyError, IndexError, ValueError) as exc:
        c.add("marketplace.json, plugin.json och .mcp.json går att läsa", False, repr(exc))
        return
    c.add("marketplace.json, plugin.json och .mcp.json går att läsa", True)
    c.add("Pluginets namn är detsamma i katalogen och i plugin.json", entry["name"] == manifest.get("name"))
    c.add("Katalogen har owner.name", bool((market.get("owner") or {}).get("name")))
    skill = plugin / "skills" / manifest["name"] / "SKILL.md"
    if c.add("Ämnesskillen finns", skill.exists(), str(skill.relative_to(root))):
        text = skill.read_text(encoding="utf-8")
        problems = check_text(text, "plugin")
        c.add("Ämnesskillens frontmatter är giltig", not problems, "; ".join(problems))
        c.add("Ämnesskillen anger utgåve-ID:t", rec["release"]["release_id"] in text)
    data = plugin / "data" / "knowledge-export.json"
    if c.add("Exporten följer med i pluginet", data.exists()):
        _check_export(data.read_bytes(), rec, c, "Pluginet")
    (name, server), = mcp.items()
    if server.get("type") == "http":
        c.add("MCP-posten pekar på en fjärrserver", bool(server.get("url")), server.get("url", ""))
        c.add("MCP-servern provkörs inte här (fjärrserver)", True, "kör kp check-delivery på fjärr-MCP-leveransen", warn=True)
    elif run:
        try:
            res = mcp_check(server, plugin, extra_env={"CLAUDE_PLUGIN_ROOT": str(plugin)})
            c.add("MCP-servern startar från pluginets .mcp.json och svarar med utgåvans ID",
                  res["release_id"] == rec["release"]["release_id"] and res["unknown_id_is_error"],
                  f"{server['command']}: release_id {res['release_id']}, verktyg {', '.join(res['tools'])}")
        except Exception as exc:  # noqa: BLE001
            c.add("MCP-servern startar från pluginets .mcp.json och svarar med utgåvans ID", False,
                  f"{server.get('command')}: {exc!r}")
    claude = shutil.which("claude")
    if claude:
        p = subprocess.run([claude, "plugin", "validate", str(root)], capture_output=True, encoding="utf-8", timeout=120)
        out = (p.stdout + p.stderr).strip().splitlines()
        c.add("claude plugin validate godkänner katalogen och pluginet", p.returncode == 0, " | ".join(out[-4:]))
    else:
        c.add("claude plugin validate (Claude Code finns inte på datorn)", True, "hoppades över", warn=True)


def _probe_http(base: str, pid: str, token: str | None, release_id: str, c: Checks, where: str) -> None:
    import urllib.error
    import urllib.request

    from .mcp_setup import check_http

    for _ in range(60):
        try:
            with urllib.request.urlopen(f"{base}/healthz", timeout=2) as r:
                health = json.loads(r.read())
            break
        except (OSError, ValueError):
            time.sleep(0.5)
    else:
        c.add(f"{where}: tjänsten svarar på /healthz", False, base)
        return
    ids = {p["id"]: p["release_id"] for p in health.get("packages", [])}
    c.add(f"{where}: /healthz visar paketet med utgåvans ID", ids.get(pid) == release_id, json.dumps(ids))
    if token:
        req = urllib.request.Request(f"{base}/{pid}/mcp", data=b"{}", method="POST",
                                     headers={"Content-Type": "application/json", "Accept": "application/json, text/event-stream"})
        try:
            urllib.request.urlopen(req, timeout=5)
            code = 200
        except urllib.error.HTTPError as exc:
            code = exc.code
        c.add(f"{where}: anrop utan token avvisas (401)", code == 401, f"svar {code}")
    try:
        res = check_http(f"{base}/{pid}/mcp", token)
        c.add(f"{where}: MCP över HTTP svarar med utgåvans ID", res["release_id"] == release_id and res["unknown_id_is_error"],
              f"release_id {res['release_id']}, verktyg {', '.join(res['tools'])}")
    except Exception as exc:  # noqa: BLE001
        c.add(f"{where}: MCP över HTTP svarar med utgåvans ID", False, repr(exc))


def check_remote(d: Path, rec: dict[str, Any], c: Checks, run: bool = True, docker: bool = False) -> None:
    kit = d / "kit"
    pid, rid = rec["release"]["package_id"], rec["release"]["release_id"]
    data = kit / "data" / pid / "knowledge-export.json"
    if c.add("Exporten följer med i driftsättningsmallen", data.exists()):
        _check_export(data.read_bytes(), rec, c, "Mallen")
    for f in ("Dockerfile", "compose.yaml", "README.md", "connect/claude-code.mcp.json"):
        c.add(f"{f} finns", (kit / f).exists())
    skill = next((kit / "connect" / "skills").glob("*/SKILL.md"), None) if (kit / "connect" / "skills").exists() else None
    if c.add("Ämnesskill för klienterna finns", skill is not None):
        problems = check_text(skill.read_text(encoding="utf-8"), "remote")
        c.add("Ämnesskillens frontmatter är giltig", not problems, "; ".join(problems))
    token = "kp-kontroll-" + hashlib.sha256(os.urandom(16)).hexdigest()[:16]
    if run:
        port = _free_port()
        proc = subprocess.Popen([sys.executable, "-m", "kpkit", "mcp-http", "--export-dir", str(kit / "data"),
                                 "--port", str(port)], env={**os.environ, "KP_MCP_TOKEN": token},
                                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, encoding="utf-8")
        try:
            _probe_http(f"http://127.0.0.1:{port}", pid, token, rid, c, "Lokalt (kp mcp-http)")
        finally:
            proc.terminate()
            try:
                proc.wait(10)
            except subprocess.TimeoutExpired:
                proc.kill()
    if docker:
        _check_docker(kit, pid, rid, token, c)


def _check_docker(kit: Path, pid: str, rid: str, token: str, c: Checks) -> None:
    exe = shutil.which("docker")
    if not c.add("Docker finns på datorn", bool(exe), "" if exe else "hoppar över provkörningen i container", warn=not exe):
        return
    tag = f"kp-{pid}:{rid}"
    try:
        b = subprocess.run([exe, "build", "-q", "-t", tag, str(kit)], capture_output=True, encoding="utf-8",
                           timeout=DOCKER_BUILD_TIMEOUT)
    except subprocess.TimeoutExpired:
        c.add("Containeravbildningen byggs från Dockerfile", False, f"avbröts efter {DOCKER_BUILD_TIMEOUT} s")
        return
    if not c.add("Containeravbildningen byggs från Dockerfile", b.returncode == 0, (b.stdout + b.stderr).strip()[-400:]):
        return
    port = _free_port()
    # A name of our own, so that the container can be removed even if `docker run` never returns its ID
    name = f"kp-kontroll-{pid}-{os.urandom(4).hex()}"
    try:
        try:
            r = subprocess.run([exe, "run", "-d", "--rm", "--name", name, "-p", f"127.0.0.1:{port}:8000",
                                "-e", f"KP_MCP_TOKEN={token}", tag],
                               capture_output=True, encoding="utf-8", timeout=DOCKER_RUN_TIMEOUT)
        except subprocess.TimeoutExpired:
            c.add("Containern startar", False, f"docker run svarade inte inom {DOCKER_RUN_TIMEOUT} s. Startar Docker "
                  "andra containrar på datorn?")
            return
        if not c.add("Containern startar", r.returncode == 0, r.stderr.strip()[-300:]):
            return
        _probe_http(f"http://127.0.0.1:{port}", pid, token, rid, c, "I container")
    finally:
        try:
            subprocess.run([exe, "rm", "-f", name], capture_output=True, timeout=DOCKER_STOP_TIMEOUT)
        except subprocess.TimeoutExpired:
            c.add("Containern tas bort efter kontrollen", False, f"ta bort den själv: docker rm -f {name}", warn=True)


def check_delivery(d: Path, run: bool = True, docker: bool = False) -> dict[str, Any]:
    rec = _load_record(d)
    c = Checks()
    _check_files(d, rec, c)
    _check_no_local_paths(d, rec, c)
    if rec["format"] == "copilot":
        check_copilot(d, rec, c)
    elif rec["format"] == "claude-plugin":
        check_plugin(d, rec, c, run=run)
    else:
        check_remote(d, rec, c, run=run, docker=docker)
    review = rec["release"]["review"]
    c.add("Alla uppgifter är granskade och godkända av en människa", review["level"] == "reviewed",
          f"{review['human_approved']} av {review['facts']}", warn=True)
    git = rec["release"].get("git")
    c.add("Utgåvan är incheckad i git", bool(git) and not git["uncommitted_changes"],
          "" if git and not git["uncommitted_changes"] else "ocommittade ändringar eller inget git-repo", warn=True)
    return {"delivery": str(d), "format": rec["format"], "format_label": rec["format_label"],
            "release_id": rec["release"]["release_id"], "artifact": str(d / rec["artifact"]), "ok": c.ok, "checks": c.items}


def save_check(d: Path, res: dict[str, Any]) -> None:
    _json(d / "kontroll.json", {"checked_on": dt.datetime.now(dt.UTC).replace(microsecond=0).isoformat(), **res})


def render_check(res: dict[str, Any]) -> str:
    lines = [f"{res['format_label']} för utgåva {res['release_id']}: {res['artifact']}"]
    for i in res["checks"]:
        mark = "OK " if i["ok"] else ("obs" if i["level"] == "warning" else "FEL")
        lines.append(f"  [{mark}] {i['check']}" + (f" – {i['detail']}" if i["detail"] and (not i["ok"] or i["level"] == "warning" or "MCP" in i["check"]) else ""))
    lines.append("Leveransen är byggd och kontrollerad. Den är inte publicerad." if res["ok"]
                 else "Leveransen klarade inte kontrollen. Publicera den inte.")
    return "\n".join(lines) + "\n"


# --- deliveries and publications in the package -------------------------------------------------

def list_deliveries(root: Path) -> list[dict[str, Any]]:
    out = []
    for f in sorted((root / DELIVERIES).glob(f"*/*/{DELIVERY_FILE}")):
        rec = json.loads(f.read_text(encoding="utf-8"))
        chk = f.parent / "kontroll.json"
        out.append({"dir": str(f.parent), "format": rec["format"], "release_id": rec["release"]["release_id"],
                    "built_on": rec["built_on"], "review_level": rec["release"]["review"]["level"],
                    "checked_ok": json.loads(chk.read_text(encoding="utf-8"))["ok"] if chk.exists() else None})
    return out


def read_publications(root: Path) -> list[dict[str, Any]]:
    import yaml

    f = root / PUBLICATIONS
    return (yaml.safe_load(f.read_text(encoding="utf-8")) or []) if f.exists() else []


def record_publication(root: Path, d: Path, where: str, by: str | None, today: dt.date) -> dict[str, Any]:
    import yaml

    rec = _load_record(d)
    chk = d / "kontroll.json"
    if not chk.exists() or not json.loads(chk.read_text(encoding="utf-8"))["ok"]:
        raise DeliveryError("leveransen är inte kontrollerad med godkänt resultat – kör kp check-delivery först")
    entry = {"release_id": rec["release"]["release_id"], "format": rec["format"], "where": where,
             "published_on": today.isoformat(), "review_level": rec["release"]["review"]["level"],
             "artifact_sha256": sha256(d / rec["artifact"]) if (d / rec["artifact"]).is_file() else None}
    if by:
        entry["by"] = by
    entries = read_publications(root)
    if any({k: e.get(k) for k in ("release_id", "format", "where")} == {k: entry[k] for k in ("release_id", "format", "where")} for e in entries):
        return {"state": "unchanged", "entry": entry, "file": str(root / PUBLICATIONS)}
    entries.append(entry)
    f = root / PUBLICATIONS
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("# Publicerade leveranser, en post per publicering (kp record-publication).\n"
                 + yaml.safe_dump(entries, allow_unicode=True, sort_keys=False), encoding="utf-8", newline="\n")
    return {"state": "added", "entry": entry, "file": str(f)}


# --- texts -------------------------------------------------------------------------------------

COPILOT_README = """# {title}: Copilot-skill, utgåva {release_id}

`{zip}` är en skill för Microsoft 365 Copilot. Den innehåller ämnesskillen (`SKILL.md` i roten) och
källunderlaget i `references/`: alla uppgifter med källhänvisningar, källregistret, öppna frågor och
samma export som MCP-servern läser.

## Ladda upp

- **Copilot Chat (egen skill):** Agenter > Fler agenter > Lägg till > Ladda upp skill, välj ZIP-filen.
  Kräver Microsoft 365 Copilot-licens. Fungerar inte i klientorganisationer med Information Barriers.
- **Agent Builder (för en agent):** Konfigurera > Skills > Lägg till, välj ZIP-filen.

Copilot kör ingen MCP-server och kan inte räkna ut granskningsdatum mot dagens datum. Skillen säger åt
Copilot att jämföra datumen själv. För den uppdaterade statusen används MCP-servern.

Utgåva: {release_id}, byggd {built_at}. Exportens kontrollsumma: {export_sha256}.
"""

RUNNER_NOTE = {
    "uvx": "MCP-servern startas med `uvx`, som hämtar motorn första gången från adressen i `.mcp.json` "
           "(knowledge-kit på GitHub). Användaren behöver [uv](https://docs.astral.sh/uv/) och åtkomst till den "
           "adressen vid första starten. I ett slutet nät bygger ni om pluginet med `--engine-source` mot en intern "
           "kopia, eller med `--runner kp`.",
    "kp": "MCP-servern startas med `kp`. Användaren behöver knowledge-kit installerat (`kp` i PATH).",
    "url": "MCP-servern är en fjärrtjänst. Användaren behöver nätåtkomst till den och, om tjänsten kräver "
           "det, en token i miljövariabeln som `.mcp.json` anger.",
}

PLUGIN_README = """# {title}: Claude Code-plugin, utgåva {release_id}

Den här mappen är en pluginkatalog (marketplace) med pluginet `{name}`. Pluginet innehåller ämnesskillen
`/{name}:{name}`, MCP-servern `kp-{pid}` och samma export som alla andra leveranser av utgåvan.

{runner_note}

## Prova lokalt

Kör kommandona i mappen som innehåller `marketplace/`, eller ange den fullständiga sökvägen till
`marketplace/` i stället för `./marketplace`:

```sh
claude plugin marketplace add ./marketplace
claude plugin install {name}@{market}
```

Starta en ny Claude Code-session och fråga något i ämnet, eller kör `/{name}:{name}`.

## Publicera i organisationen

Lägg innehållet i `marketplace/` i ett git-repo som användarna kan läsa och be dem köra:

```sh
claude plugin marketplace add <organisation>/<repo>
claude plugin install {name}@{market}
```

En ny utgåva publiceras genom att katalogen byts ut och användarna kör
`claude plugin marketplace update {market}`. Pluginets version innehåller utgåve-ID:t.

Utgåva: {release_id}, byggd {built_at}. Exportens kontrollsumma: {export_sha256}.
"""

DOCKERFILE = """# Skrivskyddad MCP-server för kunskapspaket, över streamable HTTP. Utgåva {release_id}.
FROM python:3.13-slim
ARG KP_ENGINE_SOURCE="{engine_source}"
RUN pip install --no-cache-dir "knowledge-kit-engine[mcp] @ ${{KP_ENGINE_SOURCE}}"
COPY data /data
USER 65534
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz')"
CMD ["kp", "mcp-http", "--export-dir", "/data", "--host", "0.0.0.0", "--port", "8000"]
"""

COMPOSE = """# docker compose up -d   (sätt KP_MCP_TOKEN i miljön eller i en .env-fil)
services:
  {name}:
    build: .
    image: kp-{package_id}:{release_id}
    ports: ["127.0.0.1:8000:8000"]
    environment:
      KP_MCP_TOKEN: ${{KP_MCP_TOKEN:?sätt KP_MCP_TOKEN}}
    restart: unless-stopped
"""

REMOTE_README = """# {title}: fjärr-MCP, utgåva {release_id}

En skrivskyddad MCP-server över streamable HTTP som läser den här utgåvans export. Samma server kan
visa flera paket: varje mapp under `data/` blir en egen slutpunkt, `/<paket-id>/mcp`.

## Alternativ 1: anslut till en gemensam tjänst

Om er organisation, eller en annan organisation ni samarbetar med, redan har en tjänst för kunskapspaket:

1. Lämna mappen `data/{pid}/` till den som driver tjänsten. Den läggs bredvid de andra paketen och tjänsten
   startas om. En ny utgåva av ett befintligt paket läses in utan omstart.
2. Kontrollera att `{url}/healthz` visar `{pid}` med utgåvan `{release_id}`.
3. Anslut klienterna (se nedan).

## Alternativ 2: egen drift med den här mallen

```sh
export KP_MCP_TOKEN="$(openssl rand -hex 32)"     # dela token med användarna på ett säkert sätt
docker compose up -d --build
curl http://127.0.0.1:8000/healthz
```

Containern lyssnar på port 8000 och kör som en användare utan rättigheter. Lägg den bakom organisationens
omvända proxy med HTTPS. Utan `KP_MCP_TOKEN` är tjänsten öppen för alla som når den, vilket bara passar
för publikt material. Motorn hämtas från `{engine_source}`.

Utan Docker: `pip install "knowledge-kit-engine[mcp] @ {engine_source}"` och
`KP_MCP_TOKEN=… kp mcp-http --export-dir data --host 0.0.0.0 --port 8000`.

## Anslut klienterna

- **Claude Code:** kopiera `connect/claude-code.mcp.json` till projektets `.mcp.json`, eller kör
  `claude mcp add --transport http kp-{pid} {url}/{pid}/mcp --header "Authorization: Bearer $KP_MCP_TOKEN"`.
  Lägg `connect/skills/{name}/` i `.claude/skills/` så att svaren följer paketets regler.
- **Andra klienter med stöd för fjärr-MCP** (till exempel Copilot Studio eller Claude-appar med
  anslutningar): ange adressen `{url}/{pid}/mcp` och en Authorization-rubrik `Bearer <token>`.

Svaren har `release_id`. Kontrollera att det är `{release_id}`, eller en senare utgåva.

Utgåva: {release_id}, byggd {built_at}. Exportens kontrollsumma: {export_sha256}.
"""
