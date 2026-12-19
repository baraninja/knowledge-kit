"""Create a package from the template (`kp new`), remember where the template is (`kp config`), and record
connections in a package (`kp connect`). Everything here may be run again: nothing the user wrote is
overwritten and nothing is added twice.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
from io import BytesIO
from pathlib import Path
from typing import Any

from .loader import MANIFEST

CONFIG = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "knowledge-kit" / "config.json"
# Never copied, wherever they are.
EXCLUDE_ANYWHERE = {".git", "dist", ".DS_Store"}
# Files in the template's root that describe the template itself, not a package. LICENSE is the template's
# own licence (CC0): a new package chooses its own. README.md is the template's README: a package gets its
# own README.md from PACKAGE_README.md instead, and README.en.md is its English version.
EXCLUDE_TOP = {"examples", "TEMPLATE_VERSION", "LICENSE", "README.md", "README.en.md", "PACKAGE_README.md"}
PACKAGE_README = "PACKAGE_README.md"


# --- config -------------------------------------------------------------------------------------

def read_config() -> dict[str, Any]:
    try:
        return json.loads(CONFIG.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def write_config(key: str, value: str) -> dict[str, Any]:
    cfg = read_config()
    cfg[key] = value
    CONFIG.parent.mkdir(parents=True, exist_ok=True)
    CONFIG.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    return cfg


def template_dir(explicit: str | None) -> Path:
    """--template, else $KP_TEMPLATE_DIR, else template-dir in ~/.config/knowledge-kit/config.json."""
    for cand, how in ((explicit, "--template"), (os.environ.get("KP_TEMPLATE_DIR"), "KP_TEMPLATE_DIR"),
                      (read_config().get("template-dir"), str(CONFIG))):
        if cand:
            p = Path(cand).expanduser().resolve()
            if not (p / MANIFEST).exists():
                raise FileNotFoundError(f"{p} (från {how}) innehåller ingen mall ({MANIFEST} saknas)")
            return p
    raise FileNotFoundError("hittar ingen mall: ange --template, sätt KP_TEMPLATE_DIR eller kör "
                            "`kp config set template-dir <sökväg>`")


# --- new ----------------------------------------------------------------------------------------

def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, encoding="utf-8", check=True).stdout.strip()


def _is_git(repo: Path) -> bool:
    """True when `repo` is the root of a git work tree. git prints C:/Users/... on Windows where Path gives
    C:\\Users\\..., so the two paths are compared as files, not as text."""
    try:
        top = Path(_git(repo, "rev-parse", "--show-toplevel"))
        return top.resolve() == repo.resolve() or top.samefile(repo)
    except (subprocess.CalledProcessError, FileNotFoundError, OSError):
        return False


def _origin(template: Path) -> str | None:
    """The public address of the template, to record instead of a folder on this computer."""
    from .distribute import public_remote
    try:
        return public_remote(_git(template, "remote", "get-url", "origin"))
    except subprocess.CalledProcessError:
        return None


def _snapshot(template: Path, ref: str | None, into: Path) -> dict[str, Any]:
    """Put the template's files for one version into `into`. A git template is read at a tag or commit
    (default: its newest tag, else HEAD), so uncommitted edits in the template never leak into a package."""
    if _is_git(template):
        if ref is None:
            try:
                ref = _git(template, "describe", "--tags", "--abbrev=0")
            except subprocess.CalledProcessError:
                ref = "HEAD"
        try:
            commit = _git(template, "rev-parse", f"{ref}^{{commit}}")
        except subprocess.CalledProcessError as exc:
            raise ValueError(f"mallversionen {ref!r} finns inte i {template} (taggar: {_git(template, 'tag') or 'inga'})") from exc
        data = subprocess.run(["git", "-C", str(template), "archive", "--format=tar", commit],
                              capture_output=True, check=True).stdout
        with tarfile.open(fileobj=BytesIO(data)) as tar:
            tar.extractall(into, filter="data")
        out = {"path": _origin(template) or str(template), "ref": ref, "commit": commit}
        try:  # newer, untagged template commits are not used by default: say so, so a tester can pass --ref HEAD
            ahead = int(_git(template, "rev-list", "--count", f"{commit}..HEAD"))
        except (subprocess.CalledProcessError, ValueError):
            ahead = 0
        if ahead:
            out["_newer_commits"] = ahead
        return out
    if ref:
        raise ValueError(f"{template} är inget git-repo, så mallversionen {ref!r} kan inte väljas")
    shutil.copytree(template, into, dirs_exist_ok=True, ignore=shutil.ignore_patterns(*EXCLUDE_ANYWHERE))
    return {"path": str(template), "ref": None, "commit": None}


def _set_line(text: str, key: str, value: str) -> str:
    line = f"{key}: {json.dumps(value, ensure_ascii=False)}"
    pat = re.compile(rf"^{re.escape(key)}:.*$", re.M)
    return pat.sub(lambda _m: line, text, count=1) if pat.search(text) else text.rstrip("\n") + "\n" + line + "\n"


def _render_readme(text: str, fields: dict[str, str]) -> str:
    for key, value in fields.items():
        text = text.replace("{{" + key + "}}", value)
    return text


def new_package(target: Path, template: Path, ref: str | None = None, fields: dict[str, str] | None = None) -> dict[str, Any]:
    target = target.resolve()
    if (target / MANIFEST).exists():
        return {"state": "exists", "target": str(target)}
    fields = {k: v for k, v in (fields or {}).items() if v}
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp)
        source = _snapshot(template, ref, src)
        newer = source.pop("_newer_commits", 0)
        version = (src / "TEMPLATE_VERSION").read_text(encoding="utf-8").strip() if (src / "TEMPLATE_VERSION").exists() else None
        copied, kept = [], []
        for path in sorted(src.rglob("*")):
            rel = path.relative_to(src)
            if path.is_dir() or rel.parts[0] in EXCLUDE_TOP or set(rel.parts) & EXCLUDE_ANYWHERE:
                continue
            dst = target / rel
            if dst.exists():
                kept.append(rel.as_posix())  # never overwrite what is already there
                continue
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, dst)
            copied.append(rel.as_posix())
        # The package's README comes from PACKAGE_README.md. A README.md that is still the template's own,
        # unchanged (a repo made with "Use this template"), is replaced; any other README.md is kept.
        if (src / PACKAGE_README).exists():
            readme = target / "README.md"
            template_readme = (src / "README.md").read_bytes() if (src / "README.md").exists() else None
            if not readme.exists() or readme.read_bytes() == template_readme:
                manifest_text = (src / MANIFEST).read_text(encoding="utf-8")
                id_match = re.search(r"^id:\s*(\S+)", manifest_text, re.M)
                values = {"id": fields.get("id") or (id_match.group(1) if id_match else target.name),
                          "title": fields.get("title") or target.name}
                readme.write_text(_render_readme((src / PACKAGE_README).read_text(encoding="utf-8"), values), encoding="utf-8", newline="\n")
                copied.append("README.md")
            else:
                kept.append("README.md")
    manifest = target / MANIFEST
    text = manifest.read_text(encoding="utf-8")
    for key, value in fields.items():
        text = _set_line(text, key, value)
    if version:
        text = _set_line(text, "template_version", version)
    if "template_source:" not in text:
        text = text.rstrip("\n") + "\ntemplate_source:\n" + "".join(
            f"  {k}: {json.dumps(v, ensure_ascii=False)}\n" for k, v in source.items() if v)
    manifest.write_text(text, encoding="utf-8", newline="\n")
    res = {"state": "created", "target": str(target), "template_version": version, "template_source": source,
           "copied": copied, "kept": kept}
    if newer:
        res["note"] = (f"Mallen har {newer} commit(s) efter {source['ref']} som inte är med. "
                       "Vill du prova dem anger du --ref HEAD (mallversion=HEAD i skillen).")
    return res


# --- connect ------------------------------------------------------------------------------------

def _body_hash(body: str) -> str:
    return hashlib.sha256(body.strip().encode("utf-8")).hexdigest()[:16]


def _section(name: str, body: str) -> str:
    # The hash of the text as kp wrote it: a section whose text still has that hash is not edited, and a
    # later engine may replace it with its own newer text.
    return f"<!-- kp:{name} sha256={_body_hash(body)} -->\n{body.strip()}\n<!-- /kp:{name} -->\n"


def section_pattern(name: str) -> re.Pattern[str]:
    return re.compile(rf"<!-- kp:{re.escape(name)}(?: sha256=(?P<hash>[0-9a-f]+))? -->\n(?P<body>.*?)\n?<!-- /kp:{re.escape(name)} -->\n?",
                      re.S)


def ensure_readme_section(root: Path, name: str, body: str, previous: tuple[str, ...] = ()) -> str:
    """Add a marked section to README.md, or bring it up to date.

    added      there was no section
    unchanged  the section already has this text
    updated    the section had a text kp wrote (this or an earlier engine) and nobody had edited it
    edited     the section has been edited by hand: it is left as it is
    """
    readme = root / "README.md"
    text = readme.read_text(encoding="utf-8") if readme.exists() else ""
    m = section_pattern(name).search(text)
    if not m:
        readme.write_text(text.rstrip("\n") + ("\n\n" if text else "") + _section(name, body), encoding="utf-8",
                          newline="\n")
        return "added"
    current = m.group("body").strip()
    if current == body.strip() and m.group("hash"):
        return "unchanged"
    untouched = (m.group("hash") == _body_hash(current)) or current in {p.strip() for p in (body, *previous)}
    if not untouched:
        return "edited"
    readme.write_text(text[:m.start()] + _section(name, body) + text[m.end():], encoding="utf-8", newline="\n")
    return "updated"


def ensure_gitignore(root: Path, line: str) -> str:
    gi = root / ".gitignore"
    lines = gi.read_text(encoding="utf-8").splitlines() if gi.exists() else []
    if line in lines:
        return "unchanged"
    gi.write_text("\n".join([*lines, line]) + "\n", encoding="utf-8", newline="\n")
    return "added"


MCP_SECTION = """## MCP-server

