"""Ready-made fact types to copy into a manifest (`kp fact-types`), and what a fact builds on (`kp basis`)."""

from __future__ import annotations

import re
from importlib import resources
from typing import Any

import yaml

from .loader import MANIFEST, Package, _normalise
from .rules import basis_changes, builds_on, fingerprint


def library() -> dict[str, str]:
    """Each type's YAML text, comments included, by name."""
    text = resources.files("kpkit").joinpath("fact_types.yaml").read_text(encoding="utf-8")
    return {m.group(1): m.group(0) for m in re.finditer(r"(?ms)^([a-z_]+):\n.*?(?=^[a-z_]+:\n|\Z)", text)}


def describe() -> list[tuple[str, str]]:
    return [(n, f"{(d := yaml.safe_load(t)[n])['label']}. {d['description']}") for n, t in library().items()]


def indented(name: str, by: str = "  ") -> str:
    return "".join(by + ln if ln.strip() else ln for ln in library()[name].splitlines(keepends=True))


def add(pkg: Package, names: list[str]) -> list[str]:
    """Insert types at the top of fact_types in the manifest. One the package already has is left as it is."""
    path = pkg.root / MANIFEST
    text = path.read_text(encoding="utf-8")
    have = pkg.manifest.get("fact_types") or {}
    new = [n for n in dict.fromkeys(names) if n not in have]
    if new:
        m = re.search(r"(?m)^fact_types:[ \t]*(#.*)?\n", text)
        if not m:
            raise ValueError("hittar inte raden fact_types: i manifestet. Klistra in typen för hand")
        first = re.match(r"(?:[ \t]*(?:#.*)?\n)*([ ]+)[^\s#]", text[m.end():])
        out = text[: m.end()] + "".join(indented(n, first.group(1) if first else "  ") for n in new) + text[m.end():]
        _same(out, pkg.manifest | {"fact_types": {**{n: yaml.safe_load(library()[n])[n] for n in new}, **have}}, pkg.rel(path))
        path.write_text(out, encoding="utf-8", newline="\n")
    return new


def _same(text: str, want: dict[str, Any], name: str) -> None:
    """The text must read as exactly what was meant. Otherwise nothing is written."""
    try:
        got = _normalise(yaml.safe_load(text))
    except yaml.YAMLError:
        got = None
    if got != want:
        raise ValueError(f"{name} har en layout som inte kan ändras säkert. Gör ändringen för hand")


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
        path, data = pkg.facts[r["id"]].path, pkg.facts[r["id"]].data
        head, sep, body = path.read_text(encoding="utf-8")[3:].partition("\n---")
        line = "based_on: {" + ", ".join(f'{k}: "{v}"' for k, v in r["fingerprints"].items()) + "}\n"
        m = re.search(r"(?m)^check:[ \t]*(?:#.*)?\n((?:[ \t]+.*(?:\n|\Z)|[ \t]*\n)+)", head + "\n")
        if not m:
            raise ValueError(f"{pkg.rel(path)}: check ska stå på flera rader för att based_on ska kunna föras in")
        by = re.match(r"[ \t]*", m.group(1)).group(0)
        rest = re.sub(rf"(?m)^{by}based_on:.*\n(?:{by}[ \t]+.*\n)*", "", m.group(1))
        new = (head + "\n")[: m.start(1)] + by + line + rest + (head + "\n")[m.end():]
        _same(new, data | {"check": data["check"] | {"based_on": r["fingerprints"]}}, pkg.rel(path))
        path.write_text("---" + new.rstrip("\n") + sep + body, encoding="utf-8", newline="\n")
        done.append(r["id"])
    return done
