"""Two versions of a package: what differs between them (`kp diff`), and putting work copies together (`kp merge`)."""

from __future__ import annotations

import contextlib
import io
import json
import re
import shutil
import subprocess
import tarfile
import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import yaml

from .loader import MANIFEST, Package, load_package
from .rules import builds_on, fingerprint


class VersionError(ValueError):
    pass


@contextlib.contextmanager
def open_version(pkg: Package, ref: str) -> Iterator[Package]:
    """Another version of the package: a folder, or a git tag, branch or commit in the package's own repository."""
    folder = Path(ref).expanduser()
    if (folder / MANIFEST).exists():
        yield load_package(folder)
        return
    git = ["git", "-C", str(pkg.root)]
    prefix = subprocess.run([*git, "rev-parse", "--show-prefix"], capture_output=True, encoding="utf-8")
    top = subprocess.run([*git, "rev-parse", "--show-toplevel"], capture_output=True, encoding="utf-8")
    if prefix.returncode or ref.startswith("-"):
        raise VersionError(f"{ref!r} är varken en paketmapp eller en version i git")
    tar = subprocess.run(["git", "-C", top.stdout.strip(), "archive", "--format=tar", f"{ref}:{prefix.stdout.strip()}"], capture_output=True)
    if tar.returncode:
        raise VersionError(f"{ref!r} är varken en paketmapp eller en version i git")
    with tempfile.TemporaryDirectory() as tmp:
        with tarfile.open(fileobj=io.BytesIO(tar.stdout)) as t:
            t.extractall(tmp, filter="data")
        yield load_package(Path(tmp))


def diff(old: Package, new: Package) -> dict[str, Any]:
    """Facts that are new, changed or removed, going by what they say and cite (their fingerprint), and the facts that
    build on a changed one. Changes in topics, search words or check dates are not changes in the fact."""
    a = {i: fingerprint(f, old.source_index()) for i, f in old.facts.items()}
    b = {i: fingerprint(f, new.source_index()) for i, f in new.facts.items()}
    changed = []
    for i in sorted(set(a) & set(b)):
        if a[i] != b[i]:
            x, y = old.facts[i], new.facts[i]
            what = [k for k in ("type", "title", "value", "citations", "example", "valid_from", "valid_to", "observed_on")
                    if x.data.get(k) != y.data.get(k)] + (["text"] if x.statement != y.statement else [])
            changed.append({"id": i, "changed": what or ["källans uppgifter"]})
    touched = {c["id"] for c in changed} | (set(a) - set(b))
    affected = {i: hit for i, f in sorted(new.facts.items()) if (hit := [r for r in builds_on(f, new.manifest) if r in touched])}

    def items(x: list[dict[str, Any]], y: list[dict[str, Any]]) -> dict[str, list[str]]:
        p, q = ({it["id"]: it for it in v} for v in (x, y))
        return {"new": sorted(set(q) - set(p)), "changed": sorted(i for i in set(p) & set(q) if p[i] != q[i]), "removed": sorted(set(p) - set(q))}

    return {"new": sorted(set(b) - set(a)), "changed": changed, "removed": sorted(set(a) - set(b)), "unchanged": len(set(a) & set(b)) - len(changed),
            "affected": affected, "sources": items(old.sources, new.sources), "conflicts": items(old.conflicts, new.conflicts),
            "open_questions": items(old.open_questions, new.open_questions)}


def render_diff(d: dict[str, Any]) -> str:
    lines = [f"Uppgifter: {len(d['new'])} nya, {len(d['changed'])} ändrade, {len(d['removed'])} borttagna, {d['unchanged']} oförändrade"]
    lines += [f"  ny       {i}" for i in d["new"]] + [f"  ändrad   {c['id']} ({', '.join(c['changed'])})" for c in d["changed"]]
    lines += [f"  borttagen {i}" for i in d["removed"]]
    for key, label in (("sources", "Källor"), ("conflicts", "Källkonflikter"), ("open_questions", "Öppna frågor")):
        v = d[key]
        lines.append(f"{label}: {len(v['new'])} nya, {len(v['changed'])} ändrade, {len(v['removed'])} borttagna")
    if d["affected"]:
        lines.append("Bygger på en ändrad uppgift och bör läsas igen:")
        lines += [f"  {i} ({', '.join(hit)})" for i, hit in d["affected"].items()]
    return "\n".join(lines) + "\n"


