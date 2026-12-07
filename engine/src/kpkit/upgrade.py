"""Bring a package up to a newer template version (`kp upgrade-template`).

The package records the template version and commit it was made from (`template_version`, `template_source`).
With the template at that commit, at the new version and the package itself, every file the template gives
a package falls into one of these groups:

current    the package already has the new version's text
replace    the package has not changed the file since the old version: it gets the new text
add        a new file in the template, which the package does not have
merge      .gitignore: the lines the new version adds are added, and lines the old version had and the new one
           has dropped are removed if the package still has them. The new lines go where the first removed line
           stood, so the package's own lines below it, such as !exceptions, keep coming after them. A comment
           is only added together with the rule it explains, never on its own.
manual     the package has changed the file, and so has the template: shown as a diff from the old to the new
           template version, for a person (or Claude) to carry over by hand
kept       the package has changed the file, the template has not: nothing to do
removed    the template no longer has the file: listed, never deleted
deleted    the package has removed a file the template still has: listed, never brought back

The package's own content (the manifest, sources, facts, notes, reviews, snapshots) is never touched, apart
from the manifest's template_version, template_source and, when the package still has the old template's
value, engine. README.md is the package's own: changes to the template's PACKAGE_README.md are shown as manual.
Nothing is written without apply=True.
"""

from __future__ import annotations

import difflib
import json
import re
import tempfile
from pathlib import Path
from typing import Any

import yaml

from .loader import MANIFEST
from .scaffold import EXCLUDE_ANYWHERE, EXCLUDE_TOP, PACKAGE_README, _is_git, _set_line, _snapshot

# Seeded once by kp new and then the package's own.
CONTENT_TOP = {MANIFEST, "sources.yaml", "facts", "notes", "reviews", "snapshots"}
MERGE_LINES = {".gitignore"}


class UpgradeError(RuntimeError):
    pass


def _files(root: Path) -> dict[str, bytes]:
    out = {}
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root)
        if p.is_dir() or rel.parts[0] in EXCLUDE_TOP | CONTENT_TOP or set(rel.parts) & EXCLUDE_ANYWHERE:
            continue
        out[rel.as_posix()] = p.read_bytes()
    return out


def _norm(data: bytes | None) -> bytes | None:
    return None if data is None else data.replace(b"\r\n", b"\n")


def _diff(old: bytes | None, new: bytes | None, name: str) -> str:
    a = (old or b"").decode("utf-8", errors="replace").splitlines(keepends=True)
    b = (new or b"").decode("utf-8", errors="replace").splitlines(keepends=True)
    return "".join(difflib.unified_diff(a, b, f"mall {name} (gammal)", f"mall {name} (ny)", n=2))


def _is_comment(line: str) -> bool:
    return line.lstrip().startswith("#")


def merge_lines(mine: str, old: str | None, new: str) -> tuple[list[str], list[str]]:
    """Lines to add (new in the template, not in the package) and to remove (in the old template, gone from the
    new one, still in the package). A line the package has removed itself is not brought back. Blank lines are
    left alone. Without the old version every missing rule is added and nothing is removed.

    A comment explains the rule below it, so it is only added with it: the comment lines directly above a rule
    that is added, or comment lines that replace, in the template's own diff, lines the package still has and
    that are removed. A comment is never added on its own, at the end of the file and away from its rule."""
    have = set(mine.splitlines())
    old_lines, new_lines = (old or "").splitlines(), new.splitlines()
    had, gone = set(old_lines), set(new_lines)
    removed = list(dict.fromkeys(ln for ln in old_lines if ln.strip() and ln not in gone and ln in have))

    def missing(ln: str) -> bool:
        return bool(ln.strip()) and ln not in have and (old is None or ln not in had)

    rules = [i for i, ln in enumerate(new_lines) if not _is_comment(ln) and missing(ln)]
    keep = set(rules)
    for i in rules:  # the comment block directly above an added rule
        j = i - 1
        while j >= 0 and _is_comment(new_lines[j]):
            keep.add(j)
            j -= 1
    if old is not None and removed:  # comments that replace removed lines take their place
        gone_here = set(removed)
        for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, old_lines, new_lines, autojunk=False).get_opcodes():
            if tag == "replace" and gone_here & set(old_lines[i1:i2]):
                keep.update(j for j in range(j1, j2) if _is_comment(new_lines[j]))
    added = list(dict.fromkeys(new_lines[i] for i in sorted(keep) if missing(new_lines[i])))
    return added, removed