Paketet har en skrivskyddad MCP-server som läser `dist/knowledge-export.json`. Klientkonfigurationen
ligger i `.mcp.json` (servern `{name}`). Den innehåller inga sökvägar från en viss dator och kan checkas
in. Den som klonar paketet behöver `kp` från [knowledge-kit](https://github.com/baraninja/knowledge-kit).
Starta Claude Code i den här mappen och godkänn servern, eller se `/mcp`. När du har ändrat något kör du
`kp build`. Servern läser då den nya exporten vid nästa anrop.

```sh
kp mcp-check --query "…"      # provkör servern med riktiga MCP-anrop
```

Verktyg: `get_package_info`, `search_facts`, `get_fact`, `get_source`, `get_note`.
"""

# The MCP section as earlier engines wrote it (0.1.1), so that kp connect can replace it if nobody has edited it.
MCP_SECTION_PREVIOUS = (
    "## MCP-server\n\nPaketet har en skrivskyddad MCP-server som läser `dist/knowledge-export.json`. Klientkonfigurationen\n"
    "ligger i `.mcp.json` (servern `{name}`). Starta Claude Code i den här mappen och godkänn servern, eller\n"
    "se `/mcp`. När du har ändrat något kör du `kp build`. Servern läser då den nya exporten vid nästa anrop.\n\n"
    "```sh\nkp mcp-check --query \"…\"      # provkör servern med riktiga MCP-anrop\n```\n\n"
    "Verktyg: `get_package_info`, `search_facts`, `get_fact`, `get_source`.\n",
)

REVIEW_SECTION = """## Granskning

```sh
kp build && kp review-web               # http://127.0.0.1:8765/
kp review import granskning-….json      # torrkörning
kp review import granskning-….json --apply && kp build
```

Granskaren markerar **Stämmer**, **Fel** eller **Oklart** och exporterar bedömningarna till en fil. Bara
**Stämmer** på den aktuella versionen ger status som mänskligt godkänd. Exportfilerna (`granskning-*.json`)
checkas inte in, men det gör posterna i `reviews/`.
"""


def connect_mcp(root: Path, name: str) -> dict[str, str]:
    return {"readme": ensure_readme_section(root, "mcp", MCP_SECTION.format(name=name),
                                            tuple(p.format(name=name) for p in MCP_SECTION_PREVIOUS)),
            "gitignore": ensure_gitignore(root, "dist/")}


def connect_review_web(root: Path) -> dict[str, str]:
    return {"readme": ensure_readme_section(root, "review-web", REVIEW_SECTION),
            "gitignore": ensure_gitignore(root, "granskning-*.json")}