# --- merge --------------------------------------------------------------------------------------

LISTS = {"sources.yaml": "sources", "notes/open-questions.yaml": "open_questions", "notes/conflicts.yaml": "conflicts",
         "notes/watch.yaml": "watch", "notes/searches.yaml": "searches"}


def same_place(url: str) -> str:
    """An address without what does not change the page, to find one source registered under two ids."""
    u = re.sub(r"^https?://(www\.)?", "", url.strip().split("#")[0]).rstrip("/")
    return re.sub(r"^(dx\.)?doi\.org/", "doi:", u, flags=re.I).casefold() if "doi.org/" in u.lower() else u


def _blocks(path: Path) -> tuple[str, dict[str, str]]:
    """A YAML list file as its head and the text of each item by id, so that comments and layout stay as they are."""
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    parts = re.split(r"(?m)^(?=- )", text)
    for i in range(1, len(parts) - 1):  # a comment above an item belongs to that item, not to the one before
        own, above = re.fullmatch(r"(?s)(.*?)((?:^(?:#[^\n]*)?\n)*)", parts[i], re.M).groups()
        parts[i], parts[i + 1] = own, above + parts[i + 1]
    out = {}
    for p in parts[1:]:
        item = yaml.safe_load(p)
        if not isinstance(item, list) or len(item) != 1 or not isinstance(item[0], dict) or not item[0].get("id"):
            raise VersionError(f"{path}: en post saknar id")
        out[item[0]["id"]] = p if p.endswith("\n") else p + "\n"
    return parts[0], out


def _rename(text: str, ids: dict[str, str]) -> str:
    """Point source references (source:, preferred_source:, and entries in sources/included lists) to another id."""
    for old, new in ids.items():
        text = re.sub(rf"(?m)(\b(?:source|preferred_source):\s*['\"]?){re.escape(old)}(?=['\"]?\s*(?:[,}}\n]|$))", rf"\g<1>{new}", text)
        text = re.sub(rf"(?ms)(^\s*(?:- )?(?:sources|included):\s*\[[^\]]*?)(?<![\w-]){re.escape(old)}(?![\w-])", rf"\g<1>{new}", text)
        text = re.sub(rf"(?m)^(\s+- ){re.escape(old)}\s*$", rf"\g<1>{new}", text)
    return text