def merged_text(mine: str, added: list[str], removed: list[str]) -> str:
    lines = mine.splitlines()
    at = next((i for i, ln in enumerate(lines) if ln in removed), None)
    if at is None:
        lines += added
    else:
        lines = [ln for ln in lines[:at] if ln not in removed] + added + [ln for ln in lines[at:] if ln not in removed]
    return "\n".join(lines).rstrip("\n") + "\n"


def _manifest_value(text: str, key: str) -> Any:
    try:
        return (yaml.safe_load(text) or {}).get(key)
    except yaml.YAMLError:
        return None


def _set_source(text: str, source: dict[str, Any]) -> str:
    block = "template_source:\n" + "".join(f"  {k}: {json.dumps(v, ensure_ascii=False)}\n" for k, v in source.items() if v)
    pat = re.compile(r"^template_source:[^\n]*\n(?:[ \t]+[^\n]*\n?)*", re.M)
    return pat.sub(lambda _m: block, text, count=1) if pat.search(text) else text.rstrip("\n") + "\n" + block


def plan(package: Path, template: Path, ref: str | None = None) -> dict[str, Any]:
    package = package.resolve()
    manifest_text = (package / MANIFEST).read_text(encoding="utf-8")
    manifest = yaml.safe_load(manifest_text) or {}
    old_source = manifest.get("template_source") or {}
    old_commit = old_source.get("commit")
    with tempfile.TemporaryDirectory() as tmp:
        new_dir = Path(tmp) / "new"
        new_source = _snapshot(template, ref, new_dir)
        new_source.pop("_newer_commits", None)
        old_dir = None
        if old_commit and _is_git(template):
            old_dir = Path(tmp) / "old"
            try:
                _snapshot(template, old_commit, old_dir)
            except (ValueError, OSError):
                old_dir = None  # the commit is not in this clone: compare with the package alone
        new_version = (new_dir / "TEMPLATE_VERSION").read_text(encoding="utf-8").strip() if (new_dir / "TEMPLATE_VERSION").exists() else None
        new_files, old_files = _files(new_dir), _files(old_dir) if old_dir else None
        new_readme = (new_dir / PACKAGE_README).read_bytes() if (new_dir / PACKAGE_README).exists() else None
        old_readme = (old_dir / PACKAGE_README).read_bytes() if old_dir and (old_dir / PACKAGE_README).exists() else None
        new_manifest = (new_dir / MANIFEST).read_text(encoding="utf-8")
        old_manifest = (old_dir / MANIFEST).read_text(encoding="utf-8") if old_dir else None
    pkg_files = {rel: (package / rel).read_bytes() for rel in {*new_files, *(old_files or {})} if (package / rel).is_file()}

    changes: list[dict[str, Any]] = []
    for rel in sorted({*new_files, *(old_files or {})}):
        new, old, mine = _norm(new_files.get(rel)), _norm((old_files or {}).get(rel)), _norm(pkg_files.get(rel))
        entry: dict[str, Any] = {"path": rel}
        if new is None:
            entry["action"] = "removed"
        elif mine is None:
            entry["action"] = "deleted" if old is not None else "add"
        elif mine == new:
            entry["action"] = "current"
        elif old is not None and mine == old:
            entry["action"] = "replace"
        elif rel in MERGE_LINES:
            added, removed = merge_lines(*(None if b is None else b.decode("utf-8", errors="replace") for b in (mine, old, new)))
            entry.update(action="merge" if added or removed else "kept", lines=added, removed=removed)
        elif old is not None and old == new:
            entry["action"] = "kept"
        else:
            entry.update(action="manual", diff=_diff(old if old is not None else mine, new, rel))
            if old is None:
                entry["note"] = "den gamla mallversionen går inte att läsa: diffen visar paketets fil mot den nya"
        changes.append(entry)
    if new_readme is not None and _norm(new_readme) != _norm(old_readme):
        changes.append({"path": "README.md", "action": "manual", "diff": _diff(old_readme, new_readme, PACKAGE_README),
                        "note": "README.md är paketets egen: för in det som behövs ur mallens PACKAGE_README.md"
                        + ("" if old_readme is not None else " (den gamla versionen går inte att läsa)")})

    manifest_changes = {}
    if new_version and str(manifest.get("template_version")) != new_version:
        manifest_changes["template_version"] = new_version
    new_engine, old_engine = _manifest_value(new_manifest, "engine"), _manifest_value(old_manifest or "", "engine")
    if new_engine and manifest.get("engine") != new_engine:
        if manifest.get("engine") in (old_engine, None):
            manifest_changes["engine"] = new_engine
        else:
            changes.append({"path": MANIFEST, "action": "manual",
                            "note": f"engine är ändrat i paketet ({manifest.get('engine')}); den nya mallen kräver {new_engine}"})
    if {k: v for k, v in new_source.items() if v} != {k: v for k, v in old_source.items() if v}:
        manifest_changes["template_source"] = new_source
    return {"package": str(package), "from": {"template_version": manifest.get("template_version"), **old_source},
            "to": {"template_version": new_version, **new_source}, "compared_with_old": old_dir is not None,
            "changes": changes, "manifest": manifest_changes,
            "up_to_date": not manifest_changes and all(c["action"] in ("current", "kept") for c in changes)}


