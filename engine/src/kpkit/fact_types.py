"""Ready-made fact types to copy into a manifest (`kp fact-types`), and what a fact builds on (`kp basis`)."""

from __future__ import annotations

import re
from importlib import resources
from typing import Any

import yaml

from .loader import MANIFEST, Package
from .rules import basis_changes, builds_on, fingerprint


def library() -> dict[str, str]:
    """Each type's YAML text, comments included, by name."""
    text = resources.files("kpkit").joinpath("fact_types.yaml").read_text(encoding="utf-8")
    return {m.group(1): m.group(0) for m in re.finditer(r"(?ms)^([a-z_]+):\n.*?(?=^[a-z_]+:\n|\Z)", text)}


def describe() -> list[tuple[str, str]]:
    return [(n, f"{(d := yaml.safe_load(t)[n])['label']}. {d['description']}") for n, t in library().items()]


def indented(name: str) -> str:
    return "".join("  " + ln if ln.strip() else ln for ln in library()[name].splitlines(keepends=True))


def add(pkg: Package, names: list[str]) -> list[str]:
    """Insert types at the top of fact_types in the manifest. One the package already has is left as it is."""
    path = pkg.root / MANIFEST
    text = path.read_text(encoding="utf-8")
    new = [n for n in names if n not in (pkg.manifest.get("fact_types") or {})]
    if new:
        m = re.search(r"(?m)^fact_types:[ \t]*(#.*)?\n", text)
        if not m:
            raise ValueError("hittar inte raden fact_types: i manifestet. Klistra in typen för hand")
        path.write_text(text[: m.end()] + "".join(indented(n) for n in new) + text[m.end():], encoding="utf-8", newline="\n")
    return new


def basis(pkg: Package, only: list[str] | None = None) -> list[dict[str, Any]]:
    """Facts that build on other facts, and whether those have changed since the conclusion was last checked."""
    sources = pkg.source_index()
    fps = {i: fingerprint(f, sources) for i, f in pkg.facts.items()}
    out = []
    for i, f in sorted(pkg.facts.items()):
        refs = builds_on(f, pkg.manifest)
        if refs and (not only or i in only):
            rec = f.data["check"].get("based_on")
            out.append({"id": i, "builds_on": refs, "changed": basis_changes(rec, refs, fps), "recorded": bool(rec),
                        "fingerprints": {r: fps[r] for r in refs if r in fps}})
    return out


def record(pkg: Package, rows: list[dict[str, Any]]) -> list[str]:
    """Write the present fingerprints into check.based_on, as one line, without touching the rest of the file."""
    done = []
    for r in rows:
        if r["recorded"] and not r["changed"] and set(pkg.facts[r["id"]].data["check"]["based_on"]) == set(r["fingerprints"]):
            continue
        path = pkg.facts[r["id"]].path
        text = path.read_text(encoding="utf-8")
        head, sep, body = text[3:].partition("\n---")
        head = re.sub(r"(?m)^  based_on:.*\n(?:    .*\n)*", "", head + "\n").rstrip("\n")
        line = "  based_on: {" + ", ".join(f'{k}: "{v}"' for k, v in r["fingerprints"].items()) + "}\n"
        new, n = re.subn(r"(?m)^check:[ \t]*\n", lambda m, ln=line: m.group(0) + ln, head + "\n", count=1)
        if not n:
            raise ValueError(f"{pkg.rel(path)}: check ska stå på flera rader för att based_on ska kunna föras in")
        path.write_text("---" + new.rstrip("\n") + sep + body, encoding="utf-8", newline="\n")
        done.append(r["id"])
    return done