def merge(target: Package, copies: list[Path], base: Package | None = None, unify: bool = False, apply: bool = False) -> dict[str, Any]:
    """Bring facts, sources, notes, text copies and agent reviews from work copies into the package.

    What exists in both and differs is a conflict, unless base (the version the copies were made from) shows that only
    one side has changed it. Nothing is written while there are conflicts, or without apply."""
    rep: dict[str, Any] = {"added": {}, "updated": {}, "conflicts": [], "same_source": [], "snapshots": [], "state": "dry_run"}
    root = target.root
    facts = {i: f.path.read_text(encoding="utf-8") for i, f in target.facts.items()}
    base_facts = {i: f.path.read_text(encoding="utf-8") for i, f in base.facts.items()} if base else {}
    files = {name: _blocks(root / name) for name in LISTS}
    files = {n: (h, dict(b)) for n, (h, b) in files.items()}
    base_files = {name: _blocks(base.root / name)[1] if base else {} for name in LISTS}
    places = {same_place(s["url"]): s["id"] for s in target.sources}
    write: dict[Path, str] = {}
    copy: list[tuple[Path, Path]] = []

    def take(kind: str, iid: str, mine: str | None, theirs: str, before: str | None, where: str) -> bool:
        mine, theirs, before = (None if t is None else t.strip() if kind == "facts" else yaml.safe_load(t) for t in (mine, theirs, before))
        if theirs in (mine, before):
            return False  # the same, or untouched in the copy
        if mine is None and before is None:
            rep["added"].setdefault(kind, []).append(iid)
            return True
        if mine is not None and before is not None and mine == before:
            rep["updated"].setdefault(kind, []).append(iid)
            return True
        rep["conflicts"].append({"kind": kind, "id": iid, "copy": where,
                                 "reason": "borttagen i paketet men ändrad i kopian" if mine is None else "olika innehåll i paketet och kopian"})
        return False

    for folder in copies:
        pkg = load_package(folder)
        if pkg.load_errors:
            raise VersionError(f"{folder}: {pkg.load_errors[0]}")
        if pkg.root == root:
            raise VersionError("arbetskopian är samma mapp som paketet")
        rename: dict[str, str] = {}
        for s in pkg.sources:
            have = places.get(same_place(s["url"]))
            if have and have != s["id"]:
                rep["same_source"].append({"id": s["id"], "existing": have, "url": s["url"], "copy": str(folder)})
                if unify and s["id"] not in files["sources.yaml"][1]:
                    rename[s["id"]] = have
            places.setdefault(same_place(s["url"]), s["id"])
        for name in LISTS:
            _, theirs = _blocks(pkg.root / name)
            for iid, block in theirs.items():
                if name == "sources.yaml" and iid in rename:
                    continue
                block = _rename(block, rename)
                if take(name, iid, files[name][1].get(iid), block, base_files[name].get(iid), str(folder)):
                    files[name][1][iid] = block
        for iid, f in pkg.facts.items():
            text = _rename(f.path.read_text(encoding="utf-8"), rename)
            if take("facts", iid, facts.get(iid), text, base_facts.get(iid), str(folder)):
                facts[iid] = text
                write[root / "facts" / f"{iid}.md"] = text
        for sub in ("snapshots", "agent-reviews"):
            for p in sorted((pkg.root / sub).glob("[!.]*")):
                if p.is_file() and p.stem not in rename and not (root / sub / p.name).exists():
                    copy.append((p, root / sub / p.name))
                    rep["snapshots" if sub == "snapshots" else "agent_reviews"] = [*rep.get("snapshots" if sub == "snapshots" else "agent_reviews", []), p.stem]
        if pkg.manifest != target.manifest and (base is None or pkg.manifest != base.manifest):
            rep.setdefault("manifest_differs", []).append(str(folder))
    for name in LISTS:
        if name in rep["added"] or name in rep["updated"]:
            head, blocks = files[name]
            head = re.sub(r"(?m)^\[\]\s*$\n?", "", head)  # an empty list is written as []
            write[root / name] = head + "".join(blocks.values())
    if rep["conflicts"]:
        rep["state"] = "conflicts"
    elif apply:
        for path, text in write.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8", newline="\n")
        for src, dst in copy:
            dst.parent.mkdir(parents=True, exist_ok=True)
            if not dst.exists():
                shutil.copy2(src, dst)
        _merge_logs(root, [Path(c) for c in copies])
        rep["state"] = "written"
    return rep


def _merge_logs(root: Path, copies: list[Path]) -> None:
    from .snapshot import LOG, _locked, read_log
    logs = [read_log(c) for c in copies]
    if any(logs):
        (root / LOG).parent.mkdir(parents=True, exist_ok=True)
        with _locked(root / LOG):
            merged = {k: v for log in logs for k, v in log.items() if (root / "snapshots" / f"{k}.txt").exists()} | read_log(root)
            (root / LOG).write_text(json.dumps(merged, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n")


def render_merge(r: dict[str, Any]) -> str:
    lines = []
    for key, label in (("added", "Nya"), ("updated", "Ändrade")):
        for kind, ids in r[key].items():
            lines.append(f"{label} i {kind}: {len(ids)} ({', '.join(ids[:8])}{' …' if len(ids) > 8 else ''})")
    for s in r["same_source"]:
        lines.append(f"Samma adress under två ID: {s['id']} i {s['copy']} är {s['existing']} i paketet ({s['url']}). Med --unify-sources används det befintliga.")
    for c in r.get("manifest_differs", []):
        lines.append(f"Manifestet skiljer sig i {c}. Det slås inte ihop: för in ändringarna för hand.")
    for c in r["conflicts"]:
        lines.append(f"KROCK {c['kind']}: {c['id']} – {c['reason']} ({c['copy']})")
    lines.append({"dry_run": "Torrkörning – kör med --apply för att skriva.", "written": "Sammanslagningen är skriven. Kör kp validate och kp verify-quotes.",
                  "conflicts": "Ingenting skrevs. Lös krockarna först, eller ange med --base vilken version kopiorna skapades från."}[r["state"]])
    return "\n".join(lines) + "\n"