def apply(result: dict[str, Any], template: Path, ref: str | None = None) -> dict[str, Any]:
    """Write what plan() found: replace, add, merge and the manifest. manual, removed and deleted are left."""
    package = Path(result["package"])
    with tempfile.TemporaryDirectory() as tmp:
        new_dir = Path(tmp) / "new"
        _snapshot(template, result["to"].get("commit") or ref, new_dir)
        written = []
        for c in result["changes"]:
            dst = package / c["path"]
            if c["action"] in ("replace", "add"):
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_bytes((new_dir / c["path"]).read_bytes())
                written.append(c["path"])
            elif c["action"] == "merge":
                text = dst.read_text(encoding="utf-8")
                dst.write_text(merged_text(text, c["lines"], c.get("removed", [])), encoding="utf-8", newline="\n")
                written.append(c["path"])
    m = result["manifest"]
    if m:
        f = package / MANIFEST
        text = f.read_text(encoding="utf-8")
        for key in ("template_version", "engine"):
            if key in m:
                text = _set_line(text, key, m[key])
        if "template_source" in m:
            text = _set_source(text, m["template_source"])
        f.write_text(text, encoding="utf-8", newline="\n")
        written.append(MANIFEST)
    return {**result, "written": written}


LABELS = {"replace": "byts mot den nya texten", "add": "läggs till", "merge": "rader läggs till eller tas bort", "current": "redan aktuell",
          "kept": "ändrad i paketet, oförändrad i mallen", "manual": "för in för hand",
          "removed": "finns inte längre i mallen (tas inte bort)", "deleted": "borttagen i paketet (läggs inte tillbaka)"}


def render(r: dict[str, Any], applied: bool = False) -> str:
    f, t = r["from"], r["to"]
    lines = [f"Mallversion {f.get('template_version')} ({(f.get('commit') or '?')[:10]}) → {t.get('template_version')} "
             f"({t.get('ref') or ''} {(t.get('commit') or '')[:10]})".rstrip()]
    if r["up_to_date"]:
        return lines[0] + "\nPaketet följer redan den här mallversionen."
    if not r["compared_with_old"]:
        lines.append("Den gamla mallversionen går inte att läsa, så ändrade filer jämförs bara med den nya.")
    for c in r["changes"]:
        if c["action"] == "current":
            continue
        extra = (f"; nya rader: {', '.join(c['lines'])}" if c.get("lines") else "") \
            + (f"; tas bort: {', '.join(c['removed'])}" if c.get("removed") else "")
        lines.append(f"  [{c['action']:>7}] {c['path']} – {LABELS[c['action']]}{extra}")
    for key, value in r["manifest"].items():
        lines.append(f"  [manifest] {key} → {value if not isinstance(value, dict) else value.get('ref') or value.get('commit')}")
    manual = [c for c in r["changes"] if c["action"] == "manual"]
    for c in manual:
        lines.append(f"\n--- {c['path']} (för in för hand){': ' + c['note'] if c.get('note') else ''}")
        if c.get("diff"):
            lines.append(c["diff"].rstrip("\n"))
    if applied:
        lines.append("\nSkrivet: " + (", ".join(r["written"]) or "inget"))
        lines.append("Kör kp validate och kp build. " + ("Gå sedan igenom filerna ovan som ska föras in för hand." if manual else ""))
    else:
        lines.append("\nTorrkörning: inget är skrivet. Kör samma kommando med --apply.")
    return "\n".join(lines)
